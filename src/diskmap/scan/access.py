"""What the app may read, and the two ways to see more: Full Disk Access and admin scans.

See "Seeing everything" in docs/PLAN.md.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import BinaryIO

from . import store
from .online import ONLINE_ONLY
from .tree import Dir, Tree
from .walker import Progress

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
    if err == ONLINE_ONLY:
        return "only in iCloud or another online service, so not downloaded"
    return os.strerror(err) if err > 0 else "unreadable"


class AdminScanError(Exception):
    """The admin scan didn't produce a result."""


class AdminScanCancelled(AdminScanError):
    """The password prompt was cancelled."""


@contextlib.contextmanager
def acting_as(owner: tuple[int, int] | None) -> Iterator[None]:
    """Give up root's rights for a while, for those of ``owner`` (user and group ids).

    The admin scan's worker opens its files this way. They're in a folder the user can change, so
    another of the user's programs could put a link there: root would follow it and overwrite a
    file the user can't touch. With the user's own rights, the link leads nowhere new.

    The rights belong to the whole process, so no scan may be running meanwhile. Without root's
    rights, or without an owner, this does nothing.

    Extra groups are dropped for good. macOS can list more of them than ``setgroups`` accepts (16),
    so they can't always be put back, and root can read everything without them.
    """
    if owner is None or not is_root():
        yield
        return
    uid, gid = owner
    old_gid = os.getegid()
    os.setgroups([gid])
    os.setegid(gid)
    os.seteuid(uid)
    try:
        yield
    finally:
        os.seteuid(0)
        os.setegid(old_gid)


def create_private(path: Path) -> BinaryIO:
    """Create the file ``path``, readable only by its owner, and open it for writing.

    Raises:
        OSError: if anything is there already, even a link.
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    return os.fdopen(os.open(path, flags, 0o600), "wb", buffering=0)


def _worker_base() -> list[str]:
    """Return the command that runs this app's CLI, from the packaged app or this checkout."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    # -B: as root, don't write root-owned .pyc files into the checkout.
    return [sys.executable, "-B", "-m", "diskmap"]


def _worker_options(threads: int, progress: str | None, stop: str | None) -> list[str]:
    # Whose files the worker's output is: it creates them with this user's rights, not root's.
    options = ["--threads", str(threads), "--owner", f"{os.getuid()}:{os.getgid()}"]
    if progress:
        options += ["--progress", progress]
    if stop:
        options += ["--stop", stop]
    return options


def worker_command(
    real_root: str,
    display_root: str,
    out: str,
    threads: int,
    progress: str | None = None,
    stop: str | None = None,
) -> list[str]:
    """Return the command that runs the scan worker on one folder."""
    return [
        *_worker_base(),
        "scan-worker",
        real_root,
        "--display-root",
        display_root,
        "--out",
        out,
        *_worker_options(threads, progress, stop),
    ]


def growth_command(real_root: str) -> list[str]:
    """Return the command that works out what changed in a saved scan (see diskmap.growth)."""
    return [*_worker_base(), "growth-worker", real_root]


def folders_command(
    folders: str, out_dir: str, threads: int, progress: str | None = None, stop: str | None = None
) -> list[str]:
    """Return the command that runs the scan worker on the folders listed in ``folders``."""
    return [
        *_worker_base(),
        "scan-worker",
        "--folders",
        folders,
        "--out",
        out_dir,
        *_worker_options(threads, progress, stop),
    ]


def _applescript_string(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def admin_script(command: list[str], prompt: str = ADMIN_PROMPT) -> str:
    """Return the AppleScript that runs ``command`` as root after the macOS password prompt."""
    return (
        f"do shell script {_applescript_string(shlex.join(command))} "
        f"with prompt {_applescript_string(prompt)} with administrator privileges"
    )


def run_as_admin(
    command: list[str], prompt: str = ADMIN_PROMPT
) -> subprocess.CompletedProcess[str]:
    """Run ``command`` as root through osascript, which asks for the password first.

    ``prompt`` is shown in the password dialog, saying what the password is for.
    """
    return subprocess.run(
        ["osascript", "-e", admin_script(command, prompt)], capture_output=True, text=True
    )


def locked(denied: Iterable[Dir]) -> list[Dir]:
    """Return the folders among ``denied`` (from :meth:`Tree.denied`) that an administrator could read.

    Folders blocked by privacy protection (``EPERM``) are left out: root can't read them either.
    Every folder returned is empty in its tree, since nothing in it was seen.
    """
    return [d for d in denied if d.error == errno.EACCES]


class _AdminWorker:
    """The scan worker, run as root after macOS asks for an administrator's password.

    The worker only reads folders. It talks to the app through files in a private temporary
    folder, which this object removes when the scan ends:
    - the results, loaded by ``run``
    - its progress, rewritten a few times a second and read by :meth:`progress`
    - a stop request, created by :meth:`cancel`. The app can't stop a root process itself, so
      the worker checks for this file and stops cleanly.
    """

    command: list[str]

    def __init__(self) -> None:
        self._dir = tempfile.mkdtemp(prefix="diskmap-")
        self.progress_path = os.path.join(self._dir, "progress.json")
        self.stop_path = os.path.join(self._dir, "stop")

    def _run_worker(self) -> None:
        """Ask for the password and run the worker.

        Raises:
            AdminScanCancelled: if the password prompt was cancelled.
            AdminScanError: if the scan failed.
        """
        result = run_as_admin(self.command)
        if result.returncode != 0:
            message = result.stderr.strip()
            if "(-128)" in message:
                raise AdminScanCancelled("The password prompt was cancelled.")
            raise AdminScanError(message or f"osascript exited with {result.returncode}")

    def _clean_up(self) -> None:
        shutil.rmtree(self._dir, ignore_errors=True)

    def progress(self) -> Progress | None:
        """Return the worker's latest progress, or None until it has started."""
        try:
            with open(self.progress_path) as f:
                data = json.load(f)
            return Progress(data["files"], data["dirs"], data["bytes"], data["current"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def cancel(self) -> None:
        """Ask the worker to stop."""
        with contextlib.suppress(OSError):
            Path(self.stop_path).touch()

    @property
    def stopped(self) -> bool:
        """Return True if :meth:`cancel` was called."""
        return os.path.exists(self.stop_path)


class AdminScan(_AdminWorker):
    """A scan of one folder as root (see :class:`_AdminWorker`)."""

    def __init__(self, real_root: str, display_root: str, threads: int) -> None:
        super().__init__()
        self.out = os.path.join(self._dir, "scan" + store.SUFFIX)
        self.command = worker_command(
            real_root, display_root, self.out, threads, self.progress_path, self.stop_path
        )

    def run(self) -> Tree:
        """Ask for the password, scan as root, and return the tree.

        Raises:
            AdminScanCancelled: if the password prompt was cancelled.
            AdminScanError: if the scan failed.
        """
        try:
            self._run_worker()
            try:
                return store.load(Path(self.out))
            except (OSError, ValueError) as e:
                raise AdminScanError(f"The admin scan left no readable result: {e}") from e
        finally:
            self._clean_up()


class AdminFolderScan(_AdminWorker):
    """A scan as root of only some folders: the ones a scan as the user couldn't read.

    One password prompt covers them all. :meth:`Tree.fill_in` then puts the results in place.
    """

    def __init__(self, folders: list[tuple[str, str]], threads: int) -> None:
        """Get ready to scan ``folders``: (path on disk, path shown) for each."""
        super().__init__()
        self.folders = folders
        listing = os.path.join(self._dir, "folders.json")
        with open(listing, "w") as f:
            json.dump(folders, f)
        self.command = folders_command(
            listing, self._dir, threads, self.progress_path, self.stop_path
        )

    def run(self) -> list[Tree] | None:
        """Ask for the password, scan each folder as root, and return their trees in order.

        Returns:
            None if the scan was stopped before every folder was read.

        Raises:
            AdminScanCancelled: if the password prompt was cancelled.
            AdminScanError: if the scan failed.
        """
        try:
            self._run_worker()
            if self.stopped:
                return None
            try:
                trees = [
                    store.load(Path(self._dir) / f"{i}{store.SUFFIX}")
                    for i in range(len(self.folders))
                ]
            except (OSError, ValueError) as e:
                raise AdminScanError(f"The admin scan left no readable result: {e}") from e
            return None if any(t.cancelled for t in trees) else trees
        finally:
            self._clean_up()


def admin_scan(real_root: str, display_root: str, threads: int) -> Tree:
    """Scan as root, after macOS asks for an administrator's password (see :class:`AdminScan`).

    Raises:
        AdminScanCancelled: if the password prompt was cancelled.
        AdminScanError: if the scan failed.
    """
    return AdminScan(real_root, display_root, threads).run()
