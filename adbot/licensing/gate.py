"""
The start-up gate.

`enforce()` runs before any Telegram code loads:

    1. fingerprint the machine and derive its Licence ID
    2. open the vault, or start a fresh trial if this is the first launch
    3. check in with the server (best effort, never fatal)
    4. save whatever we now know
    5. allow, or print the expiry screen and stop

The server is authoritative *when it answers* - that is what makes dashboard
changes take effect on the next launch. When it does not answer, the local
vault decides, and because the vault holds a real expiry timestamp the trial
still ends on time with the network unplugged.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from .client import verify
from .config import (
    BLOCKING_STATUSES,
    STATUS_ACTIVE,
    STATUS_BANNED,
    STATUS_EXPIRED,
    STATUS_LIFETIME,
    STATUS_REVOKED,
    STATUS_TRIAL,
    TELEGRAM_CONTACT,
    TRIAL_DAYS,
    UNLIMITED_STATUSES,
)
from .fingerprint import device_metadata, identity
from .vault import Vault, from_iso, to_iso, utcnow

# --- terminal styling ------------------------------------------------------

ORANGE = "\x1b[38;2;255;140;66m"
RED = "\x1b[38;2;255;95;95m"
GREEN = "\x1b[38;2;126;209;129m"
DIM = "\x1b[38;2;138;138;138m"
BOLD = "\x1b[1m"
RESET = "\x1b[0m"


def _enable_ansi() -> None:
    """Turn on VT sequence processing in legacy Windows consoles."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def _prepare_console() -> None:
    """
    Make the console safe to print to before we write anything.

    A stock `cmd.exe` still reports cp1252, and printing the block-font banner
    into that raises UnicodeEncodeError - which would replace the expiry screen
    with a traceback, on the one screen a paying customer must be able to read.
    """
    _enable_ansi()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _unicode_ok() -> bool:
    encoding = getattr(sys.stdout, "encoding", None) or "ascii"
    try:
        "─│┌┐└┘█".encode(encoding)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def _say(text: str = "") -> None:
    """print() that degrades instead of raising on a legacy code page."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        print(text.encode(encoding, "replace").decode(encoding, "replace"))


def _fmt(moment: Optional[datetime]) -> str:
    if not moment:
        return "-"
    return moment.strftime("%d %b %Y at %H:%M UTC")


def _human_left(delta_seconds: float) -> str:
    seconds = int(max(0, delta_seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours:02d}h"
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


# --- state -----------------------------------------------------------------


@dataclass
class LicenseState:
    license_id: str
    fingerprint: str
    status: str
    expires_at: Optional[datetime]
    allowed: bool
    reason: str
    online: bool
    message: str = ""
    seconds_left: float = 0.0

    @property
    def is_trial(self) -> bool:
        return self.status == STATUS_TRIAL

    @property
    def is_lifetime(self) -> bool:
        return self.status in UNLIMITED_STATUSES

    def short(self) -> str:
        """One-line summary for the app's side panel."""
        if self.is_lifetime:
            return "licensed - lifetime"
        if self.status == STATUS_ACTIVE:
            return f"licensed - {_human_left(self.seconds_left)} left"
        if self.is_trial:
            return f"trial - {_human_left(self.seconds_left)} left"
        return self.status


_STATUS_TITLE = {
    STATUS_EXPIRED: "TRIAL EXPIRED",
    STATUS_REVOKED: "LICENCE REVOKED",
    STATUS_BANNED: "DEVICE BLOCKED",
}

_STATUS_BLURB = {
    STATUS_EXPIRED: "Your trial period has ended.",
    STATUS_REVOKED: "The licence for this device is no longer active.",
    STATUS_BANNED: "This device has been blocked from using AdBot.",
}


# --- screens ---------------------------------------------------------------


def _banner_lines() -> list:
    # The block font is drawn out of Unicode block elements, so it is only an
    # option once we know the console can render them.
    if _unicode_ok():
        try:
            from cfonts import render as cfonts_render
            import re

            raw = cfonts_render(
                "ADBOT", font="block", colors=["system"], align="left", space=False
            )
            stripped = [
                re.sub(r"\x1b\[[0-9;]*m", "", line).rstrip() for line in raw.splitlines()
            ]
            lines = [line for line in stripped if line.strip()]
            if lines and max(len(line) for line in lines) <= 76:
                return lines
        except Exception:
            pass
    return ["TELEGRAM ADBOT"]


def show_blocked(state: LicenseState) -> None:
    """The screen a customer sees when their trial or licence is over."""
    _prepare_console()
    fancy = _unicode_ok()
    h = "─" if fancy else "-"
    tl, tr, bl, br, v = ("┌", "┐", "└", "┘", "│") if fancy else ("+", "+", "+", "+", "|")

    title = _STATUS_TITLE.get(state.status, "LICENCE INVALID")
    blurb = _STATUS_BLURB.get(state.status, "This copy of AdBot is not licensed.")

    _say()
    for line in _banner_lines():
        _say(f"  {ORANGE}{line}{RESET}")
    _say()
    _say(f"  {RED}{BOLD}{title}{RESET}")
    _say()
    _say(f"  {blurb}")
    if state.expires_at and state.status == STATUS_EXPIRED:
        _say(f"  {DIM}Expired on {_fmt(state.expires_at)}.{RESET}")
    if state.message:
        _say(f"  {DIM}{state.message}{RESET}")
    _say()

    label = "  LICENCE ID   "
    box_width = max(46, len(label) + len(state.license_id) + 4)
    _say(f"  {ORANGE}{tl}{h * box_width}{tr}{RESET}")
    padding = " " * (box_width - len(label) - len(state.license_id) - 2)
    _say(
        f"  {ORANGE}{v}{RESET}{label}{BOLD}{state.license_id}{RESET}{padding}  "
        f"{ORANGE}{v}{RESET}"
    )
    _say(f"  {ORANGE}{bl}{h * box_width}{br}{RESET}")
    _say()
    _say("  To unlock AdBot, send the Licence ID above to:")
    _say()
    _say(f"      Telegram   {ORANGE}{BOLD}{TELEGRAM_CONTACT}{RESET}")
    _say()
    _say(f"  {DIM}This ID belongs to this computer only. Once your licence is{RESET}")
    _say(f"  {DIM}activated it unlocks the next time you start AdBot - there is{RESET}")
    _say(f"  {DIM}nothing to download and nothing to re-install.{RESET}")
    _say()

    try:
        input("  Press Enter to close. ")
    except (EOFError, KeyboardInterrupt):
        pass


def show_welcome(state: LicenseState) -> None:
    """Short notice on the trial path, printed before the UI takes over."""
    _prepare_console()
    _say()
    if state.is_trial:
        _say(
            f"  {ORANGE}Trial{RESET}  {_human_left(state.seconds_left)} remaining  "
            f"{DIM}(ends {_fmt(state.expires_at)}){RESET}"
        )
        _say(f"  {DIM}Licence ID {state.license_id} - send it to {TELEGRAM_CONTACT} to buy.{RESET}")
    elif state.is_lifetime:
        _say(f"  {GREEN}Licensed{RESET}  {DIM}lifetime - {state.license_id}{RESET}")
    else:
        _say(
            f"  {GREEN}Licensed{RESET}  {_human_left(state.seconds_left)} remaining  "
            f"{DIM}({state.license_id}){RESET}"
        )
    if not state.online:
        _say(f"  {DIM}Offline - using the licence stored on this machine.{RESET}")
    _say()


# --- evaluation ------------------------------------------------------------


def _evaluate(vault: Vault, record: dict, online: bool) -> LicenseState:
    now = vault.effective_now(record)
    status = str(record.get("status") or STATUS_TRIAL)
    expires_at = from_iso(record.get("expires_at"))

    if status in BLOCKING_STATUSES:
        allowed, reason = False, status
    elif status in UNLIMITED_STATUSES:
        allowed, reason = True, status
    elif expires_at and now < expires_at:
        allowed, reason = True, status
    else:
        allowed, reason = False, STATUS_EXPIRED

    return LicenseState(
        license_id=str(record.get("license_id", "")),
        fingerprint=str(record.get("fingerprint", "")),
        status=status if allowed or status in BLOCKING_STATUSES else STATUS_EXPIRED,
        expires_at=expires_at,
        allowed=allowed,
        reason=reason,
        online=online,
        message=str(record.get("message") or ""),
        seconds_left=(expires_at - now).total_seconds() if expires_at else 0.0,
    )


def check() -> LicenseState:
    """Run the full check and return the state without acting on it."""
    fingerprint, license_id = identity()
    vault = Vault(fingerprint, license_id)

    record = vault.load()
    if record is None:
        record = vault.new_trial()
    record["license_id"] = license_id
    record = vault.touch(record)

    result = verify(license_id, fingerprint, record, device_metadata())
    if result:
        # The server answered and the answer is authentic: it wins.
        record["status"] = result.status
        record["expires_at"] = result.expires_at
        record["message"] = result.message
        record["last_check"] = to_iso(utcnow())
        record["synced_at"] = result.server_time or to_iso(utcnow())
        record = vault.touch(record)

    vault.save(record)
    return _evaluate(vault, record, online=bool(result))


def enforce(show_notice: bool = True) -> LicenseState:
    """
    Gate the application. Returns on success; prints the expiry screen and
    terminates the process otherwise.
    """
    try:
        state = check()
    except Exception:
        # A licensing bug must not brick a paying customer's install. Fail open
        # only for unexpected crashes - every *expected* denial path above is
        # still a hard stop.
        return LicenseState(
            license_id="unavailable",
            fingerprint="",
            status=STATUS_ACTIVE,
            expires_at=None,
            allowed=True,
            reason="licensing unavailable",
            online=False,
        )

    if not state.allowed:
        show_blocked(state)
        sys.exit(1)

    if show_notice:
        show_welcome(state)
    return state


__all__ = [
    "LicenseState",
    "check",
    "enforce",
    "show_blocked",
    "show_welcome",
    "TRIAL_DAYS",
    "TELEGRAM_CONTACT",
]
