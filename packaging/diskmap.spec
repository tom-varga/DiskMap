# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the standalone DiskMap.app.

Build with `make app` (uv run --group build pyinstaller packaging/diskmap.spec), which also
signs the app with the local identity from `make cert` when there is one.

No custom Qt hooks are listed here: pyinstaller-hooks-contrib (a dependency of
PyInstaller itself) ships PySide6 hooks that collect its platform plugins and
data files automatically.
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata

# SPECPATH is injected into this file's namespace by PyInstaller at exec time.
PROJECT_ROOT = Path(SPECPATH).parent  # noqa: F821

# This spec runs inside the project's own venv (via `uv run --group build
# pyinstaller ...`), so diskmap is importable here for its own
# hatch-vcs-derived version - one source of truth with `diskmap --version`,
# both read via importlib.metadata.
sys.path.insert(0, str(PROJECT_ROOT / "src"))
from diskmap import __version__ as APP_VERSION  # noqa: E402

a = Analysis(
    [str(PROJECT_ROOT / "packaging" / "app_entry.py")],
    pathex=[str(PROJECT_ROOT / "src")],
    binaries=[],
    datas=[
        # Bundled so Help > DiskMap Help can show it without a network
        # connection or the source repo; gui/help_viewer.py reads it back
        # from sys._MEIPASS at the published "docs/" path.
        (str(PROJECT_ROOT / "docs" / "USER_GUIDE.md"), "docs"),
        # Without this, the frozen app's own importlib.metadata.version()
        # lookup (see diskmap/__init__.py) finds nothing and falls back to
        # "0.0.0+unknown" - PyInstaller doesn't carry a package's dist-info
        # metadata across the freeze by default.
        *copy_metadata("diskmap"),
        (str(PROJECT_ROOT / "LICENSE"), "licenses"),
        (str(PROJECT_ROOT / "packaging" / "licenses" / "*"), "licenses"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # GNU readline is under the GPL, and only an interactive Python uses it.
    excludes=["readline"],
    noarchive=False,
)

# PySide6's hooks bring every Qt plugin. These parts aren't used, and Qt's virtual keyboard mustn't
# ship: it's under the GPL, not the LGPL like the rest. Quick and Qml are only there for it.
# direct_url.json records the folder the app was built in, which includes the builder's user name.
UNUSED = ("virtualkeyboard", "qtquick", "qtqml", "qtpdf", "libqpdf", "direct_url.json")


def used(entries):
    """Leave out the files that aren't used."""
    return [e for e in entries if not any(part in e[0].lower() for part in UNUSED)]


a.binaries = used(a.binaries)
a.datas = used(a.datas)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DiskMap",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="DiskMap",
)

app = BUNDLE(
    coll,
    name="DiskMap.app",
    # A small treemap on a dark tile. Source: packaging/make_icon.py.
    icon=str(PROJECT_ROOT / "packaging" / "AppIcon.icns"),
    bundle_identifier="com.tomvarga.diskmap",
    info_plist={
        "NSHighResolutionCapable": True,
        "CFBundleShortVersionString": APP_VERSION,
        "NSHumanReadableCopyright": "Copyright © 2026 Tom Varga. MIT license.",
        # What the bundled Qt libraries need (their LC_BUILD_VERSION minos), not what Python needs.
        "LSMinimumSystemVersion": "14.4",
        # Folders the app reads without Full Disk Access still trigger these
        # standard prompts; the strings explain why.
        "NSDocumentsFolderUsageDescription": "DiskMap measures how much space your files use.",
        "NSDesktopFolderUsageDescription": "DiskMap measures how much space your files use.",
        "NSDownloadsFolderUsageDescription": "DiskMap measures how much space your files use.",
        "NSRemovableVolumesUsageDescription": "DiskMap measures how much space your files use.",
        "NSNetworkVolumesUsageDescription": "DiskMap measures how much space your files use.",
    },
)
