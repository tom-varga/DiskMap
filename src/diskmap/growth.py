"""How much a disk or folder grew or shrank since an earlier scan, for the home page.

Reading two scans of a whole disk takes seconds, so :func:`work_out` runs in a process of its own
(the ``growth-worker`` command) and leaves the answer in a small file beside the saved scan. The
home page reads that with :func:`load`, which ignores an answer that no longer fits the scan.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .layout.kinds import package_of
from .scan import cloud, store
from .scan.tree import Dir, Tree

#: The earlier scan compared with is at least this old, if there is one: about a day.
LONG_ENOUGH = 20 * 3600
#: "Mostly in" a folder means at least this share of the whole change.
MOSTLY = 0.6
#: Changes below this, or below 1% of a small folder, count as about the same.
NOTICEABLE = 100_000_000


@dataclass(frozen=True)
class Growth:
    """What changed since an earlier scan, in one line."""

    real_root: str
    display_root: str
    #: The scan it's about, by its time and size.
    scanned_at: float
    size: int
    #: The earlier scan.
    then_path: str
    then_at: float
    #: The change in bytes: positive if it grew.
    change: int
    #: The folder most of the change is in: its path as shown and its name, or "" if none.
    where: str
    where_name: str

    @property
    def is_noticeable(self) -> bool:
        """Return False if it's about the same as before."""
        return abs(self.change) >= min(NOTICEABLE, self.size // 100) and self.change != 0


def _file_for(real_root: str) -> Path:
    return store.path_for(real_root).with_suffix(".growth.json")


def earlier_scan(saved: store.Saved) -> store.Saved | None:
    """Return the scan to compare ``saved`` with: the last one from at least a day before.

    If they're all more recent, the oldest of them.
    """
    earlier = [s for s in store.list_history(saved.real_root) if s.scanned_at < saved.scanned_at]
    long_ago = [s for s in earlier if saved.scanned_at - s.scanned_at >= LONG_ENOUGH]
    return long_ago[0] if long_ago else earlier[-1] if earlier else None


def load(saved: store.Saved) -> Growth | None:
    """Return what was worked out for ``saved``, or None if nothing was, or it's out of date."""
    try:
        g = Growth(**json.loads(_file_for(saved.real_root).read_text()))
        current = (g.real_root, g.scanned_at, g.size) == (
            saved.real_root,
            saved.scanned_at,
            saved.size,
        )
        return g if current and Path(g.then_path).exists() else None
    except (OSError, ValueError, TypeError):
        return None


def remove(real_root: str) -> None:
    """Forget what was worked out for ``real_root``."""
    _file_for(real_root).unlink(missing_ok=True)


def work_out(real_root: str) -> Growth | None:
    """Compare the saved scan of ``real_root`` with an earlier one, and save the answer.

    Returns:
        None if there's no earlier scan.

    Raises:
        OSError, ValueError: if a scan can't be read.
    """
    path = store.path_for(real_root)
    saved = store.read_header(path)
    earlier = earlier_scan(saved)
    if earlier is None:
        return None
    now = store.load(path)
    cloud.add_labels(now)
    change, where = compare(now, store.load(earlier.path), cloud.is_cloud(real_root))
    g = Growth(
        real_root,
        saved.display_root,
        now.scanned_at,
        now.root.size,
        str(earlier.path),
        earlier.scanned_at,
        change,
        where.path() if where is not None else "",
        where.shown_name if where is not None else "",
    )
    out = _file_for(real_root)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_text(json.dumps(asdict(g)))
    tmp.replace(out)
    return g


def compare(now: Tree, then: Tree, logical: bool = False) -> tuple[int, Dir | None]:
    """Return the change in bytes since ``then``, and the folder most of it is in, if one is.

    Folders unreadable in either scan are left out: one read for the first time didn't grow.
    """

    def size(d: Dir) -> int:
        return d.logical_size if logical else d.size

    changes: dict[Dir, int] = {}
    stack = [(now.root, then.root)]
    while stack:
        a, b = stack.pop()
        changes[a] = changes.get(a, 0) + size(a) - size(b)
        if a.error or b.error:
            unknown = size(a) - size(b)
            d: Dir | None = a
            while d is not None:
                changes[d] -= unknown
                d = d.parent
            continue
        before = {c.name: c for c in b.dirs}
        for c in a.dirs:
            old = before.get(c.name)
            if old is not None:
                stack.append((c, old))
    total = changes[now.root]
    sign = 1 if total > 0 else -1
    top = now.root
    while total and top.dirs:
        # A folder that's new counts whole.
        best = max(top.dirs, key=lambda c: sign * changes.get(c, size(c)))
        if sign * changes.get(best, size(best)) < MOSTLY * abs(total):
            break
        top = best
        if top not in changes or package_of(top) is not None:
            break  # new, or an app or library: what's inside says little
    return total, top if top is not now.root else None
