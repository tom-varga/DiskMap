"""The cleanup basket: files and folders collected from one scan, to move to the Trash together.

Being in the basket changes nothing on the disk. A scan can be days old, so before anything is
moved each item is checked on the disk again: a file must still be the one that was scanned, and a
folder must still be a folder. Moving goes through :func:`diskmap.finder.trash`, one of the three
changes DiskMap may make (see CLAUDE.md), and only after the user confirms it.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from . import finder
from .cleanup import Outcome
from .scan import cloud
from .scan.tree import Dir, Tree, join


@dataclass(frozen=True)
class Held:
    """An item in the basket, found in the tree as it is now."""

    #: Its path as shown.
    path: str
    name: str
    #: The folder itself, or the folder a file is in.
    dir: Dir
    #: A file's index in ``dir``; -1 for a folder.
    index: int

    @property
    def is_folder(self) -> bool:
        """Return True for a folder."""
        return self.index < 0

    def size(self, logical: bool = False) -> int:
        """Return the space it uses, or its length if ``logical``."""
        if self.is_folder:
            return self.dir.logical_size if logical else self.dir.size
        return (self.dir.logical if logical else self.dir.sizes)[self.index]

    @property
    def mtime(self) -> int:
        """Return when it was last modified, as a Unix time."""
        return self.dir.mtime if self.is_folder else self.dir.mtimes[self.index]

    def real_path(self, tree: Tree) -> str:
        """Return the path to use on the disk."""
        folder = tree.real_path(self.dir)
        return folder if self.is_folder else join(folder, [self.name])


def _inside(path: str, folder: str) -> bool:
    return path.startswith(folder.rstrip("/") + "/")


class Basket:
    """The paths collected (as shown), none of them inside another."""

    def __init__(self) -> None:
        self._items: dict[str, bool] = {}  # path: whether it's a folder, in the order added

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, path: str) -> bool:
        return path in self._items

    def holder(self, path: str) -> str | None:
        """Return the folder in the basket that ``path`` is inside, if any."""
        return next((p for p, folder in self._items.items() if folder and _inside(path, p)), None)

    def add(self, path: str, is_folder: bool) -> bool:
        """Add ``path``; return False if it's in already, by itself or in a folder.

        Adding a folder takes out what was collected from inside it, which goes with it anyway.
        """
        if path in self or self.holder(path) is not None:
            return False
        if is_folder:
            self._items = {p: f for p, f in self._items.items() if not _inside(p, path)}
        self._items[path] = is_folder
        return True

    def take_out(self, path: str) -> None:
        """Take ``path`` out. Nothing on the disk changes."""
        self._items.pop(path, None)

    def clear(self) -> None:
        """Take everything out. Nothing on the disk changes."""
        self._items.clear()

    def held(self, tree: Tree) -> list[Held]:
        """Return the items as they are in ``tree``, dropping those no longer in it."""
        found = []
        for path, is_folder in list(self._items.items()):
            item = _find(tree, path, is_folder)
            if item is None:
                del self._items[path]
            else:
                found.append(item)
        return found


def _find(tree: Tree, path: str, is_folder: bool) -> Held | None:
    parent, _, name = path.rpartition("/")
    d = tree.find(path if is_folder else parent or "/")
    if d is None or (is_folder and d.parent is None):
        return None
    if is_folder:
        return Held(path, name, d, -1)
    names = d.file_names()
    return Held(path, name, d, names.index(name)) if name in names else None


def why_not(tree: Tree, item: Held) -> str | None:
    """Return why ``item`` can't be moved to the Trash, or None if it can."""
    try:
        st = os.lstat(item.real_path(tree))
    except FileNotFoundError:
        return "it's gone already"
    except OSError as e:
        return f"it can't be read ({e.strerror})"
    if item.is_folder:
        return None if stat.S_ISDIR(st.st_mode) else "it isn't a folder any more"
    if stat.S_ISDIR(st.st_mode):
        return "it's a folder now"
    length = item.size(logical=True)
    # A second name of a file already counted (a hard link) has a length of 0 in the scan.
    if item.mtime not in (int(st.st_mtime), st.st_mtime_ns // 10**9) or (
        length and length != st.st_size
    ):
        return "it has changed since the scan"
    return None


@dataclass(frozen=True)
class Plan:
    """What moving the basket would do: ask about this, then :func:`move` it."""

    ready: list[Held]
    #: What has to stay, as (path shown, why).
    left: list[tuple[str, str]]
    #: About how much space it frees, once the Trash is emptied.
    frees: int
    #: Whether anything in it is in iCloud Drive, and so goes from other devices too.
    in_cloud: bool


def plan(tree: Tree, items: Iterable[Held]) -> Plan:
    """Check each of ``items`` on the disk. Changes nothing."""
    ready, left = [], []
    for item in items:
        reason = why_not(tree, item)
        if reason is None:
            ready.append(item)
        else:
            left.append((item.path, reason))
    frees = tree.frees(
        [i.dir for i in ready if i.is_folder], [(i.dir, i.index) for i in ready if not i.is_folder]
    )
    return Plan(ready, left, frees, any(cloud.holds(i.real_path(tree)) for i in ready))


def move(
    tree: Tree, items: Iterable[Held], cancelled: Callable[[], bool] = lambda: False
) -> list[Outcome]:
    """Move ``items`` to the Trash, checking each again first. The tree isn't changed."""
    outcomes = []
    for item in items:
        if cancelled():
            break
        reason = why_not(tree, item)
        if reason is None:
            try:
                finder.trash(item.real_path(tree))
            except OSError as e:
                reason = str(e)
        outcomes.append(Outcome(item.path, item.size(), reason))
    return outcomes


def forget(tree: Tree, moved: Iterable[Held]) -> int:
    """Take what was ``moved`` out of ``tree``; return how much space it used there."""
    before = tree.root.size
    for item in moved:
        # Taking one file out moves the ones after it, so each is looked up again.
        now = _find(tree, item.path, item.is_folder)
        if now is None:
            continue
        if now.is_folder:
            tree.remove_dir(now.dir)
        else:
            tree.remove_file(now.dir, now.index)
    return before - tree.root.size
