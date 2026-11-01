"""Finding files and folders by name, and which blocks of the map hold them.

A query matches part of a name, ignoring case (``invoice``), or the whole name when it has
wildcards (``*.dmg``, ``IMG_????.jpg``). A folder whose name matches counts as one match, and
everything inside it counts as matching too.

Each folder's file names are kept joined with NUL (see :class:`~diskmap.scan.tree.Dir`), so one
regular expression per folder finds its matches without splitting the names. A whole disk takes
about 0.4 s; :class:`Search` does it a slice at a time, so the GUI can stay responsive.
"""

from __future__ import annotations

import heapq
import re
from dataclasses import dataclass, field
from itertools import count
from typing import Protocol

from ..scan.tree import Dir, Tree
from . import treemap as tm


class Highlight(Protocol):
    """Something the map can light up, dimming the rest: a search's matches, or a kind of file."""

    #: Whether lit blocks get an outline as well.
    outlined: bool

    def holds(self, d: Dir) -> bool:
        """Return True if folder ``d`` holds something lit."""
        ...

    def lit(self, box: tm.Box, siblings: list[tm.Box]) -> bool:
        """Return True if block ``box`` stands for something lit, and nothing else."""
        ...


#: Matches kept for going from one to the next, largest first. The counts cover every match.
MAX_HITS = 10_000


def _body(query: str) -> str:
    """Return a regular expression for one whole name matching ``query``."""
    if any(c in query for c in "*?"):
        return "".join(
            "[^\0]*" if c == "*" else "[^\0]" if c == "?" else re.escape(c) for c in query
        )
    return f"[^\0]*{re.escape(query)}[^\0]*"


@dataclass(frozen=True, order=True)
class Hit:
    """One match: a file, or a folder whose name matched (``index`` -1)."""

    size: int
    order: int  # breaks ties between equal sizes, so hits never compare folders
    dir: Dir = field(compare=False)
    index: int = field(compare=False, default=-1)

    @property
    def is_folder(self) -> bool:
        """Return True for a folder whose name matched."""
        return self.index < 0

    @property
    def folder(self) -> Dir:
        """Return the folder the match is shown in: a file's own folder, or a folder's parent."""
        return (self.dir.parent or self.dir) if self.is_folder else self.dir

    def name(self) -> str:
        """Return the matching name."""
        return self.dir.name if self.is_folder else self.dir.file_names()[self.index]


@dataclass
class Matches:
    """What a search found."""

    outlined: bool = field(default=True, init=False)

    query: str
    #: Matching files, by folder: their indexes into the folder's file arrays.
    files: dict[Dir, set[int]] = field(default_factory=dict)
    #: Folders whose own name matched.
    dirs: set[Dir] = field(default_factory=set)
    #: Every folder that is a match or holds one.
    holding: set[Dir] = field(default_factory=set)
    count: int = 0
    size: int = 0
    #: The largest :data:`MAX_HITS` matches, largest first, once the search is done.
    hits: list[Hit] = field(default_factory=list)

    @property
    def folders(self) -> int:
        """Return how many folders the matches are in."""
        return len(set(self.files) | {d.parent for d in self.dirs if d.parent})

    def holds(self, d: Dir) -> bool:
        """Return True if folder ``d`` is a match or holds one."""
        return d in self.holding

    def inside_match(self, d: Dir) -> bool:
        """Return True if ``d`` is a matching folder or inside one."""
        node: Dir | None = d
        while node is not None:
            if node in self.dirs:
                return True
            node = node.parent
        return False

    def lit(self, box: tm.Box, siblings: list[tm.Box]) -> bool:
        """Return True if block ``box`` stands for a match, or for something inside one.

        Args:
            siblings: the other blocks in the same folder, to tell which items a block of small
                items stands for.
        """
        d = box.dir
        if box.kind == tm.FILE:
            return box.index in self.files.get(d, ()) or self.inside_match(d)
        if box.kind == tm.FOLDER:
            # Too small to show its contents: lit if any match is in there.
            return self.inside_match(d) or (not box.children and d in self.holding)
        if box.kind == tm.SMALL:
            if self.inside_match(d):
                return True
            shown_files = {b.index for b in siblings if b.kind == tm.FILE}
            shown_dirs = {b.dir for b in siblings if b.kind == tm.FOLDER}
            if self.files.get(d, set()) - shown_files:
                return True
            return any(c in self.holding and c not in shown_dirs for c in d.dirs)
        return False


class Search:
    """A search of a tree, done a slice at a time with :meth:`step`."""

    def __init__(
        self,
        tree: Tree,
        query: str,
        logical: bool = False,
        top: Dir | None = None,
        inside: bool = True,
    ) -> None:
        """Get ready to search ``tree`` for ``query``.

        Args:
            top: search only this folder (default: the whole tree).
            inside: also search inside ``top``'s folders. Without it, only the files and folders
                directly in ``top`` are looked at.
        """
        top = top or tree.root
        self._inside = inside
        self.matches = Matches(query)
        self._logical = logical
        body = _body(query)
        # A whole name, between NULs or at either end of the joined names.
        self._in_names = re.compile(f"(?:(?<=\0)|^){body}(?=\0|$)", re.IGNORECASE)
        self._name = re.compile(body, re.IGNORECASE)
        self._stack = list(top.dirs)
        self._heap: list[Hit] = []
        self._order = count()
        self.done = False
        self._check_files(top)

    def step(self, folders: int = 5000) -> bool:
        """Search up to ``folders`` more folders; return True once the search is finished."""
        stack = self._stack
        for _ in range(folders):
            if not stack:
                self._finish()
                return True
            d = stack.pop()
            if self._name.fullmatch(d.name):
                self._add(d, -1, d.logical_size if self._logical else d.size)
                continue  # everything inside matches too, and counts with the folder
            if self._inside:
                self._check_files(d)
                stack.extend(d.dirs)
        if not stack:
            self._finish()
        return self.done

    def run(self) -> Matches:
        """Finish the search and return what it found."""
        while not self.step(1 << 30):
            pass
        return self.matches

    def _check_files(self, d: Dir) -> None:
        names = d.names
        if not names or not self._in_names.search(names):
            return
        sizes = d.logical if self._logical else d.sizes
        index = pos = 0
        for m in self._in_names.finditer(names):
            index += names.count("\0", pos, m.start())
            pos = m.start()
            self._add(d, index, sizes[index])

    def _add(self, d: Dir, index: int, size: int) -> None:
        m = self.matches
        if index < 0:
            m.dirs.add(d)
        else:
            m.files.setdefault(d, set()).add(index)
        m.count += 1
        m.size += size
        node: Dir | None = d
        while node is not None and node not in m.holding:
            m.holding.add(node)
            node = node.parent
        hit = Hit(size, next(self._order), d, index)
        if len(self._heap) < MAX_HITS:
            heapq.heappush(self._heap, hit)
        elif hit.size > self._heap[0].size:
            heapq.heapreplace(self._heap, hit)

    def _finish(self) -> None:
        if not self.done:
            self.matches.hits = sorted(self._heap, key=lambda h: (-h.size, h.order))
            self.done = True
