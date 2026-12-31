"""The scanned tree: one object per folder, with each folder's files in compact arrays."""

from __future__ import annotations

from array import array
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import NamedTuple

# Shared by every folder that has no files, which saves three arrays per folder. Never mutated:
# a folder with files always gets arrays of its own.
_EMPTY: array[int] = array("q")
_NONE: frozenset[str] = frozenset()


class File(NamedTuple):
    """One file, as handed out by :meth:`Dir.files`."""

    name: str
    size: int
    logical: int
    mtime: int


class Dir:
    """One folder.

    ``size``, ``logical_size`` and ``count`` cover everything below the folder. They are filled in
    by :meth:`Tree.add_totals` after a scan.
    """

    __slots__ = (
        "count",
        "dirs",
        "error",
        "label",
        "logical",
        "logical_size",
        "mtime",
        "mtimes",
        "name",
        "names",
        "online",
        "parent",
        "size",
        "sizes",
    )

    def __init__(self, name: str, parent: Dir | None = None, mtime: int = 0) -> None:
        self.name = name
        #: What to call it instead of its name on the disk, or "". Not saved with the scan.
        self.label = ""
        self.parent = parent
        self.mtime = mtime
        self.dirs: list[Dir] = []
        #: The folder's file names joined with NUL, which no file name can contain.
        self.names = ""
        #: Names of the files whose contents are only online, so they use no space here.
        self.online = _NONE
        self.sizes = _EMPTY
        self.logical = _EMPTY
        self.mtimes = _EMPTY
        #: Allocated bytes, logical bytes and files, including everything below.
        self.size = 0
        self.logical_size = 0
        self.count = 0
        #: The errno from reading this folder, or 0 if it was read.
        self.error = 0

    def __repr__(self) -> str:
        return f"<Dir {self.path()!r} {self.size:,} bytes>"

    @property
    def shown_name(self) -> str:
        """Return the folder's label if it has one, otherwise its name."""
        return self.label or self.name

    def file_names(self) -> list[str]:
        """Return the names of the files directly in this folder."""
        return self.names.split("\0") if self.names else []

    def files(self) -> Iterator[File]:
        """Yield the files directly in this folder."""
        yield from map(File, self.file_names(), self.sizes, self.logical, self.mtimes)

    def parts(self) -> list[str]:
        """Return the names from just below the root down to this folder."""
        parts = []
        d: Dir | None = self
        while d is not None and d.parent is not None:
            parts.append(d.name)
            d = d.parent
        parts.reverse()
        return parts

    def root(self) -> Dir:
        """Return the top of the tree this folder belongs to."""
        d = self
        while d.parent is not None:
            d = d.parent
        return d

    def path(self) -> str:
        """Return the path shown for this folder, starting from the root's name."""
        return join(self.root().name, self.parts())


def join(base: str, parts: list[str]) -> str:
    """Join ``parts`` below ``base`` without doubling the slash after ``/``."""
    if not parts:
        return base
    return base.rstrip("/") + "/" + "/".join(parts)


class Clone:
    """One copy in a group of APFS clones: files that share the same blocks on disk."""

    __slots__ = ("alloc", "clone_id", "dir", "index")

    def __init__(self, d: Dir, index: int, clone_id: int, alloc: int) -> None:
        self.dir = d
        self.index = index
        self.clone_id = clone_id
        #: The copy's own allocated size, which every copy in the group shares.
        self.alloc = alloc


class Clones:
    """Groups of APFS clones, so each group's shared space is counted once.

    The copy whose path sorts first (the group's owner) keeps its size; the other copies show 0
    bytes. Moving a copy to the Trash frees nothing while another copy is left, so when the owner
    goes, the next copy takes over its size (see :meth:`rebalance`).

    A copy changed after cloning gets a clone id of its own, so it counts in full even though most
    of its blocks may still be shared: totals can run a little high, never low.
    """

    def __init__(self) -> None:
        self.groups: dict[int, list[Clone]] = {}
        self._by_dir: dict[int, list[Clone]] = {}

    def __len__(self) -> int:
        return sum(len(g) for g in self.groups.values())

    def add(self, d: Dir, index: int, clone_id: int, alloc: int) -> None:
        """Record file ``index`` of ``d`` as a copy in clone group ``clone_id``."""
        c = Clone(d, index, clone_id, alloc)
        self.groups.setdefault(clone_id, []).append(c)
        self._by_dir.setdefault(id(d), []).append(c)

    def find(self, d: Dir, index: int) -> tuple[Clone, list[Clone]] | None:
        """Return file ``index`` of ``d`` and its group, if it's a clone."""
        for c in self._by_dir.get(id(d), ()):
            if c.index == index:
                return c, self.groups[c.clone_id]
        return None

    def rebalance(self, clone_ids: Iterable[int], propagate: bool = True) -> None:
        """Give each group's size to its owner and 0 to the other copies.

        Args:
            propagate: also update every parent folder's totals by the change. Leave off while a
                scan is being built, before :meth:`Tree.add_totals`.
        """
        paths: dict[int, tuple[str, list[str]]] = {}

        def key(c: Clone) -> tuple[str, str]:
            known = paths.get(id(c.dir))
            if known is None:
                known = paths[id(c.dir)] = (c.dir.path(), c.dir.file_names())
            return known[0], known[1][c.index]

        for cid in set(clone_ids):
            group = self.groups.get(cid)
            if not group:
                self.groups.pop(cid, None)
                continue
            group.sort(key=key)
            for k, c in enumerate(group):
                want = c.alloc if k == 0 else 0
                delta = want - c.dir.sizes[c.index]
                if delta:
                    c.dir.sizes[c.index] = want
                    if propagate:
                        _shrink(c.dir, -delta, 0, 0)

    def drop_file(self, d: Dir, index: int) -> int | None:
        """Forget file ``index`` of ``d`` (about to be removed); return its group, if any.

        Copies after it in the same folder move down one place, as the folder's arrays will.
        """
        found = None
        for c in self._by_dir.get(id(d), ()):
            if c.index == index:
                found = c
            elif c.index > index:
                c.index -= 1
        if found is None:
            return None
        self._by_dir[id(d)].remove(found)
        self.groups[found.clone_id].remove(found)
        return found.clone_id

    def drop_dirs(self, dir_ids: set[int]) -> set[int]:
        """Forget every copy in the given folders (by ``id()``); return the groups affected."""
        affected = set()
        for did in dir_ids & self._by_dir.keys():
            for c in self._by_dir.pop(did):
                self.groups[c.clone_id].remove(c)
                affected.add(c.clone_id)
        return affected

    def absorb(self, other: Clones) -> set[int]:
        """Take over every copy recorded in ``other``; return the groups affected."""
        for group in other.groups.values():
            for c in group:
                self.add(c.dir, c.index, c.clone_id, c.alloc)
        return set(other.groups)

    def counted_once(self) -> tuple[int, int]:
        """Return how many copies show 0 bytes, and the bytes not counted twice because of it."""
        copies = shared = 0
        for group in self.groups.values():
            for c in group[1:]:
                copies += 1
                shared += c.alloc
        return copies, shared


@dataclass
class Tree:
    """A scan's result.

    The root folder's name is the path shown to the user. That differs from ``real_root`` when
    scanning Macintosh HD: the scan reads ``/System/Volumes/Data`` but shows ``/``.
    """

    root: Dir
    #: The folder that was actually read.
    real_root: str
    #: When the scan started, as a Unix time.
    scanned_at: float
    #: How long it took, in seconds.
    elapsed: float = 0.0
    #: Paths (as shown) where another volume is mounted, which the scan didn't enter.
    mounts: list[str] = field(default_factory=list)
    #: Extra hard links to files already counted, given size 0.
    hardlink_dupes: int = 0
    #: Entries inside readable folders that still couldn't be read.
    entry_errors: int = 0
    #: True if the scan was cancelled before it finished.
    cancelled: bool = False
    #: Files sharing blocks with APFS clones (empty if the reader couldn't tell).
    clones: Clones = field(default_factory=Clones)

    def dirs(self, top: Dir | None = None) -> Iterator[Dir]:
        """Yield ``top`` (default: the root) and every folder below it, parents first."""
        stack = [top or self.root]
        while stack:
            d = stack.pop()
            yield d
            stack.extend(reversed(d.dirs))

    def denied(self) -> list[Dir]:
        """Return the folders that couldn't be read."""
        return [d for d in self.dirs() if d.error]

    @property
    def folder_count(self) -> int:
        """Return how many folders the tree holds, including the root."""
        return sum(1 for _ in self.dirs())

    def real_path(self, d: Dir) -> str:
        """Return the path to use when opening ``d`` (or a file in it) on disk."""
        return join(self.real_root, d.parts())

    def find(self, path: str) -> Dir | None:
        """Return the folder at ``path`` (as shown), or None if the tree has no such folder."""
        base = self.root.name.rstrip("/") + "/"
        if path == self.root.name or path + "/" == base:
            return self.root
        if not path.startswith(base):
            return None
        d = self.root
        for name in path[len(base) :].strip("/").split("/"):
            child = next((c for c in d.dirs if c.name == name), None)
            if child is None:
                return None
            d = child
        return d

    def add_totals(self, top: Dir | None = None) -> None:
        """Work out sizes and counts for ``top`` (default: the root) and every folder below it."""
        for d in reversed(list(self.dirs(top))):
            d.size = sum(d.sizes) + sum(c.size for c in d.dirs)
            d.logical_size = sum(d.logical) + sum(c.logical_size for c in d.dirs)
            d.count = len(d.sizes) + sum(c.count for c in d.dirs)

    def frees(self, dirs: Iterable[Dir], files: Iterable[tuple[Dir, int]] = ()) -> int:
        """Return how much space is freed if ``dirs`` and ``files`` go, none inside another.

        That's less than their size if files in them are clones of files that stay: a group of
        clones is counted once, at its first copy, but the space is in use until the last one goes.
        """
        dirs, files = list(dirs), list(files)
        inside = {id(d) for top in dirs for d in self.dirs(top)}
        single = {(id(d), i) for d, i in files}

        def goes(c: Clone) -> bool:
            return id(c.dir) in inside or (id(c.dir), c.index) in single

        kept = 0
        for group in self.clones.groups.values():
            counted = sum(c.dir.sizes[c.index] for c in group if goes(c))
            if counted and not all(goes(c) for c in group):
                kept += counted
        return sum(d.size for d in dirs) + sum(d.sizes[i] for d, i in files) - kept

    def remove_file(self, d: Dir, index: int) -> None:
        """Drop file ``index`` of folder ``d`` (after it was moved to the Trash), updating parents."""
        clone_id = self.clones.drop_file(d, index)
        names = d.file_names()
        size, logical = d.sizes[index], d.logical[index]
        del names[index]
        d.names = "\0".join(names)
        # Copies, so a folder never shares arrays it changes (see _EMPTY).
        d.sizes, d.logical, d.mtimes = (_without(a, index) for a in (d.sizes, d.logical, d.mtimes))
        _shrink(d, size, logical, 1)
        if clone_id is not None:
            # If it was the copy carrying the group's size, another copy takes it over.
            self.clones.rebalance([clone_id])

    def remove_dir(self, d: Dir) -> None:
        """Drop folder ``d`` and everything in it (after it was moved to the Trash).

        Raises:
            ValueError: for the root, which can't be removed.
        """
        parent = d.parent
        if parent is None:
            raise ValueError("the root can't be removed")
        affected = self.clones.drop_dirs({id(x) for x in self.dirs(d)})
        parent.dirs.remove(d)
        _shrink(parent, d.size, d.logical_size, d.count)
        self.clones.rebalance(affected)

    def replace(self, old: Dir, new: Dir, clones: Clones | None = None) -> None:
        """Put ``new`` (a fresh scan of the same folder) in place of ``old``, updating parents.

        Args:
            clones: the fresh scan's clones, merged with the rest of the tree's.
        """
        affected = self.clones.drop_dirs({id(x) for x in self.dirs(old)})
        new.name, new.parent = old.name, old.parent
        parent = old.parent
        if parent is None:
            self.root = new
            if clones is not None:
                self.clones = clones
            return
        parent.dirs[parent.dirs.index(old)] = new
        size, logical, count = new.size - old.size, new.logical_size - old.logical_size, new.count - old.count  # fmt: skip
        p: Dir | None = parent
        while p is not None:
            p.size += size
            p.logical_size += logical
            p.count += count
            p = p.parent
        if clones is not None:
            affected |= self.clones.absorb(clones)
        self.clones.rebalance(affected)

    def fill_in(self, scans: Iterable[tuple[Dir, Tree]]) -> None:
        """Put fresh scans of some of this tree's folders in their places, as :meth:`replace` does.

        Used for the folders a first scan couldn't read. Clones are merged once all the folders are
        in place, so a group spread over several of them still gets one owner.
        """
        affected: set[int] = set()
        mounts = set(self.mounts)
        for old, fresh in scans:
            self.replace(old, fresh.root)
            affected |= self.clones.absorb(fresh.clones)
            mounts |= set(fresh.mounts)
            self.hardlink_dupes += fresh.hardlink_dupes
            self.entry_errors += fresh.entry_errors
        self.mounts = sorted(mounts)
        self.clones.rebalance(affected)


def _without(a: array[int], index: int) -> array[int]:
    out = array("q", a)
    del out[index]
    return out


def _shrink(d: Dir | None, size: int, logical: int, count: int) -> None:
    while d is not None:
        d.size -= size
        d.logical_size -= logical
        d.count -= count
        d = d.parent
