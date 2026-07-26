#!/usr/bin/env python3
"""
AdBot launcher.

Two jobs, in this order:

    1. clear the licence gate - trial, paid, or blocked
    2. hand over to the terminal UI

Nothing from `adbot.app` is imported until the gate has passed, so a blocked
copy never gets as far as loading Telethon or touching a session file.

    python main.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# Running straight out of a clone, with no install step.
sys.path.insert(0, str(Path(__file__).resolve().parent))


def _print_license() -> None:
    """`AdBot.exe --license` - what support will ask a customer to run."""
    from adbot.licensing import APP_VERSION, LICENSE_SERVER, TELEGRAM_CONTACT, check
    from adbot.licensing.gate import show_welcome

    state = check()
    print(f"  AdBot {APP_VERSION}")
    print(f"  Server       {LICENSE_SERVER}")
    print(f"  Licence ID   {state.license_id}")
    print(f"  Status       {state.status}")
    print(f"  Allowed      {'yes' if state.allowed else 'no'}")
    print(f"  Reachable    {'yes' if state.online else 'no'}")
    if state.expires_at:
        print(f"  Expires      {state.expires_at.strftime('%d %b %Y at %H:%M UTC')}")
    print(f"  Contact      {TELEGRAM_CONTACT}")
    if state.allowed:
        show_welcome(state)


def main() -> None:
    if any(arg in ("--license", "--licence", "-l") for arg in sys.argv[1:]):
        _print_license()
        return

    if any(arg in ("--version", "-V") for arg in sys.argv[1:]):
        from adbot.licensing import APP_VERSION

        print(f"AdBot {APP_VERSION}")
        return

    from adbot.licensing import enforce

    # Returns on success; prints the expiry screen and exits otherwise.
    state = enforce(show_notice=False)

    from adbot import app

    app.LICENSE_STATE = state
    app.main()


if __name__ == "__main__":
    main()
