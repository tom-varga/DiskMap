"""What changed between an earlier scan of a folder and the one shown now.

Folders and files are matched by name, folder by folder, through the whole tree: about 0.9 s for
a whole disk. (Skipping folders whose size, count and modified time hadn't changed missed files
moved from one subfolder to another, since neither changes the folder holding both.)

What's kept:
- each compared folder's size in the earlier scan, for its change
- files whose size changed by at least :data:`FILE_MIN`, or new ones that big; smaller changes
  are only added up per folder, in :attr:`Comparison.small`
- folders that are new, and folders unreadable in either scan, which can't be compared and don't
  count in the change of the folders they're in: a scan as administrator reads more
- the largest changes, including what's gone, for the Changes list

:class:`Comparison` does the work a slice at a time, like the other long jobs on the GUI thread.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from itertools import count

from ..scan.tree import Dir, Tree, join

#: Files that changed by less than this are only counted in their folder's change.
FILE_MIN = 1_000_000
#: Changes kept for the list, largest first.
MAX_ENTRIES = 2000

NEW, REMOVED, GREW, SHRANK = "new", "removed", "grew", "shrank"


@dataclass(frozen=True)
class Entry:
    """One change for the Changes list: a file or folder that's new, gone, bigger or smaller."""

    #: The path shown, as it is now (or was, if it's gone).
    path: str
    how: str
    now: int
    then: int
    is_folder: bool
    #: Where it is now: the file's or folder's own folder, or for something gone, the nearest
    #: folder still there.
    dir: Dir
    #: A file's index in ``dir``; -1 for a folder (whose ``dir`` is itself) or something gone.
    index: int = -1

    @property
    def change(self) -> int:
        """Return the change in bytes: positive if it grew."""
        return self.now - self.then


@dataclass
class Comparison:
    """What changed between ``then`` (an earlier scan) and ``now``, a slice at a time."""

    now: Tree
    then: Tree
    logical: bool = False
    #: Earlier sizes of the folders in both scans, counting what can't be compared as unchanged.
    then_size: dict[Dir, int] = field(default_factory=dict)
    #: Folders that are new, with everything in them.
    new_dirs: set[Dir] = field(default_factory=set)
    #: Folders unreadable in either scan, which can't be compared.
    not_comparable: set[Dir] = field(default_factory=set)
    #: Files with a change of at least FILE_MIN: their earlier size, or -1 if they're new.
    file_then: dict[tuple[Dir, int], int] = field(default_factory=dict)
    #: Each folder's net change in its own files that changed by less than FILE_MIN.
    small: dict[Dir, int] = field(default_factory=dict)
    #: The largest changes, largest first, once done.
    entries: list[Entry] = field(default_factory=list)
    done: bool = False

    def __post_init__(self) -> None:
        self._stack: list[tuple[Dir, Dir]] = [(self.now.root, self.then.root)]
        self._heap: list[tuple[int, int, Entry]] = []
        self._order = count()

    # Working it out

    def step(self, folders: int = 2000) -> bool:
        """Compare up to ``folders`` more folders; return True once everything is compared."""
        for _ in range(folders):
            if not self._stack:
                self._finish()
                return True
            self._compare(*self._stack.pop())
        if not self._stack:
            self._finish()
        return self.done

    def run(self) -> Comparison:
        """Finish comparing and return this comparison."""
        while not self.step(1 << 30):
            pass
        return self

    def _size(self, d: Dir) -> int:
        return d.logical_size if self.logical else d.size

    def _compare(self, now: Dir, then: Dir) -> None:
        if now.error or then.error:
            self.not_comparable.add(now)
            unknown = self._size(now) - self._size(then)
            parent = now.parent
            while parent is not None:
                self.then_size[parent] += unknown
                parent = parent.parent
            return
        self.then_size[now] = self._size(then)
        # Files, by name.
        sizes = now.logical if self.logical else now.sizes
        then_sizes = then.logical if self.logical else then.sizes
        earlier = dict(zip(then.file_names(), then_sizes, strict=True))
        small = 0
        for i, (name, size) in enumerate(zip(now.file_names(), sizes, strict=True)):
            old = earlier.pop(name, None)
            if old is None:
                if size >= FILE_MIN:
                    self.file_then[(now, i)] = -1
                    self._add(Entry(join(now.path(), [name]), NEW, size, 0, False, now, i))
                else:
                    small += size
            elif abs(size - old) >= FILE_MIN:
                self.file_then[(now, i)] = old
                how = GREW if size > old else SHRANK
                self._add(Entry(join(now.path(), [name]), how, size, old, False, now, i))
            else:
                small += size - old
        for name, old in earlier.items():  # gone since
            if old >= FILE_MIN:
                self._add(Entry(join(now.path(), [name]), REMOVED, 0, old, False, now))
            else:
                small -= old
        if small:
            self.small[now] = small
        # Folders, by name.
        before = {c.name: c for c in then.dirs}
        for c in now.dirs:
            old_dir = before.pop(c.name, None)
            if old_dir is None:
                self.new_dirs.add(c)
                self._add(Entry(c.path(), NEW, self._size(c), 0, True, c))
            else:
                self._stack.append((c, old_dir))
        for name, old_dir in before.items():
            path = join(now.path(), [name])
            self._add(Entry(path, REMOVED, 0, self._size(old_dir), True, now))

    def _add(self, entry: Entry) -> None:
        item = (abs(entry.change), next(self._order), entry)
        if len(self._heap) < MAX_ENTRIES:
            heapq.heappush(self._heap, item)
        elif item[0] > self._heap[0][0]:
            heapq.heapreplace(self._heap, item)

    def _finish(self) -> None:
        if not self.done:
            self.entries = [e for _, _, e in sorted(self._heap, key=lambda t: (-t[0], t[1]))]
            self.done = True

    # Asking about it

    def _inside(self, d: Dir, folders: set[Dir]) -> bool:
        node: Dir | None = d
        while node is not None:
            if node in folders:
                return True
            node = node.parent
        return False

    def folder_status(self, d: Dir) -> tuple[str, int] | None:
        """Return how folder ``d`` changed: (how, bytes), or None if it can't be compared.

        ``how`` is NEW, GREW or SHRANK, or "" for unchanged; bytes is the change (its whole size
        for a new folder).
        """
        if d in self.then_size:
            change = self._size(d) - self.then_size[d]
            return ("" if change == 0 else GREW if change > 0 else SHRANK), change
        if self._inside(d, self.new_dirs):
            return NEW, self._size(d)
        return None  # unreadable in one of the scans, or inside such a folder

    def file_status(self, d: Dir, index: int) -> tuple[str, int] | None:
        """Return how file ``index`` of ``d`` changed, as for :meth:`folder_status`.

        Files that changed by less than FILE_MIN count as unchanged here.
        """
        then = self.file_then.get((d, index))
        if then is not None:
            size = (d.logical if self.logical else d.sizes)[index]
            if then < 0:
                return NEW, size
            return (GREW if size > then else SHRANK), size - then
        if self._inside(d, self.new_dirs):
            return NEW, (d.logical if self.logical else d.sizes)[index]
        folder = self.folder_status(d)
        return None if folder is None else ("", 0)

    def change_in(self, d: Dir) -> int | None:
        """Return how much folder ``d`` grew (negative if it shrank), or None if not comparable."""
        status = self.folder_status(d)
        return None if status is None else status[1]
