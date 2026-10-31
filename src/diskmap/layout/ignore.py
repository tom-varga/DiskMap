"""The ignore list: items left out of the map, and shown as one "Ignored" block instead.

An entry starting with ``/`` or ``~`` is a folder's path, as shown on the map. Anything else is a
name pattern with shell wildcards (``node_modules``, ``*.photoslibrary``), matched against the
names of folders and files anywhere in the scan.
"""

from __future__ import annotations

import fnmatch
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass

from ..scan.tree import Dir, Tree


@dataclass(frozen=True)
class Ignore:
    """What to leave out of one tree's map. Build one with :func:`build`."""

    #: Folders left out, by identity (``id()``), found from path entries.
    dirs: frozenset[int] = frozenset()
    #: Name patterns as one regular expression, or None.
    names: re.Pattern[str] | None = None

    def hides_dir(self, d: Dir) -> bool:
        """Return True if folder ``d`` is left out."""
        return id(d) in self.dirs or (
            self.names is not None and self.names.match(d.name) is not None
        )

    def hides_name(self, name: str) -> bool:
        """Return True if a file called ``name`` is left out."""
        return self.names is not None and self.names.match(name) is not None

    def __bool__(self) -> bool:
        return bool(self.dirs) or self.names is not None


NOTHING = Ignore()


def is_path(entry: str) -> bool:
    """Return True if ``entry`` names a folder's path rather than a name pattern."""
    return entry.startswith(("/", "~"))


def build(entries: Iterable[str], tree: Tree | None) -> Ignore:
    """Turn ignore-list entries into an :class:`Ignore` for ``tree``."""
    dirs = set()
    patterns = []
    for entry in (e.strip() for e in entries):
        if not entry:
            continue
        if is_path(entry):
            path = os.path.expanduser(entry).rstrip("/") or "/"
            d = tree.find(path) if tree is not None else None
            if d is not None and d.parent is not None:  # never the whole scan
                dirs.add(id(d))
        else:
            patterns.append(fnmatch.translate(entry))
    names = re.compile("|".join(patterns)) if patterns else None
    return Ignore(frozenset(dirs), names)
