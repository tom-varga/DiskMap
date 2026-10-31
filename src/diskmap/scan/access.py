"""What the app may read, and the two ways to see more: Full Disk Access and admin scans.

See "Seeing everything" in docs/PLAN.md.
"""

from __future__ import annotations

import errno
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from . import store
from .tree import Tree

#: Opens System Settings at Privacy & Security > Full Disk Access.
FDA_SETTINGS_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"

# Folders that macOS opens only to apps with Full Disk Access. The first that exists decides.
_PROTECTED = (
    "~/Library/Application Support/com.apple.TCC",
    "~/Library/Safari",
    "~/Library/Mail",
    "/Library/Application Support/com.apple.TCC",
)

ADMIN_PROMPT = "DiskMap wants to scan folders that only an administrator can read."


def full_disk_access() -> bool | None:
    """Return whether this process has Full Disk Access, or None if there was nothing to test.

    macOS grants it to the app the user launched (for a command run in a terminal, the terminal
    app), so the answer can differ between the CLI and the packaged app.
    """
    for p in _PROTECTED:
        try:
            with os.scandir(os.path.expanduser(p)) as it:
                next(it, None)
            return True
        except FileNotFoundError:
            continue
        except OSError:
            return False
    return None


def open_full_disk_access_settings() -> None:
    """Open the Full Disk Access list in System Settings."""
    subprocess.run(["open", FDA_SETTINGS_URL], check=False)


def is_root() -> bool:
    """Return True when running as root, as the admin scan worker does."""
    return os.geteuid() == 0


def why_denied(err: int) -> str:
    """Explain an errno from reading a folder in terms of what would let the app in."""
    if err == errno.EPERM:
        return "blocked by macOS privacy protection"
    if err == errno.EACCES:
        return "readable only by its owner or an administrator"
    return os.strerror(err) if err > 0 else "unreadable"


class AdminScanError(Exception):
    """The admin scan didn't produce a result."""


class AdminScanCancelled(AdminScanError):
    """The password prompt was cancelled."""


def worker_command(real_root: str, display_root: str, out: str, threads: int) -> list[str]:
    """Return the command that runs the scan worker, from this app or this checkout."""
    if getattr(sys, "frozen", False):
        base = [sys.executable]
    else:
        # -B: as root, don't write root-owned .pyc files into the checkout.
        base = [sys.executable, "-B", "-m", "diskmap"]
    return [
        *base,
        "scan-worker",
        real_root,
        "--display-root",
        display_root,
        "--out",
        out,
        "--threads",
        str(threads),
    ]


def _applescript_string(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def admin_script(command: list[str]) -> str:
    """Return the AppleScript that runs ``command`` as root after the macOS password prompt."""
    return (
        f"do shell script {_applescript_string(shlex.join(command))} "
        f"with prompt {_applescript_string(ADMIN_PROMPT)} with administrator privileges"
    )


def admin_scan(real_root: str, display_root: str, threads: int) -> Tree:
    """Scan as root, after macOS asks for an administrator's password.

    The worker only reads folders and writes its result to a private temporary folder, which is
    loaded here. It never changes anything else.

    Raises:
        AdminScanCancelled: if the password prompt was cancelled.
        AdminScanError: if the scan failed.
    """
    with tempfile.TemporaryDirectory(prefix="diskmap-") as tmp:
        out = os.path.join(tmp, "scan" + store.SUFFIX)
        script = admin_script(worker_command(real_root, display_root, out, threads))
        result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if result.returncode != 0:
            message = result.stderr.strip()
            if "(-128)" in message:
                raise AdminScanCancelled("The password prompt was cancelled.")
            raise AdminScanError(message or f"osascript exited with {result.returncode}")
        try:
            return store.load(Path(out))
        except (OSError, ValueError) as e:
            raise AdminScanError(f"The admin scan left no readable result: {e}") from e
