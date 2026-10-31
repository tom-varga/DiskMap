"""Space a whole-volume scan couldn't see, and what macOS says about why.

A volume's used space (``ATTR_VOL_SPACEUSED``) minus everything the scan found is "not scanned".
Some of the causes can be named and measured:
- folders the scan wasn't allowed to read
- local Time Machine snapshots (counted with ``tmutil``; their sizes need root)
- purgeable space, which macOS frees when space runs low. That's the difference between free
  space "for important usage" and plain free space. Some of it can sit inside folders the scan
  did see, such as caches and iCloud files that can be downloaded again.

:func:`thin_snapshots` frees the snapshots' share, as macOS would when space runs low. Besides
Move to Trash, it's the only change DiskMap makes, and only after the user confirms.
"""

from __future__ import annotations

import errno
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .tree import Dir, Tree
from .volumes import Volume, scanned_volume, volume_for


@dataclass(frozen=True)
class Space:
    """The blocks shown beside a whole volume's contents."""

    free: int
    unseen: int
    #: The sealed macOS system volume, when the scan is of the startup disk; otherwise 0.
    system: int


@dataclass(frozen=True)
class Unseen:
    """Why part of a volume wasn't seen."""

    volume: Volume
    found: int
    unseen: int
    #: Folders that couldn't be read, as ``(path shown, errno)``, by path.
    denied: list[tuple[str, int]]
    #: Local Time Machine snapshots, or None if that couldn't be found out.
    snapshots: int | None
    #: Bytes macOS could free on demand, or None if unknown.
    purgeable: int | None

    @property
    def blocked(self) -> int:
        """Return how many folders macOS privacy protection kept from the scan."""
        return sum(1 for _, err in self.denied if err == errno.EPERM)

    @property
    def locked(self) -> int:
        """Return how many other folders couldn't be read, mostly ones only root can open."""
        return len(self.denied) - self.blocked


def space(tree: Tree) -> Space | None:
    """Return the extra blocks for ``tree``, or None if it isn't a whole volume."""
    vol = scanned_volume(tree.real_root)
    if vol is None:
        return None
    system = 0
    if tree.root.name == "/":
        try:
            system = volume_for("/").used
        except OSError:
            system = 0
    return Space(free=vol.available, unseen=max(0, vol.used - tree.root.size), system=system)


def local_snapshots(mount_point: str) -> int | None:
    """Return how many local Time Machine snapshots the volume has, or None if unknown."""
    try:
        out = subprocess.run(
            ["tmutil", "listlocalsnapshots", mount_point],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return sum(1 for line in out.stdout.splitlines() if line.startswith("com.apple."))


def purgeable(mount_point: str, available: int) -> int | None:
    """Return the bytes macOS could free on demand, or None if unknown."""
    try:
        from Foundation import NSURL, NSURLVolumeAvailableCapacityForImportantUsageKey
    except ImportError:
        return None
    url = NSURL.fileURLWithPath_(mount_point)
    key = NSURLVolumeAvailableCapacityForImportantUsageKey
    values, _error = url.resourceValuesForKeys_error_([key], None)
    if values is None or values.get(key) is None:
        return None
    return max(0, int(values[key]) - available)


def explain(tree: Tree, denied: Iterable[Dir] | None = None) -> Unseen | None:
    """Gather what's known about the space ``tree`` didn't see, or None if not a whole volume.

    Args:
        denied: ``tree.denied()``, if already known. Finding it walks every folder, which takes
            most of the time.
    """
    vol = scanned_volume(tree.real_root)
    if vol is None:
        return None
    return Unseen(
        volume=vol,
        found=tree.root.size,
        unseen=max(0, vol.used - tree.root.size),
        denied=sorted((d.path(), d.error) for d in (tree.denied() if denied is None else denied)),
        snapshots=local_snapshots(vol.mount_point),
        purgeable=purgeable(vol.mount_point, vol.available),
    )


#: Opens System Settings at General > Storage, where macOS's own tools free space.
STORAGE_SETTINGS_URL = "x-apple.systempreferences:com.apple.settings.Storage"

#: Seconds between checks of free space while it settles (tests make it shorter).
SETTLE_STEP = 0.5

THIN_PROMPT = "DiskMap wants to remove local Time Machine snapshots to free space."


def open_storage_settings() -> None:
    """Open General > Storage in System Settings."""
    subprocess.run(["open", STORAGE_SETTINGS_URL], check=False)


@dataclass(frozen=True)
class Thinned:
    """What removing local snapshots did."""

    #: Snapshots before and after, or None where they couldn't be counted.
    before: int | None
    after: int | None
    #: How much more space the volume has free.
    freed: int


def thin_snapshots(
    mount_point: str, as_admin: Callable[..., subprocess.CompletedProcess[str]] | None = None
) -> Thinned:
    """Remove the volume's local Time Machine snapshots, to free the space they hold.

    Runs ``tmutil thinlocalsnapshots`` at the highest urgency, asking for as much space as the
    volume holds: macOS then removes snapshots, oldest first, as it does when space runs low.
    Backups on backup disks aren't touched. If tmutil refuses as the user, it's run again as root,
    after the macOS password prompt.

    Args:
        as_admin: runs a command as root (default: :func:`access.run_as_admin`).

    Raises:
        access.AdminScanCancelled: if the password prompt was cancelled.
        OSError: if the snapshots couldn't be removed, with tmutil's explanation.
    """
    from . import access

    run_admin = as_admin or access.run_as_admin
    vol = volume_for(mount_point)
    before = local_snapshots(mount_point)
    command = ["tmutil", "thinlocalsnapshots", mount_point, str(vol.capacity), "4"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=600)
    if result.returncode != 0:
        result = run_admin(command, prompt=THIN_PROMPT)
        if result.returncode != 0:
            message = result.stderr.strip() or result.stdout.strip()
            if "(-128)" in message:
                raise access.AdminScanCancelled("The password prompt was cancelled.")
            raise OSError(message or f"tmutil exited with {result.returncode}")
    # APFS hands the space back over a few seconds after the snapshots go: wait (up to 15 s) until
    # free space has held steady for 2 s.
    free, steady = volume_for(mount_point).available, 0
    for _ in range(int(15 / SETTLE_STEP)):
        time.sleep(SETTLE_STEP)
        now = volume_for(mount_point).available
        steady = steady + 1 if now <= free else 0
        free = max(free, now)
        if steady * SETTLE_STEP >= 2:
            break
    return Thinned(before, local_snapshots(mount_point), max(0, free - vol.available))
