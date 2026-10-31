"""The map's colours: one hue per top-level folder, shaded by depth."""

from __future__ import annotations

from functools import cache

from PySide6.QtGui import QColor

# Hues in degrees, handed out to top-level folders largest first: green, teal, blue, purple,
# violet, orange, then the in-betweens.
HUES = (122, 172, 208, 262, 292, 28, 48, 340, 150, 190, 232, 4)

#: Space the volume has free.
FREE = QColor("#141414")
#: Space the scan couldn't see.
UNSEEN = QColor("#9a9a9a")
#: The sealed macOS system volume.
SYSTEM = QColor("#4f5763")
#: Items on the ignore list.
IGNORED = QColor("#d4d4d4")
IGNORED_HATCH = QColor("#a8a8a8")
LIGHT_TEXT = QColor("#f2f2f7")
TEXT = QColor("#1c1c1e")
MUTED_TEXT = QColor("#48484a")


def _hue(group: int) -> float | None:
    return HUES[group % len(HUES)] / 360 if group >= 0 else None


@cache
def folder_fill(group: int, depth: int) -> QColor:
    """Return a folder's colour. Alternate levels are slightly lighter, to tell them apart."""
    h = _hue(group)
    light = 0.60 if depth % 2 else 0.54
    if h is None:
        return QColor.fromHslF(0, 0, light + 0.12)
    return QColor.fromHslF(h, 0.52, light)


@cache
def folder_edge(group: int) -> QColor:
    """Return the outline colour for a folder."""
    h = _hue(group)
    return QColor.fromHslF(0, 0, 0.38) if h is None else QColor.fromHslF(h, 0.45, 0.32)


@cache
def file_fill(group: int) -> QColor:
    """Return the colour of a file tile: a pale tint of its folder's hue."""
    h = _hue(group)
    return QColor.fromHslF(0, 0, 0.95) if h is None else QColor.fromHslF(h, 0.40, 0.94)


@cache
def file_shade(group: int) -> QColor:
    """Return the darker tint at the bottom of a file tile's gradient."""
    h = _hue(group)
    return QColor.fromHslF(0, 0, 0.86) if h is None else QColor.fromHslF(h, 0.30, 0.85)


@cache
def file_edge(group: int) -> QColor:
    """Return the outline colour for a file tile."""
    h = _hue(group)
    return QColor.fromHslF(0, 0, 0.55) if h is None else QColor.fromHslF(h, 0.35, 0.50)
