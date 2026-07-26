"""
Talks to the licensing server.

Both directions are signed with HMAC-SHA256 over the shared secret:

    request   sig = HMAC(secret, "<license_id>|<fingerprint>|<version>|<ts>|<nonce>")
    response  sig = HMAC(secret, "<license_id>|<status>|<expires_at>|<server_time>")

The request is signed over named fields rather than the raw body because
Python's `json.dumps` and Node's `JSON.stringify` do not agree byte for byte
once a non-ASCII hostname appears. The signed fields are the ones that grant
access; everything else in the body is metadata for the dashboard.

Signing the *response* is the part that matters. Without it, anyone could add

    127.0.0.1  adbot-license.vercel.app

to their hosts file, serve `{"status": "lifetime"}` from a local script and be
done. With it, a forged reply fails its signature and is discarded, so the app
falls back to the local vault - which is exactly the offline path.

Every failure mode here is non-fatal. If the server is down, slow, or returns
nonsense, the caller keeps using the vault it already has; the trial clock is
local, so an unreachable server can never hand out free time.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Dict, Optional, Tuple

from .config import (
    APP_VERSION,
    HTTP_RETRIES,
    HTTP_TIMEOUT,
    SHARED_SECRET,
    VERIFY_ENDPOINT,
)


def _sign(message: str) -> str:
    return hmac.new(SHARED_SECRET.encode(), message.encode(), hashlib.sha256).hexdigest()


def _post(url: str, body: bytes, headers: Dict[str, str]) -> Tuple[int, bytes]:
    """POST with requests when it is importable, urllib otherwise."""
    try:
        import requests

        response = requests.post(
            url, data=body, headers=headers, timeout=HTTP_TIMEOUT
        )
        return response.status_code, response.content
    except ImportError:
        import urllib.error
        import urllib.request

        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()


class VerifyResult:
    """Outcome of one check-in."""

    def __init__(
        self,
        reached: bool,
        status: str = "",
        expires_at: str = "",
        message: str = "",
        server_time: str = "",
        error: str = "",
    ) -> None:
        self.reached = reached
        self.status = status
        self.expires_at = expires_at
        self.message = message
        self.server_time = server_time
        self.error = error

    def __bool__(self) -> bool:
        return self.reached and bool(self.status)


def verify(
    license_id: str,
    fingerprint: str,
    local: Dict[str, Any],
    metadata: Dict[str, str],
) -> VerifyResult:
    """
    Check in with the server. Never raises - a dead network is an expected
    condition, not an error the UI should ever see.
    """
    payload = {
        "license_id": license_id,
        "fingerprint": fingerprint,
        "app_version": APP_VERSION,
        "local": {
            "status": local.get("status", ""),
            "first_run": local.get("first_run", ""),
            "expires_at": local.get("expires_at", ""),
        },
        "metadata": metadata,
    }
    body = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(8)
    canonical = f"{license_id}|{fingerprint}|{APP_VERSION}|{timestamp}|{nonce}"

    headers = {
        "Content-Type": "application/json",
        "User-Agent": f"AdBot/{APP_VERSION}",
        "X-Adbot-Timestamp": timestamp,
        "X-Adbot-Nonce": nonce,
        "X-Adbot-Signature": _sign(canonical),
    }

    last_error = ""
    for attempt in range(HTTP_RETRIES + 1):
        try:
            status_code, raw = _post(VERIFY_ENDPOINT, body, headers)
            if status_code != 200:
                last_error = f"server returned HTTP {status_code}"
                continue

            data = json.loads(raw.decode("utf-8", "replace"))
            status = str(data.get("status", ""))
            expires_at = str(data.get("expires_at", "") or "")
            server_time = str(data.get("server_time", "") or "")
            signature = str(data.get("signature", ""))

            expected = _sign(f"{license_id}|{status}|{expires_at}|{server_time}")
            if not hmac.compare_digest(signature, expected):
                # Forged or misconfigured. Ignore it completely.
                last_error = "response signature mismatch"
                break

            return VerifyResult(
                reached=True,
                status=status,
                expires_at=expires_at,
                message=str(data.get("message", "") or ""),
                server_time=server_time,
            )
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < HTTP_RETRIES:
                time.sleep(1)

    return VerifyResult(reached=False, error=last_error or "unreachable")
