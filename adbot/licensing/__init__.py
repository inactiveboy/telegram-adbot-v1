"""
Device-bound licensing and trial management for AdBot.

    from adbot.licensing import enforce
    state = enforce()          # returns, or prints the expiry screen and exits

Modules:

    config       constants, all overridable by environment variable
    fingerprint  machine identity -> Licence ID
    vault        encrypted, HMAC-signed, machine-bound local record
    client       signed HTTP check-in against the licensing server
    gate         orchestration plus the terminal screens
"""

from .config import (
    APP_VERSION,
    LICENSE_SERVER,
    TELEGRAM_CONTACT,
    TRIAL_DAYS,
)
from .fingerprint import derive_license_id, device_metadata, identity
from .gate import LicenseState, check, enforce, show_blocked, show_welcome
from .vault import Vault

__all__ = [
    "APP_VERSION",
    "LICENSE_SERVER",
    "LicenseState",
    "TELEGRAM_CONTACT",
    "TRIAL_DAYS",
    "Vault",
    "check",
    "derive_license_id",
    "device_metadata",
    "enforce",
    "identity",
    "show_blocked",
    "show_welcome",
]
