# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller recipe for AdBot.exe.

Build from the repo root:

    python -m PyInstaller build/AdBot.spec --noconfirm

Produces a single console executable in dist/. It carries its own Python, so
the target machine needs nothing installed.

Notes:

  * cfonts ships its fonts as package data (JSON). Static analysis cannot see
    them, so they are collected explicitly - without this the banner silently
    degrades to plain text on the customer's machine but not on yours.
  * cryptography's backend modules are imported dynamically; missing them makes
    the licence vault fall back to the weaker cipher.
  * The licence server URL and shared secret come from adbot/licensing/config.py
    and are frozen in at build time. Change them there, then rebuild.
"""

import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

# SPECPATH is injected by PyInstaller; anchoring to it means the build works
# regardless of which directory it was launched from.
ROOT = os.path.abspath(os.path.join(SPECPATH, os.pardir))

datas, binaries, hiddenimports = [], [], []

for package in ("cfonts",):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

hiddenimports += collect_submodules("cryptography.hazmat.backends")
hiddenimports += [
    "adbot",
    "adbot.app",
    "adbot.licensing",
    "adbot.licensing.client",
    "adbot.licensing.config",
    "adbot.licensing.fingerprint",
    "adbot.licensing.gate",
    "adbot.licensing.vault",
    # Gitignored, present only on the build machine. Without it the build falls
    # back to placeholder secrets and production rejects every check-in.
    "adbot.licensing._secrets",
    "cryptography.fernet",
    "cryptography.hazmat.primitives.kdf.pbkdf2",
    "winreg",
]

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Nothing here is used by the terminal UI and each one drags in weight.
    excludes=[
        "tkinter",
        "matplotlib",
        "numpy",
        "pytest",
        "IPython",
        "PySide6",
        "PyQt5",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="AdBot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
