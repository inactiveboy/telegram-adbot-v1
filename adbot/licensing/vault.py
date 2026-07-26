"""
Encrypted local licence vault.

Two copies of the record are kept, and both are written on every save:

    %LOCALAPPDATA%\\AdBot\\license.dat      (file)
    HKCU\\Software\\AdBot  ->  Data          (registry)

Deleting one to restart a trial does not work: on load both are read and the
*earliest* first_run and the *shortest* trial win. Deleting both is possible,
but the server has already seen the Licence ID - a fresh local vault checks in
under the same ID and gets the original expiry handed straight back.

The encryption key is derived from the machine fingerprint, so the vault is
worthless on a different computer: it will not even decrypt. Every record also
carries an HMAC over its own contents, so hand-editing the ciphertext is a
detected failure rather than a silent extension.

Clock rollback is handled by remembering the highest wall-clock time ever seen
and treating that as "now" if the system clock is behind it. Winding the BIOS
clock back to 2020 therefore buys nothing.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import (
    APP_NAME,
    BLOCKING_STATUSES,
    SHARED_SECRET,
    STATUS_TRIAL,
    TRIAL_DAYS,
    VAULT_SALT,
)

IS_WINDOWS = sys.platform == "win32"
REG_SUBKEY = r"Software\AdBot"
REG_VALUE = "Data"
RECORD_VERSION = 1


# ---------------------------------------------------------------------------
#  Time helpers
# ---------------------------------------------------------------------------


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def from_iso(text: Any) -> Optional[datetime]:
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
#  Ciphers
# ---------------------------------------------------------------------------


class _FernetCipher:
    """AES-128-CBC + HMAC via cryptography's Fernet. The normal path."""

    def __init__(self, key: bytes) -> None:
        from cryptography.fernet import Fernet

        self._fernet = Fernet(base64.urlsafe_b64encode(key))

    def encrypt(self, data: bytes) -> bytes:
        return self._fernet.encrypt(data)

    def decrypt(self, token: bytes) -> bytes:
        return self._fernet.decrypt(token)


class _FallbackCipher:
    """
    Used only when `cryptography` is not installed - which never happens in the
    shipped exe, it is a bundled dependency. Keystream XOR plus an HMAC tag:
    enough to stop a text editor, not a substitute for AES.
    """

    def __init__(self, key: bytes) -> None:
        self._key = key

    def _keystream(self, length: int, nonce: bytes) -> bytes:
        out = bytearray()
        counter = 0
        while len(out) < length:
            out += hashlib.sha256(self._key + nonce + counter.to_bytes(4, "big")).digest()
            counter += 1
        return bytes(out[:length])

    def encrypt(self, data: bytes) -> bytes:
        nonce = os.urandom(16)
        body = bytes(a ^ b for a, b in zip(data, self._keystream(len(data), nonce)))
        tag = hmac.new(self._key, nonce + body, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(nonce + tag + body)

    def decrypt(self, token: bytes) -> bytes:
        raw = base64.urlsafe_b64decode(token)
        nonce, tag, body = raw[:16], raw[16:48], raw[48:]
        expected = hmac.new(self._key, nonce + body, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected):
            raise ValueError("vault integrity check failed")
        return bytes(a ^ b for a, b in zip(body, self._keystream(len(body), nonce)))


def _build_cipher(fingerprint: str):
    """Derive the per-machine key and pick the strongest available cipher."""
    material = f"{SHARED_SECRET}:{fingerprint}".encode()
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

        key = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=VAULT_SALT,
            iterations=120_000,
        ).derive(material)
        return _FernetCipher(key)
    except Exception:
        key = hashlib.pbkdf2_hmac("sha256", material, VAULT_SALT, 120_000, 32)
        return _FallbackCipher(key)


# ---------------------------------------------------------------------------
#  Storage back ends
# ---------------------------------------------------------------------------


def _vault_dir() -> Path:
    if IS_WINDOWS:
        root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return Path(root) / APP_NAME
    return Path(os.path.expanduser("~")) / ".local" / "share" / APP_NAME.lower()


def _vault_file() -> Path:
    return _vault_dir() / "license.dat"


def _read_file() -> Optional[bytes]:
    try:
        return _vault_file().read_bytes()
    except OSError:
        return None


def _write_file(token: bytes) -> None:
    try:
        path = _vault_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(token)
        os.replace(tmp, path)
    except OSError:
        pass


def _read_registry() -> Optional[bytes]:
    if not IS_WINDOWS:
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_SUBKEY) as key:
            data, _ = winreg.QueryValueEx(key, REG_VALUE)
            return str(data).encode()
    except OSError:
        return None


def _write_registry(token: bytes) -> None:
    if not IS_WINDOWS:
        return
    try:
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, REG_SUBKEY, 0, winreg.KEY_WRITE
        ) as key:
            winreg.SetValueEx(key, REG_VALUE, 0, winreg.REG_SZ, token.decode())
    except OSError:
        pass


# ---------------------------------------------------------------------------
#  Vault
# ---------------------------------------------------------------------------


class Vault:
    """Load / merge / save the licence record for one machine."""

    def __init__(self, fingerprint: str, license_id: str) -> None:
        self.fingerprint = fingerprint
        self.license_id = license_id
        self._cipher = _build_cipher(fingerprint)

    # -- serialisation ----------------------------------------------------

    def _seal(self, record: Dict[str, Any]) -> bytes:
        payload = dict(record)
        payload["fingerprint"] = self.fingerprint
        body = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        tag = hmac.new(
            SHARED_SECRET.encode(), body.encode(), hashlib.sha256
        ).hexdigest()
        return self._cipher.encrypt(
            json.dumps({"body": body, "tag": tag}).encode()
        )

    def _open(self, token: Optional[bytes]) -> Optional[Dict[str, Any]]:
        if not token:
            return None
        try:
            envelope = json.loads(self._cipher.decrypt(token))
            body = envelope["body"]
            expected = hmac.new(
                SHARED_SECRET.encode(), body.encode(), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(envelope["tag"], expected):
                return None
            record = json.loads(body)
        except Exception:
            # Wrong machine, tampered bytes, or an older format: treat as absent.
            return None
        # A record that names a different machine is not ours.
        if record.get("fingerprint") != self.fingerprint:
            return None
        return record

    # -- merge ------------------------------------------------------------

    def _merge(self, records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Combine the file and registry copies so that the result is always the
        least generous reading of the two.
        """
        # A ban or revocation anywhere sticks, regardless of what the other
        # copy claims.
        for record in records:
            if record.get("status") in BLOCKING_STATUSES:
                return dict(record)

        # Otherwise the freshest server sync is the base.
        base = dict(
            max(records, key=lambda r: from_iso(r.get("synced_at")) or datetime.min.replace(tzinfo=timezone.utc))
        )

        first_runs = [d for d in (from_iso(r.get("first_run")) for r in records) if d]
        if first_runs:
            base["first_run"] = to_iso(min(first_runs))

        # Trials never get longer by deleting one of the two copies.
        if base.get("status") == STATUS_TRIAL:
            trial_ends = [
                d
                for d in (
                    from_iso(r.get("expires_at"))
                    for r in records
                    if r.get("status") == STATUS_TRIAL
                )
                if d
            ]
            if trial_ends:
                base["expires_at"] = to_iso(min(trial_ends))

        seen = [d for d in (from_iso(r.get("max_seen")) for r in records) if d]
        if seen:
            base["max_seen"] = to_iso(max(seen))
        return base

    # -- public -----------------------------------------------------------

    def load(self) -> Optional[Dict[str, Any]]:
        records = [
            record
            for record in (self._open(_read_file()), self._open(_read_registry()))
            if record
        ]
        if not records:
            return None
        return self._merge(records)

    def save(self, record: Dict[str, Any]) -> None:
        token = self._seal(record)
        _write_file(token)
        _write_registry(token)

    def new_trial(self) -> Dict[str, Any]:
        """A brand new device: trial starts now."""
        started = utcnow()
        return {
            "v": RECORD_VERSION,
            "license_id": self.license_id,
            "fingerprint": self.fingerprint,
            "status": STATUS_TRIAL,
            "first_run": to_iso(started),
            "expires_at": to_iso(started + timedelta(days=TRIAL_DAYS)),
            "last_check": "",
            "synced_at": "",
            "max_seen": to_iso(started),
            "message": "",
        }

    def effective_now(self, record: Dict[str, Any]) -> datetime:
        """
        Wall clock, floored at the highest time this machine has ever reported.
        Moving the clock backwards cannot extend anything.
        """
        now = utcnow()
        high_water = from_iso(record.get("max_seen"))
        return max(now, high_water) if high_water else now

    def touch(self, record: Dict[str, Any]) -> Dict[str, Any]:
        """Advance the rollback high-water mark and persist."""
        record["max_seen"] = to_iso(self.effective_now(record))
        return record
