"""The map's colors: one hue per top-level folder, shaded by depth, or one per kind of file."""

from __future__ import annotations

import math
from functools import cache

from PySide6.QtGui import QColor

from ..layout import treemap as tm

# Hues in degrees, handed out to top-level folders largest first: green, teal, blue, purple,
# violet, orange, then the in-betweens.
HUES = (122, 172, 208, 262, 292, 28, 48, 340, 150, 190, 232, 4)

#: Space the volume has free.
FREE = QColor("#141414")
#: Space the scan couldn't see.
UNSEEN = QColor("#9a9a9a")
#: The sealed macOS system volume.
SYSTEM = QColor("#4f5763")
#: Other volumes sharing the disk's space, such as Preboot and Recovery.
VOLUME = QColor("#68717e")
#: Swap files, on the VM volume.
SWAP = QColor("#76596d")
#: Items on the ignore list.
IGNORED = QColor("#d4d4d4")
IGNORED_HATCH = QColor("#a8a8a8")
LIGHT_TEXT = QColor("#f2f2f7")


def extra_fill(kind: int) -> QColor:
    """Return the color of an extra block: free space, not scanned, or another volume."""
    return {
        tm.FREE: FREE,
        tm.UNSEEN: UNSEEN,
        tm.SYSTEM: SYSTEM,
        tm.VOLUME: VOLUME,
        tm.SWAP: SWAP,
    }[kind]


TEXT = QColor("#1c1c1e")
MUTED_TEXT = QColor("#48484a")


def _hue(group: int) -> float | None:
    return HUES[group % len(HUES)] / 360 if group >= 0 else None


@cache
def folder_fill(group: int, depth: int) -> QColor:
    """Return a folder's color. Alternate levels are slightly lighter, to tell them apart."""
    h = _hue(group)
    light = 0.60 if depth % 2 else 0.54
    if h is None:
        return QColor.fromHslF(0, 0, light + 0.12)
    return QColor.fromHslF(h, 0.52, light)


@cache
def folder_edge(group: int) -> QColor:
    """Return the outline color for a folder."""
    h = _hue(group)
    return QColor.fromHslF(0, 0, 0.38) if h is None else QColor.fromHslF(h, 0.45, 0.32)


@cache
def file_fill(group: int) -> QColor:
    """Return the color of a file tile: a pale tint of its folder's hue."""
    h = _hue(group)
    return QColor.fromHslF(0, 0, 0.95) if h is None else QColor.fromHslF(h, 0.40, 0.94)


@cache
def file_shade(group: int) -> QColor:
    """Return the darker tint at the bottom of a file tile's gradient."""
    h = _hue(group)
    return QColor.fromHslF(0, 0, 0.86) if h is None else QColor.fromHslF(h, 0.30, 0.85)


@cache
def file_edge(group: int) -> QColor:
    """Return the outline color for a file tile."""
    h = _hue(group)
    return QColor.fromHslF(0, 0, 0.55) if h is None else QColor.fromHslF(h, 0.35, 0.50)


def online_fill(color: QColor) -> QColor:
    """Return ``color`` faded towards white, for a file that's only online."""
    return QColor.fromRgbF(*(0.4 * c + 0.6 for c in (color.redF(), color.greenF(), color.blueF())))


# Coloring by kind of file (see diskmap.layout.kinds), in kind order. Mostly the Okabe-Ito
# palette, which stays distinct for the common kinds of color blindness. Video and Photos, the
# largest kinds on most Macs, are as far apart as it allows (vermilion and yellow); Archives is
# brown, Caches a dark slate, and Other light grey.
KIND_BASES = (
    QColor("#d55e00"),  # Video: vermilion
    QColor("#f0e442"),  # Photos and Images: yellow
    QColor("#cc79a7"),  # Music and Audio: reddish purple
    QColor("#0072b2"),  # Documents: blue
    QColor("#8c6d46"),  # Archives and Disk Images: brown
    QColor("#56b4e9"),  # Apps: sky blue
    QColor("#009e73"),  # Developer: bluish green
    QColor("#5f6b73"),  # Caches: slate
    QColor("#b4b4b4"),  # Other: grey
)


def _towards_white(c: QColor, amount: float) -> QColor:
    return QColor.fromRgbF(
        c.redF() + (1 - c.redF()) * amount,
        c.greenF() + (1 - c.greenF()) * amount,
        c.blueF() + (1 - c.blueF()) * amount,
    )


@cache
def kind_fill(kind: int) -> QColor:
    """Return the top of a file tile's gradient when coloring by kind: light enough for text."""
    return _towards_white(KIND_BASES[kind], 0.45)


@cache
def kind_shade(kind: int) -> QColor:
    """Return the bottom of a file tile's gradient when coloring by kind."""
    return _towards_white(KIND_BASES[kind], 0.22)


@cache
def kind_edge(kind: int) -> QColor:
    """Return a file tile's outline when coloring by kind."""
    return KIND_BASES[kind].darker(150)


# Coloring by change since an earlier scan (see diskmap.layout.changes): red for what grew, blue
# for what shrank, orange for what's new, stronger the bigger the change; pale grey if unchanged.
CHANGE_BASES = {
    "grew": QColor("#c0392b"),
    "shrank": QColor("#2166ac"),
    "new": QColor("#e67e22"),
}
UNCHANGED = QColor("#ececef")
UNCHANGED_EDGE = QColor("#b9b9be")
NOT_COMPARABLE = QColor("#cfcfd4")


def change_strength(change: int) -> float:
    """Return 0 to 1 for how big a change is: 0 at 1 MB or less, 1 at 10 GB or more."""
    if change == 0:
        return 0.0
    return min(1.0, max(0.0, (math.log10(abs(change)) - 6) / 4))


@cache
def change_fill(how: str, steps: int) -> QColor:
    """Return the fill for a change of kind ``how`` at strength ``steps`` (0 to 10)."""
    return _towards_white(CHANGE_BASES[how], 0.75 - 0.6 * steps / 10)


@cache
def change_edge(how: str) -> QColor:
    """Return the outline for blocks that changed in way ``how``."""
    return CHANGE_BASES[how].darker(140)
