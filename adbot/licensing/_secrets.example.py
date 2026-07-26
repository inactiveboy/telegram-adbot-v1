"""
Build secrets - COPY THIS FILE TO `_secrets.py` AND FILL IT IN.

`_secrets.py` is gitignored and must never be committed. This repository is
public, and the shared secret is the one value that makes forged licence
responses impossible: publish it and anyone can point their hosts file at a
local script, sign a `{"status": "lifetime"}` reply themselves and walk past
the gate.

The real values live in exactly two places:

    adbot/licensing/_secrets.py     on your build machine only
    LICENSE_SECRET                  in the Vercel project's environment

They must match byte for byte. Generate a fresh pair with:

    python -c "import secrets; print(secrets.token_hex(32)); print(secrets.token_hex(16))"

Changing SHARED_SECRET invalidates every licence already issued.
Changing VAULT_SALT invalidates every local vault on every customer machine.
Treat both as permanent once you have paying users.

Without `_secrets.py` the app still runs from source using the placeholders
below, which is enough to develop against a local server - but a build made
that way will be rejected by the production server, which is the intended
failure mode.
"""

# 64 hex characters. Must equal LICENSE_SECRET on the licence server.
SHARED_SECRET = "development-only-secret-replace-me"

# 32 hex characters. Salt for the local vault's key derivation.
VAULT_SALT = "00000000000000000000000000000000"
