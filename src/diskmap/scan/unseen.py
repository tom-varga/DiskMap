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

import contextlib
import errno
import os
import re
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from . import container
from .container import OtherVolume
from .tree import Dir, Tree
from .volumes import Volume, scanned_volume, volume_for


@dataclass(frozen=True)
class Space:
    """The blocks shown beside a whole volume's contents."""

    free: int
    unseen: int
    #: The other volumes sharing the volume's space, such as macOS itself and swap.
    others: tuple[OtherVolume, ...] = ()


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
    #: Deleted files that apps still have open, by app, largest first; None if unknown.
    open_deleted: tuple[OpenDeleted, ...] | None = None
    #: When each local snapshot was taken (Unix time), oldest first.
    snapshot_times: tuple[float, ...] = ()

    @property
    def open_deleted_size(self) -> int:
        """Return the space deleted files that apps still have open take."""
        return sum(o.size for o in self.open_deleted or ())

    @property
    def unmeasured(self) -> int:
        """Return how much of the unseen space no app can measure."""
        return max(0, self.unseen - self.open_deleted_size)

    def protected_groups(self) -> list[tuple[str, list[tuple[str, int]]]]:
        """Return the folders that couldn't be read, grouped by what they're for."""
        return group_denied(self.denied)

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
    others = container.other_volumes(vol.source)
    if others is None:  # diskutil failed: at least show the macOS system volume
        others = []
        if tree.root.name == "/":
            with contextlib.suppress(OSError):
                others = [container.OtherVolume("Macintosh HD", "System", volume_for("/").used)]
    return Space(
        free=vol.available,
        unseen=max(0, vol.used - tree.root.size),
        others=tuple(o for o in others if o.size > 0),
    )


def _snapshot_names(mount_point: str) -> list[str] | None:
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
    return [line.strip() for line in out.stdout.splitlines() if line.startswith("com.apple.")]


def local_snapshots(mount_point: str) -> int | None:
    """Return how many local Time Machine snapshots the volume has, or None if unknown."""
    names = _snapshot_names(mount_point)
    return None if names is None else len(names)


_SNAPSHOT_TIME = re.compile(r"\.(\d{4}-\d{2}-\d{2}-\d{6})\.")


def snapshot_times(names: Iterable[str]) -> tuple[float, ...]:
    """Return when each snapshot was taken (Unix time), oldest first.

    The time is read from names like ``com.apple.TimeMachine.2026-11-30-111214.local``. Names
    without one are left out.
    """
    found = []
    for name in names:
        m = _SNAPSHOT_TIME.search(name)
        if m is not None:
            found.append(time.mktime(time.strptime(m[1], "%Y-%m-%d-%H%M%S")))
    return tuple(sorted(found))


@dataclass(frozen=True)
class OpenDeleted:
    """Deleted files that one app still has open. They take space until it closes them."""

    app: str
    files: int
    size: int


def app_name(command: str) -> str:
    """Return the app a process belongs to: ``Google Chrome Helper (GPU)`` is Google Chrome."""
    return command.split(" Helper")[0].strip() or command


def open_deleted(
    mount_point: str, lsof_output: str | None = None
) -> tuple[OpenDeleted, ...] | None:
    """Return the deleted files on the volume that apps still have open, by app, largest first.

    A deleted file's space comes back only when the last app holding it closes it. Until then
    it has no name in any folder, so no scan can find it. ``lsof`` lists only the current
    user's processes, so files held by system processes are left out.

    Args:
        lsof_output: ``lsof -nP +c 0 +L1 -F ctDisn``'s output, already read (tests pass their own).

    Returns:
        None if ``lsof`` couldn't be run.
    """
    if lsof_output is None:
        try:
            out = subprocess.run(
                ["lsof", "-nP", "+c", "0", "+L1", "-F", "ctDisn"],
                capture_output=True,
                text=True,
                errors="surrogateescape",
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        # lsof exits 1 when some processes couldn't be looked at; what it printed still counts.
        if out.returncode not in (0, 1):
            return None
        lsof_output = out.stdout
    try:
        device = os.stat(mount_point).st_dev
    except OSError:
        return None
    seen: dict[tuple[int, str], tuple[str, int]] = {}
    command = ""
    record: dict[str, str] = {}

    def finish() -> None:
        if record.get("t") == "REG" and "i" in record and "D" in record and "s" in record:
            try:
                dev = int(record["D"], 0)
                size = int(record["s"])
            except ValueError:
                return
            if dev == device:
                seen.setdefault((dev, record["i"]), (app_name(command), size))

    for line in lsof_output.splitlines():
        if not line:
            continue
        field, value = line[0], line[1:]
        if field in "pf":
            finish()
            record = {}
        if field == "c":
            command = value
        elif field != "p":
            record[field] = value
    finish()
    by_app: dict[str, list[int]] = {}
    for app, size in seen.values():
        by_app.setdefault(app, []).append(size)
    found = [OpenDeleted(app, len(sizes), sum(sizes)) for app, sizes in by_app.items()]
    return tuple(sorted(found, key=lambda o: (-o.size, o.app)))


#: What the folders macOS keeps from every app are for, matched against their paths in order.
PROTECTED_KINDS = (
    ("Apple Intelligence models", ("/com_apple_MobileAsset_UAF_", "/AppleIntelligencePlatform")),
    ("Spotlight's index", ("/var/db/Spotlight",)),
    ("Apps' private temporary files and caches", ("/private/var/folders/",)),
    ("System caches", ("/Library/Caches/",)),
    ("macOS's own databases and settings", ("/private/var/",)),
)
OTHER_PROTECTED = "Other folders"


def group_denied(denied: Iterable[tuple[str, int]]) -> list[tuple[str, list[tuple[str, int]]]]:
    """Group the folders a scan couldn't read by what they're for.

    The groups come in :data:`PROTECTED_KINDS`'s order, with :data:`OTHER_PROTECTED` last.
    """
    groups: dict[str, list[tuple[str, int]]] = {}
    for path, err in denied:
        kind = next(
            (name for name, marks in PROTECTED_KINDS if any(m in path for m in marks)),
            OTHER_PROTECTED,
        )
        groups.setdefault(kind, []).append((path, err))
    order = [name for name, _ in PROTECTED_KINDS] + [OTHER_PROTECTED]
    return [(name, groups[name]) for name in order if name in groups]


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
    names = _snapshot_names(vol.mount_point)
    return Unseen(
        volume=vol,
        found=tree.root.size,
        unseen=max(0, vol.used - tree.root.size),
        denied=sorted((d.path(), d.error) for d in (tree.denied() if denied is None else denied)),
        snapshots=None if names is None else len(names),
        purgeable=purgeable(vol.mount_point, vol.available),
        open_deleted=open_deleted(vol.mount_point),
        snapshot_times=snapshot_times(names or ()),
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
