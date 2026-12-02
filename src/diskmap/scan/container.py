"""The other volumes sharing a scanned volume's space: macOS itself, swap, startup files.

On APFS, every volume in a container shares its space. The startup disk's container holds the
Data volume (what a scan of Macintosh HD reads) beside the sealed macOS system, the Preboot and
Recovery volumes, and the VM volume where swap files go. A scan can't see them, but they take
space, so the map shows them as blocks of their own. ``diskutil apfs list`` gives their sizes,
without administrator rights, in a fraction of a second.
"""

from __future__ import annotations

import plistlib
import re
import subprocess
import time
from dataclasses import dataclass
from typing import Any

#: What to call a volume with each APFS role on the map.
ROLE_NAMES = {
    "System": "macOS System",
    "VM": "Swap",
    "Preboot": "Preboot",
    "Recovery": "Recovery",
    "Update": "macOS Update",
}

#: Seconds a listing is reused: swap grows and shrinks, but not from moment to moment.
REUSE_FOR = 10.0

_listing: tuple[float, dict[str, Any] | None] | None = None


@dataclass(frozen=True)
class OtherVolume:
    """A volume in the same container as the scanned one."""

    #: The volume's own name, such as ``VM``.
    volume: str
    #: Its APFS role, such as ``System`` or ``VM``, or "" if it has none.
    role: str
    #: Bytes it uses.
    size: int

    @property
    def name(self) -> str:
        """Return what to call it on the map: its role's name, or its own."""
        return ROLE_NAMES.get(self.role, self.volume)


def _diskutil() -> dict[str, Any] | None:
    """Return ``diskutil apfs list`` as a dictionary, or None if it couldn't be run."""
    global _listing
    now = time.monotonic()
    if _listing is not None and now - _listing[0] < REUSE_FOR:
        return _listing[1]
    try:
        out = subprocess.run(
            ["diskutil", "apfs", "list", "-plist"], capture_output=True, timeout=10
        )
        listing = plistlib.loads(out.stdout) if out.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, plistlib.InvalidFileException, ValueError):
        listing = None
    _listing = (now, listing)
    return listing


def forget() -> None:
    """Drop the listing kept, so the next call reads it again."""
    global _listing
    _listing = None


def other_volumes(source: str, listing: dict[str, Any] | None = None) -> list[OtherVolume] | None:
    """Return the other volumes in the container of the volume mounted from ``source``.

    Args:
        source: the device the scanned volume is mounted from, such as ``/dev/disk3s5``.
        listing: ``diskutil apfs list -plist``, already read (tests pass their own).

    Returns:
        The other volumes, largest first; an empty list if the volume isn't APFS or is alone
        in its container; None if ``diskutil`` couldn't be run.
    """
    if listing is None:
        listing = _diskutil()
        if listing is None:
            return None
    device = source.removeprefix("/dev/")
    for container in listing.get("Containers", []):
        vols = container.get("Volumes", [])
        if not any(v.get("DeviceIdentifier") == device for v in vols):
            continue
        others = [
            OtherVolume(
                str(v.get("Name", v.get("DeviceIdentifier", "?"))),
                (v.get("Roles") or [""])[0],
                int(v.get("CapacityInUse", 0)),
            )
            for v in vols
            if v.get("DeviceIdentifier") != device
        ]
        return sorted(others, key=lambda o: o.size, reverse=True)
    return []


@dataclass(frozen=True)
class Swap:
    """``sysctl vm.swapusage``: swap files' total size and how much of them is in use."""

    total: int
    used: int


_SWAP = re.compile(r"total = ([\d.]+)M\s+used = ([\d.]+)M")


def swap_usage(text: str | None = None) -> Swap | None:
    """Return how much swap there is and how much is in use, or None if unknown.

    Args:
        text: ``sysctl -n vm.swapusage``'s output, already read (tests pass their own).
    """
    if text is None:
        try:
            out = subprocess.run(
                ["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True, timeout=5
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        text = out.stdout
    m = _SWAP.search(text)
    if m is None:
        return None
    mb = 1024 * 1024
    return Swap(round(float(m[1]) * mb), round(float(m[2]) * mb))
