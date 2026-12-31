"""Squarified treemap layout, with a title strip across the top of every folder.

The squarified algorithm (Bruls, Huizing and van Wijk, 2000) fills a rectangle row by row,
largest items first, and starts a new row whenever adding an item would make the row's blocks
less square. Squarish blocks are easier to compare, point at and label than long slivers.

Two rules keep the number of blocks bounded however many files a folder holds:
- **Detail limit:** a folder smaller than :attr:`Style.min_side` in either direction isn't
  divided any further. It's drawn as one block.
- **Small items:** items that would come out smaller than ``min_side`` squared are merged into one
  "small items" block at the end of their folder.

Items on the ignore list are merged into one "ignored" block in their folder, so the folder's
total still matches the disk. The top block can also hold extra blocks that aren't folders or
files, such as the volume's free space.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from ..scan.tree import Dir
from .ignore import NOTHING, Ignore

FOLDER = 0
FILE = 1
SMALL = 2
#: Items on the ignore list, merged. ``index`` is how many.
IGNORED = 3
#: Extra blocks beside a whole volume's contents.
FREE = 4
UNSEEN = 5
SYSTEM = 6
#: Another volume sharing the scanned one's space, such as Preboot or Recovery.
VOLUME = 7
#: The VM volume, which holds swap files.
SWAP = 8
EXTRAS = (FREE, UNSEEN, SYSTEM, VOLUME, SWAP)


@dataclass(frozen=True)
class Extra:
    """A block for space that isn't a scanned folder or file, such as free space."""

    kind: int
    name: str
    size: int


@dataclass(frozen=True)
class Style:
    """Measurements, in the same units as the rectangle being filled (pixels)."""

    #: Height of a folder's title strip.
    header: float = 15.0
    #: Gap between a folder's edge and its contents.
    pad: float = 2.0
    #: Blocks narrower or shorter than this aren't divided further.
    min_side: float = 4.0


@dataclass(slots=True, eq=False)
class Box:
    """One block of the map."""

    x: float
    y: float
    w: float
    h: float
    kind: int
    #: 0 for the folder the map is showing, 1 for its contents, and so on.
    depth: int
    #: Bytes this block stands for.
    size: int
    #: FOLDER: the folder itself. FILE and SMALL: the folder the items are in.
    dir: Dir
    #: FILE: the file's name. FOLDER: the folder's name. SMALL: empty.
    name: str = ""
    #: FILE: index into the folder's file arrays. SMALL: how many items were merged.
    index: int = -1
    #: Color group: which top-level folder this block is inside, or -1.
    group: int = -1
    #: FOLDER: whether there was room for the title strip.
    titled: bool = False
    children: list[Box] = field(default_factory=list)

    def contains(self, px: float, py: float) -> bool:
        """Return True if the point is inside this block."""
        return self.x <= px < self.x + self.w and self.y <= py < self.y + self.h

    def walk(self) -> Iterator[Box]:
        """Yield this block and every block inside it, outer blocks first."""
        stack = [self]
        while stack:
            b = stack.pop()
            yield b
            stack.extend(reversed(b.children))


def worst_ratio(total: float, largest: float, smallest: float, side: float) -> float:
    """Return the worst aspect ratio in a row of areas laid along ``side``."""
    s2 = side * side
    t2 = total * total
    return max(largest * s2 / t2, t2 / (s2 * smallest))


def squarify(
    areas: list[float], x: float, y: float, w: float, h: float
) -> list[tuple[float, float, float, float]]:
    """Return one ``(x, y, w, h)`` per area, filling the rectangle.

    Args:
        areas: largest first, all positive, adding up to ``w * h``.
    """
    rects: list[tuple[float, float, float, float]] = []
    i, n = 0, len(areas)
    while i < n:
        side = min(w, h)
        if side <= 0:
            rects.extend((x, y, 0.0, 0.0) for _ in range(n - i))
            break
        start = i
        total = largest = smallest = areas[i]
        ratio = worst_ratio(total, largest, smallest, side)
        i += 1
        while i < n:
            a = areas[i]
            r = worst_ratio(total + a, largest, a, side)
            if r > ratio:
                break
            total, smallest, ratio = total + a, a, r
            i += 1
        if i == n:
            # The last row takes whatever space is left, so rounding never leaves a gap.
            total = w * h
        if w >= h:
            # A column down the left edge.
            col = total / h if h else 0.0
            yy = y
            for a in areas[start:i]:
                rh = a / col if col else 0.0
                rects.append((x, yy, col, rh))
                yy += rh
            x, w = x + col, w - col
        else:
            # A row along the top edge.
            row = total / w if w else 0.0
            xx = x
            for a in areas[start:i]:
                rw = a / row if row else 0.0
                rects.append((xx, y, rw, row))
                xx += rw
            y, h = y + row, h - row
    return rects


class _Layout:
    def __init__(
        self,
        style: Style,
        logical: bool,
        groups: Mapping[Dir, int],
        ignore: Ignore,
        extras: Sequence[Extra],
        small_only: int = 0,
    ) -> None:
        self.style = style
        self.logical = logical
        self.groups = groups
        self.ignore = ignore
        self.extras = extras
        self.small_only = small_only

    def size(self, d: Dir) -> int:
        return d.logical_size if self.logical else d.size

    def fill(self, box: Box) -> None:
        """Lay out the contents of folder ``box``, recursively."""
        st = self.style
        if box.w < 2 * st.pad + st.min_side or box.h < st.header + st.pad + st.min_side:
            return
        box.titled = True
        cx, cy = box.x + st.pad, box.y + st.header
        cw, ch = box.w - 2 * st.pad, box.h - st.header - st.pad
        d = box.dir
        sizes = d.logical if self.logical else d.sizes
        ignore = self.ignore
        items: list[tuple[int, int, object]] = []
        ignored_size = ignored_count = 0
        for c in d.dirs:
            if ignore and ignore.hides_dir(c):
                ignored_size += self.size(c)
                ignored_count += 1
            else:
                items.append((self.size(c), FOLDER, c))
        names = d.file_names() if d.names else []
        if ignore.names is not None:
            for i, (name, s) in enumerate(zip(names, sizes, strict=True)):
                if ignore.hides_name(name):
                    ignored_size += s
                    ignored_count += 1
                else:
                    items.append((s, FILE, i))
        elif d.names:
            items += [(s, FILE, i) for i, s in enumerate(sizes)]
        if ignored_count:
            items.append((ignored_size, IGNORED, ignored_count))
        if box.depth == 0:
            items += [(e.size, e.kind, e) for e in self.extras]
        items = [it for it in items if it[0] > 0]
        if not items:
            return
        items.sort(key=lambda it: it[0], reverse=True)
        if box.depth == 0 and self.small_only:
            # Only the items merged into the folder's block of small items, given room of their own.
            items = items[-self.small_only :]
        total = sum(it[0] for it in items)
        scale = cw * ch / total
        min_area = st.min_side * st.min_side
        keep = len(items)
        for k, it in enumerate(items):
            if it[0] * scale < min_area:
                keep = k
                break
        small_size = sum(it[0] for it in items[keep:])
        small_count = len(items) - keep
        items = items[:keep]
        areas = [it[0] * scale for it in items]
        if small_count:
            areas.append(small_size * scale)
        depth = box.depth + 1
        rects = squarify(areas, cx, cy, cw, ch)
        for (rx, ry, rw, rh), it in zip(rects, items, strict=False):
            size, kind, ref = it
            if kind == FOLDER:
                assert isinstance(ref, Dir)
                child = Box(rx, ry, rw, rh, FOLDER, depth, size, ref, ref.shown_name)
                child.group = self.groups.get(ref, box.group)
                box.children.append(child)
                self.fill(child)
            elif kind == FILE:
                assert isinstance(ref, int)
                box.children.append(
                    Box(rx, ry, rw, rh, FILE, depth, size, d, names[ref], ref, box.group)
                )
            elif kind == IGNORED:
                assert isinstance(ref, int)
                box.children.append(
                    Box(rx, ry, rw, rh, IGNORED, depth, size, d, "", ref, box.group)
                )
            else:
                assert isinstance(ref, Extra)
                box.children.append(Box(rx, ry, rw, rh, kind, depth, size, d, ref.name))
        if small_count:
            rx, ry, rw, rh = rects[-1]
            box.children.append(
                Box(rx, ry, rw, rh, SMALL, depth, small_size, d, "", small_count, box.group)
            )


def top_level_groups(root: Dir, logical: bool = False) -> dict[Dir, int]:
    """Number the root's folders by size, largest first, to pick their colors.

    Every block inside a top-level folder takes that folder's color, and keeps it when the map
    zooms in.
    """
    ranked = sorted(root.dirs, key=lambda c: c.logical_size if logical else c.size, reverse=True)
    return {d: i for i, d in enumerate(ranked)}


def group_of(d: Dir, groups: Mapping[Dir, int]) -> int:
    """Return the color group of folder ``d``: that of its top-level ancestor, or -1."""
    node: Dir | None = d
    while node is not None:
        if node in groups:
            return groups[node]
        node = node.parent
    return -1


def layout(
    top: Dir,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    style: Style | None = None,
    logical: bool = False,
    groups: Mapping[Dir, int] | None = None,
    ignore: Ignore = NOTHING,
    extras: Sequence[Extra] = (),
    small_only: int = 0,
) -> Box:
    """Lay out folder ``top`` and everything in it inside the given rectangle.

    Args:
        groups: color groups from :func:`top_level_groups` of the whole tree's root.
        ignore: items to merge into an "ignored" block in each folder.
        extras: blocks laid out beside ``top``'s contents, such as free space. The top block's
            size includes them.
        small_only: lay out only ``top``'s smallest items, this many: the ones merged into its
            block of small items at an earlier size, so they get room of their own. The top
            block's size is then theirs.
    """
    groups = groups if groups is not None else top_level_groups(top.root(), logical)
    lay = _Layout(style or Style(), logical, groups, ignore, extras, small_only)
    size = lay.size(top) + sum(e.size for e in extras if e.size > 0)
    box = Box(x, y, w, h, FOLDER, 0, size, top, top.shown_name, group=group_of(top, groups))
    lay.fill(box)
    if small_only:
        box.size = sum(c.size for c in box.children)
    return box


def hit(box: Box, px: float, py: float) -> list[Box]:
    """Return the blocks under a point, outermost first. Empty if the point is outside ``box``."""
    if not box.contains(px, py):
        return []
    found = [box]
    while True:
        inner = next((c for c in found[-1].children if c.contains(px, py)), None)
        if inner is None:
            return found
        found.append(inner)


def count(box: Box) -> int:
    """Return how many blocks there are, including ``box``."""
    return sum(1 for _ in box.walk())


def aspect(box: Box) -> float:
    """Return how far from square a block is: 1 for a square, larger for longer blocks."""
    if box.w <= 0 or box.h <= 0:
        return math.inf
    return max(box.w / box.h, box.h / box.w)
