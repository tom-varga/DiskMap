"""What a block of the map stands for, in words: for tooltips, the status bar and menus."""

from __future__ import annotations

import dataclasses
import time
from dataclasses import dataclass

from ..layout import treemap as tm
from ..scan.tree import Dir, Tree, join
from ..scan.unseen import Unseen
from ..units import fmt_count, fmt_size


@dataclass(frozen=True)
class Item:
    """A file, a folder, or a block of small items, in a tree."""

    kind: int
    #: FOLDER: the folder. FILE and SMALL: the folder they're in.
    dir: Dir
    #: FILE: index into ``dir``'s file arrays. SMALL and IGNORED: how many items. Otherwise -1.
    index: int
    name: str
    size: int
    #: Path as shown to the user.
    path: str
    #: Path to use on disk.
    real_path: str
    #: Modified time, or 0 for a block of small items.
    mtime: int
    #: FILE: how many other copies share its blocks (APFS clones), or 0.
    copies: int = 0
    #: FILE with copies: the space they share.
    shared: int = 0
    #: FILE with copies: the path of the copy the shared space is counted on, or "" if this one.
    counted_at: str = ""

    @property
    def is_folder(self) -> bool:
        """Return True for a folder."""
        return self.kind == tm.FOLDER

    @property
    def is_single(self) -> bool:
        """Return True for one real file or folder (not a merged or extra block)."""
        return self.kind in (tm.FOLDER, tm.FILE)

    @property
    def is_extra(self) -> bool:
        """Return True for free space, space not scanned, or the system volume."""
        return self.kind in tm.EXTRAS

    def key(self) -> tuple[int, int, int]:
        """Return something that identifies this item across relayouts."""
        return (self.kind, id(self.dir), self.index)


def folder_item(tree: Tree, d: Dir, logical: bool = False) -> Item:
    """Describe folder ``d`` of ``tree``, whether or not it has a block on the map."""
    size = d.logical_size if logical else d.size
    return Item(tm.FOLDER, d, -1, d.name, size, d.path(), tree.real_path(d), d.mtime)


def file_item(tree: Tree, d: Dir, index: int, logical: bool = False) -> Item:
    """Describe file ``index`` of folder ``d``, whether or not it has a block on the map."""
    name = d.file_names()[index]
    copies = shared = 0
    counted_at = ""
    found = tree.clones.find(d, index)
    if found is not None:
        clone, group = found
        copies, shared = len(group) - 1, clone.alloc
        owner = group[0]
        if owner is not clone:
            counted_at = join(owner.dir.path(), [owner.dir.file_names()[owner.index]])
    return Item(
        tm.FILE,
        d,
        index,
        name,
        (d.logical if logical else d.sizes)[index],
        join(d.path(), [name]),
        join(tree.real_path(d), [name]),
        d.mtimes[index],
        copies,
        shared,
        counted_at,
    )


def item_for(box: tm.Box, tree: Tree) -> Item:
    """Describe what ``box`` stands for."""
    d = box.dir
    if box.kind == tm.FOLDER:
        return Item(tm.FOLDER, d, -1, box.name, box.size, d.path(), tree.real_path(d), d.mtime)
    if box.kind == tm.FILE:
        return dataclasses.replace(file_item(tree, d, box.index), name=box.name, size=box.size)
    if box.kind in tm.EXTRAS:
        return Item(box.kind, d, -1, box.name, box.size, "", "", 0)
    return Item(box.kind, d, box.index, "", box.size, d.path(), tree.real_path(d), 0)


#: What the extra blocks are, for their tooltips.
EXPLAIN = {
    tm.FREE: "Space the volume has free for new files.",
    tm.UNSEEN: "Space the volume uses that this scan couldn't see. Double-click for why.",
    tm.SYSTEM: "The sealed, read-only macOS system volume. It's the same on every Mac.",
}


def title(item: Item) -> str:
    """Return a short name for ``item``."""
    if item.kind == tm.SMALL:
        return fmt_count(item.index, "small item")
    if item.kind == tm.IGNORED:
        return fmt_count(item.index, "ignored item")
    return item.name


def status_text(item: Item) -> str:
    """Return one line for the status bar."""
    if item.is_extra:
        return f"{item.name}  ·  {fmt_size(item.size)}  ·  {EXPLAIN[item.kind]}"
    if not item.is_single:
        return f"{title(item)} in {item.path}  ·  {fmt_size(item.size)}"
    if item.copies:
        where = "counted here" if not item.counted_at else "counted on another copy"
        return (
            f"{item.path}  ·  {fmt_size(item.shared)} shared with "
            f"{fmt_count(item.copies, 'other copy', 'other copies')}, {where}"
        )
    return f"{item.path}  ·  {fmt_size(item.size)}"


def _when(t: int) -> str:
    return time.strftime("%-d %b %Y %H:%M", time.localtime(t)) if t > 0 else "—"


@dataclass(frozen=True)
class Card:
    """What the hover card shows for an item."""

    title: str
    #: ``(label, value)`` lines, such as ``("Size", "4.5 GB")``.
    rows: list[tuple[str, str]]
    #: A sentence under the rows, for blocks that need explaining. Empty for most.
    note: str = ""

    def text(self) -> str:
        """Return everything on the card as plain text."""
        lines = [self.title, *(f"{k}: {v}" for k, v in self.rows)]
        return "\n".join([*lines, self.note] if self.note else lines)


def describe(item: Item) -> Card:
    """Return the hover card for ``item``: name, size, contents, modified date and full path."""
    if item.is_extra:
        return Card(item.name, [("Size", fmt_size(item.size))], EXPLAIN[item.kind])
    rows = [("Size", fmt_size(item.size))]
    if item.copies:
        others = fmt_count(item.copies, "other copy", "other copies")
        rows = [
            ("Size", fmt_size(item.shared)),
            ("Shared", f"with {others} (APFS clones), so it's counted once"),
            ("Counted", f"at {item.counted_at}" if item.counted_at else "here"),
        ]
    if item.kind == tm.FOLDER:
        rows.append(("Contains", fmt_count(item.dir.count, "file")))
    if item.is_single:
        rows.append(("Modified", _when(item.mtime)))
    rows.append(("Full Path" if item.is_single else "In", item.path))
    return Card(title(item), rows)


def describe_unseen(item: Item, u: Unseen, name: str) -> Card:
    """Return the hover card for the Not Scanned block of volume ``name``, explained by ``u``."""
    rows = [
        ("Size", fmt_size(item.size)),
        (
            "Volume",
            f"{name} uses {fmt_size(u.volume.used)}; the scan found {fmt_size(u.found)}",
        ),
    ]
    notes = []
    if u.denied:
        if not u.locked:
            how = "all blocked by macOS privacy protection"
        elif not u.blocked:
            how = "all readable only by an administrator"
        else:
            how = (
                f"{u.blocked:,} blocked by macOS privacy protection; "
                f"{u.locked:,} readable only by an administrator"
            )
        rows.append(("Unreadable", f"{fmt_count(len(u.denied), 'folder')}, {how}"))
        if u.locked:
            notes.append(
                "Scan Locked Folders as Administrator reads the ones an administrator can."
            )
    if u.snapshots:
        rows.append(("Snapshots", fmt_count(u.snapshots, "local Time Machine snapshot")))
        notes.append(
            "Snapshots keep earlier versions of changed and deleted files, usually for a day."
        )
    if u.purgeable:
        rows.append(("Purgeable", f"about {fmt_size(u.purgeable)}"))
        notes.append(
            "Purgeable space is what macOS frees on its own when space runs low. Some of it may be "
            "in folders the scan did see."
        )
    notes.append("The file system also uses some space for itself.")
    if u.denied and u.snapshots:
        notes.append("Double-click for the list of folders, or to free the snapshots' space.")
    elif u.snapshots:
        notes.append("Double-click to free the snapshots' space.")
    else:
        notes.append(
            "Double-click for the list of folders." if u.denied else "Double-click for more."
        )
    return Card(item.name, rows, "\n".join(notes))
