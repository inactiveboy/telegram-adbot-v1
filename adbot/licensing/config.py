"""
Licensing constants.

Everything here can be overridden with an environment variable so a developer
can point a local build at a local server without editing source. The baked
defaults are what ship inside AdBot.exe.

A shared secret compiled into a distributed binary is extractable by anyone
willing to reverse engineer it - that is true of every offline-capable licence
scheme. What it does buy you is a hard stop on casual sharing: copying the exe,
the vault, or the sessions folder to a second machine will not work, and a
tampered vault fails its HMAC. Treat it as a lock on an honest door, not a safe.
"""

from __future__ import annotations

import os
import sys

# A frozen build ignores the environment completely. Otherwise anyone could set
# ADBOT_LICENSE_SERVER=http://localhost:9000, run their own "server" and answer
# their own licence checks. In a source checkout the overrides are just a
# convenience for pointing a dev build at a dev server.
FROZEN = bool(getattr(sys, "frozen", False))


def _env(name: str, default: str) -> str:
    if FROZEN:
        return default
    value = os.environ.get(name, "").strip()
    return value or default


# --- identity -------------------------------------------------------------

APP_NAME = "AdBot"
APP_VERSION = "2.0.0"

# Where buyers send their Licence ID.
TELEGRAM_CONTACT = "@imposeds"

# --- server ---------------------------------------------------------------

# Set by the build script / overridden with ADBOT_LICENSE_SERVER.
LICENSE_SERVER = _env("ADBOT_LICENSE_SERVER", "https://adbot-license.vercel.app").rstrip("/")

VERIFY_ENDPOINT = f"{LICENSE_SERVER}/api/verify"

# Real secrets live in _secrets.py, which is gitignored and exists only on the
# build machine - this repository is public and a published shared secret makes
# forged licence responses trivial. See _secrets.example.py.
try:
    from ._secrets import SHARED_SECRET as _BAKED_SECRET
    from ._secrets import VAULT_SALT as _BAKED_SALT
except ImportError:  # pragma: no cover - source checkouts without secrets
    _BAKED_SECRET = "development-only-secret-replace-me"
    _BAKED_SALT = "00000000000000000000000000000000"

# Request signing. Must match LICENSE_SECRET in the Vercel project.
SHARED_SECRET = _env("ADBOT_LICENSE_SECRET", _BAKED_SECRET)

# Vault key derivation salt. Changing this invalidates every existing vault.
VAULT_SALT = bytes.fromhex(_env("ADBOT_VAULT_SALT", _BAKED_SALT))

# True when this build can actually talk to production. A build without real
# secrets still runs, it just gets rejected - which is the safe failure.
SECRETS_CONFIGURED = _BAKED_SECRET != "development-only-secret-replace-me"

# --- policy ---------------------------------------------------------------

TRIAL_DAYS = int(_env("ADBOT_TRIAL_DAYS", "7"))

# Network budget for the start-up check. Kept short: a slow or dead server
# must not make the app feel broken, the local clock already knows the answer.
HTTP_TIMEOUT = 8
HTTP_RETRIES = 1

# A device is "online" on the dashboard if it checked in this recently.
ONLINE_WINDOW_SECONDS = 300

# Statuses the server may return.
STATUS_TRIAL = "trial"
STATUS_ACTIVE = "active"
STATUS_LIFETIME = "lifetime"
STATUS_EXPIRED = "expired"
STATUS_REVOKED = "revoked"
STATUS_BANNED = "banned"

BLOCKING_STATUSES = (STATUS_REVOKED, STATUS_BANNED)
UNLIMITED_STATUSES = (STATUS_LIFETIME,)
