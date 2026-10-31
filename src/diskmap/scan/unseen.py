"""Space a whole-volume scan couldn't see, and what macOS says about why.

A volume's used space (``ATTR_VOL_SPACEUSED``) minus everything the scan found is "not scanned".
Some of the causes can be named and measured:
- folders the scan wasn't allowed to read
- local Time Machine snapshots (counted with ``tmutil``; their sizes need root)
- purgeable space, which macOS frees when space runs low. That's the difference between free
  space "for important usage" and plain free space. Some of it can sit inside folders the scan
  did see, such as caches and iCloud files that can be downloaded again.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from .tree import Tree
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


def explain(tree: Tree) -> Unseen | None:
    """Gather what's known about the space ``tree`` didn't see, or None if not a whole volume."""
    vol = scanned_volume(tree.real_root)
    if vol is None:
        return None
    denied = sorted((d.path(), d.error) for d in tree.dirs() if d.error)
    return Unseen(
        volume=vol,
        found=tree.root.size,
        unseen=max(0, vol.used - tree.root.size),
        denied=denied,
        snapshots=local_snapshots(vol.mount_point),
        purgeable=purgeable(vol.mount_point, vol.available),
    )
