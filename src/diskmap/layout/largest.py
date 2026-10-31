"""The largest files in a folder, for the list beside the map.

With a minimum size, most folders are passed over whole: if a folder's largest file is below it,
none of its files can pass. (The smallest file already in a full list can't be used the same way,
since the counts cover every file that passes, listed or not.)

A whole disk takes about 0.1 s with a 100 MB minimum, and 0.4 s with none.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from itertools import count

from ..scan.tree import Dir
from .ignore import NOTHING, Ignore

#: Files listed at most, largest first. The counts cover every file that passes the filters.
LIMIT = 500


@dataclass(frozen=True, slots=True)
class FileRef:
    """One file: its folder and its index in the folder's arrays."""

    size: int
    dir: Dir
    index: int

    def name(self) -> str:
        """Return the file's name."""
        return self.dir.file_names()[self.index]

    @property
    def mtime(self) -> int:
        """Return when the file was last modified, as a Unix time."""
        return self.dir.mtimes[self.index]


@dataclass
class Largest:
    """The largest files in a folder that pass the filters."""

    #: Largest first, at most :data:`LIMIT`.
    files: list[FileRef] = field(default_factory=list)
    #: Every file that passed the filters, and their total size.
    count: int = 0
    size: int = 0


def largest_files(
    top: Dir,
    *,
    min_size: int = 0,
    modified_before: float | None = None,
    logical: bool = False,
    ignore: Ignore = NOTHING,
    limit: int = LIMIT,
) -> Largest:
    """Return the largest files in ``top`` and everything below it.

    Args:
        min_size: leave out files smaller than this.
        modified_before: leave out files modified at or after this Unix time.
        logical: measure files by length rather than by space used.
        ignore: leave out what the ignore list hides, as the map does.
    """
    found = Largest()
    heap: list[tuple[int, int, Dir, int]] = []
    order = count()
    stack = [top]
    while stack:
        d = stack.pop()
        stack.extend(c for c in d.dirs if not ignore.hides_dir(c))
        sizes = d.logical if logical else d.sizes
        if not sizes or max(sizes) < min_size:
            continue
        names = d.file_names() if ignore.names is not None else None
        mtimes = d.mtimes
        for i, s in enumerate(sizes):
            if s < min_size:
                continue
            if modified_before is not None and mtimes[i] >= modified_before:
                continue
            if names is not None and ignore.hides_name(names[i]):
                continue
            found.count += 1
            found.size += s
            item = (s, next(order), d, i)
            if len(heap) < limit:
                heapq.heappush(heap, item)
            elif s > heap[0][0]:
                heapq.heapreplace(heap, item)
    found.files = [FileRef(s, d, i) for s, _, d, i in sorted(heap, key=lambda t: (-t[0], t[1]))]
    return found
