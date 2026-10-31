"""The scanned tree: one object per folder, with each folder's files in compact arrays."""

from __future__ import annotations

from array import array
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import NamedTuple

# Shared by every folder that has no files, which saves three arrays per folder. Never mutated:
# a folder with files always gets arrays of its own.
_EMPTY: array[int] = array("q")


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
        "logical",
        "logical_size",
        "mtime",
        "mtimes",
        "name",
        "names",
        "parent",
        "size",
        "sizes",
    )

    def __init__(self, name: str, parent: Dir | None = None, mtime: int = 0) -> None:
        self.name = name
        self.parent = parent
        self.mtime = mtime
        self.dirs: list[Dir] = []
        #: The folder's file names joined with NUL, which no file name can contain.
        self.names = ""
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

    def remove_file(self, d: Dir, index: int) -> None:
        """Drop file ``index`` of folder ``d`` (after it was moved to the Trash), updating parents."""
        names = d.file_names()
        size, logical = d.sizes[index], d.logical[index]
        del names[index]
        d.names = "\0".join(names)
        # Copies, so a folder never shares arrays it changes (see _EMPTY).
        d.sizes, d.logical, d.mtimes = (_without(a, index) for a in (d.sizes, d.logical, d.mtimes))
        _shrink(d, size, logical, 1)

    def remove_dir(self, d: Dir) -> None:
        """Drop folder ``d`` and everything in it (after it was moved to the Trash).

        Raises:
            ValueError: for the root, which can't be removed.
        """
        parent = d.parent
        if parent is None:
            raise ValueError("the root can't be removed")
        parent.dirs.remove(d)
        _shrink(parent, d.size, d.logical_size, d.count)

    def replace(self, old: Dir, new: Dir) -> None:
        """Put ``new`` (a fresh scan of the same folder) in place of ``old``, updating parents."""
        new.name, new.parent = old.name, old.parent
        parent = old.parent
        if parent is None:
            self.root = new
            return
        parent.dirs[parent.dirs.index(old)] = new
        size, logical, count = new.size - old.size, new.logical_size - old.logical_size, new.count - old.count  # fmt: skip
        p: Dir | None = parent
        while p is not None:
            p.size += size
            p.logical_size += logical
            p.count += count
            p = p.parent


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
