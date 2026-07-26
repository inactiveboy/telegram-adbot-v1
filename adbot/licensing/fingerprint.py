"""
Hardware fingerprint + Licence ID derivation.

The fingerprint is a SHA-256 over a handful of identifiers that are stable for
the life of a Windows installation but differ between machines:

    MachineGuid        per-installation GUID, written by Windows at setup
    BIOS strings       board / system manufacturer + product
    CPU strings        processor name + identifier

All of them are read straight out of the registry with `winreg`. No `wmic`, no
PowerShell, no subprocess - a spawned console flashing up behind a terminal UI
looks broken, and `wmic` is gone on current Windows builds anyway.

Deliberately *not* in the hash:

    MAC address        VPN / Wi-Fi / docking adapters come and go
    volume serial      swapping a disk should not cost someone their licence

The volume serial and hostname are still collected and sent to the dashboard as
plain metadata, so you can eyeball which physical box a licence belongs to.

Linux and macOS get a best-effort equivalent so the source tree runs anywhere;
the shipped binary is Windows only.
"""

from __future__ import annotations

import base64
import hashlib
import platform
import socket
import sys
from pathlib import Path
from typing import Dict, List, Tuple

from .config import SHARED_SECRET

IS_WINDOWS = sys.platform == "win32"


# ---------------------------------------------------------------------------
#  Windows registry helpers
# ---------------------------------------------------------------------------


def _reg_value(root_name: str, subkey: str, value: str) -> str:
    """Read one registry value, always from the 64-bit view. '' if missing."""
    if not IS_WINDOWS:
        return ""
    try:
        import winreg
    except ImportError:  # pragma: no cover
        return ""

    root = {
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKCU": winreg.HKEY_CURRENT_USER,
    }[root_name]
    try:
        with winreg.OpenKey(
            root, subkey, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY
        ) as key:
            data, _ = winreg.QueryValueEx(key, value)
            return str(data).strip()
    except OSError:
        return ""


def _volume_serial() -> str:
    """System drive volume serial. Metadata only - never part of the hash."""
    if not IS_WINDOWS:
        return ""
    try:
        import ctypes

        root = f"{Path(sys.executable).drive or 'C:'}\\"
        serial = ctypes.c_ulong(0)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root),
            None,
            0,
            ctypes.byref(serial),
            None,
            None,
            None,
            0,
        )
        return f"{serial.value:08X}" if ok else ""
    except Exception:
        return ""


# ---------------------------------------------------------------------------
#  Per-platform component collection
# ---------------------------------------------------------------------------


def _windows_components() -> List[Tuple[str, str]]:
    bios = r"HARDWARE\DESCRIPTION\System\BIOS"
    cpu = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
    return [
        ("machine_guid", _reg_value("HKLM", r"SOFTWARE\Microsoft\Cryptography", "MachineGuid")),
        ("sys_manufacturer", _reg_value("HKLM", bios, "SystemManufacturer")),
        ("sys_product", _reg_value("HKLM", bios, "SystemProductName")),
        ("board_product", _reg_value("HKLM", bios, "BaseBoardProduct")),
        ("board_manufacturer", _reg_value("HKLM", bios, "BaseBoardManufacturer")),
        ("cpu_name", _reg_value("HKLM", cpu, "ProcessorNameString")),
        ("cpu_id", _reg_value("HKLM", cpu, "Identifier")),
    ]


def _posix_components() -> List[Tuple[str, str]]:
    machine_id = ""
    for candidate in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            machine_id = Path(candidate).read_text(encoding="utf-8").strip()
            if machine_id:
                break
        except OSError:
            continue

    if not machine_id and sys.platform == "darwin":
        # IOPlatformUUID is the closest macOS equivalent of MachineGuid.
        try:
            import subprocess

            out = subprocess.run(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    machine_id = line.split('"')[-2]
                    break
        except Exception:
            pass

    return [
        ("machine_id", machine_id),
        ("cpu_name", platform.processor()),
        ("arch", platform.machine()),
        ("system", platform.system()),
    ]


def collect_components() -> List[Tuple[str, str]]:
    """The identifiers that go into the hash, in a fixed order."""
    parts = _windows_components() if IS_WINDOWS else _posix_components()
    # Drop empties so a machine that hides one value still hashes consistently
    # rather than folding every such machine onto the same fingerprint.
    return [(name, value) for name, value in parts if value]


# ---------------------------------------------------------------------------
#  Public API
# ---------------------------------------------------------------------------


def compute_fingerprint() -> str:
    """64-char hex digest identifying this machine."""
    components = collect_components()
    if not components:
        # Nothing readable at all: fall back to something rather than crashing,
        # accepting that it is weaker than the registry-backed path.
        components = [("fallback", f"{platform.node()}|{platform.machine()}")]
    blob = "|".join(f"{name}={value}" for name, value in components)
    return hashlib.sha256(blob.encode("utf-8", "replace")).hexdigest()


def derive_license_id(fingerprint: str) -> str:
    """
    Human-readable Licence ID: ADB-XXXX-XXXX-XXXX-XXXX

    Base32 of an HMAC-flavoured digest of the fingerprint. Crockford-ish: the
    alphabet excludes nothing, but base32 has no lowercase and no 0/O ambiguity
    in practice, which matters because people retype these into Telegram.
    """
    digest = hashlib.sha256(f"{SHARED_SECRET}:{fingerprint}".encode()).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=")[:16]
    groups = [encoded[i : i + 4] for i in range(0, 16, 4)]
    return "ADB-" + "-".join(groups)


def device_metadata() -> Dict[str, str]:
    """Non-identifying extras shown on the dashboard."""
    try:
        hostname = socket.gethostname()
    except Exception:
        hostname = ""
    return {
        "hostname": hostname,
        "os": f"{platform.system()} {platform.release()}".strip(),
        "arch": platform.machine(),
        "volume_serial": _volume_serial(),
        "python": platform.python_version(),
    }


def identity() -> Tuple[str, str]:
    """(fingerprint, license_id) for this machine."""
    fingerprint = compute_fingerprint()
    return fingerprint, derive_license_id(fingerprint)
