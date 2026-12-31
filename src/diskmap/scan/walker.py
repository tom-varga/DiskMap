"""Scan a folder tree with a pool of threads.

Each thread takes a folder from a shared queue, reads it in one go (see :mod:`.bulk`), records its
files and queues its subfolders. Reading releases the GIL, so threads overlap their system calls;
8 threads measured fastest on an M4 Pro.
"""

from __future__ import annotations

import errno
import os
import threading
import time
from dataclasses import dataclass
from types import ModuleType
from typing import Any

from . import bulk, fallback, online
from .listing import Listing
from .tree import Dir, Tree, join

DEFAULT_THREADS = 8

# Errors that mean a file system doesn't support getattrlistbulk, rather than that a folder is
# unreadable.
_UNSUPPORTED = {errno.EINVAL, errno.ENOTSUP, errno.ENOTTY}

# Special folders at the top of / that lead back into / itself, so a scan would never end.
# Scans of / normally read the Data volume instead (see volumes.scan_target), which has none.
_LOOPS_AT_ROOT = {".nofollow", ".resolve", ".vol"}


@dataclass
class Progress:
    """A snapshot of a running scan."""

    files: int
    dirs: int
    bytes: int
    current: str


class _Stats:
    __slots__ = ("bytes", "clones", "current", "dirs", "files")

    def __init__(self) -> None:
        self.files = self.dirs = self.bytes = 0
        self.current = ""
        #: ``(folder, index, clone id, allocated size)`` for files that share blocks.
        self.clones: list[tuple[Dir, int, int, int]] = []


class Scanner:
    """Scans one folder tree. Create one per scan.

    Args:
        path: the folder to read.
        display_root: the path to show for it, if not ``path`` itself (see :class:`Tree`).
        threads: how many folders to read at once.
        reader: :mod:`.bulk` or :mod:`.fallback`; by default bulk, falling back automatically on
            volumes that don't support it.
    """

    def __init__(
        self,
        path: str,
        *,
        display_root: str | None = None,
        threads: int = DEFAULT_THREADS,
        reader: ModuleType | None = None,
    ) -> None:
        self.path = os.path.abspath(path)
        self.display_root = display_root or self.path
        self.threads = max(1, threads)
        self.reader = reader or (bulk if bulk.AVAILABLE else fallback)
        self._cancel = threading.Event()
        self._stats: list[_Stats] = []

    def cancel(self) -> None:
        """Stop the scan. Folders already queued are left empty."""
        self._cancel.set()

    def progress(self) -> Progress:
        """Return the totals so far. Safe to call from another thread while the scan runs."""
        stats = list(self._stats)
        current = next((s.current for s in stats if s.current), "")
        return Progress(
            files=sum(s.files for s in stats),
            dirs=sum(s.dirs for s in stats),
            bytes=sum(s.bytes for s in stats),
            current=current,
        )

    def run(self) -> Tree:
        """Scan and return the tree, with totals worked out.

        Nothing that's only in iCloud is downloaded: such a folder is left empty, with
        :data:`.online.ONLINE_ONLY` as its error.

        Raises:
            OSError: if the top folder itself can't be read.
        """
        with online.no_downloads():
            return self._run()

    def _run(self) -> Tree:
        started = time.time()
        t0 = time.perf_counter()
        st = os.stat(self.path)
        dev = st.st_dev
        root = Dir(self.display_root, mtime=int(st.st_mtime))
        tree = Tree(root=root, real_root=self.path, scanned_at=started)

        # Read the top folder here, so an unreadable root raises and an unsupported volume
        # switches readers before any threads start.
        reader = self.reader
        try:
            listing = reader.list_dir(self.path, reader.new_buffer(), dev)
        except OSError as e:
            if e.errno == online.ONLINE_ONLY:
                raise OSError(e.errno, "It's only in iCloud. Download it first", self.path) from e
            if reader is not bulk or e.errno not in _UNSUPPORTED:
                raise
            reader = fallback
            listing = reader.list_dir(self.path, None, dev)

        queue: list[tuple[Dir, str]] = []
        cv = threading.Condition()
        busy = [0]
        seen_links: set[int] = set()
        links_lock = threading.Lock()
        totals = {"dupes": 0, "errors": 0}
        mounts: list[str] = []

        def record(d: Dir, real: str, listing: Listing, stats: _Stats) -> list[tuple[Dir, str]]:
            if listing.names:
                d.names = "\0".join(listing.names)
                d.sizes, d.logical, d.mtimes = listing.sizes, listing.logical, listing.mtimes
            if listing.online:
                d.online = frozenset(listing.online)
            linked: set[int] = set()
            if listing.links:
                dupes = 0
                with links_lock:
                    for i, fileid in listing.links:
                        if fileid in seen_links:
                            d.sizes[i] = d.logical[i] = 0
                            linked.add(i)
                            dupes += 1
                        else:
                            seen_links.add(fileid)
                totals["dupes"] += dupes
            for i, clone_id in listing.clones:
                if i not in linked:  # an extra hard link is already counted as nothing
                    stats.clones.append((d, i, clone_id, d.sizes[i]))
            if listing.errors:
                totals["errors"] += listing.errors
            if listing.mounts:
                mounts.extend(join(d.path(), [m]) for m in listing.mounts)
            stats.files += len(listing.names)
            stats.dirs += 1
            stats.bytes += sum(d.sizes)
            subs = []
            for name, mtime in listing.dirs:
                child = Dir(name, d, mtime)
                d.dirs.append(child)
                subs.append((child, real + "/" + name if real != "/" else "/" + name))
            return subs

        def worker(stats: _Stats) -> None:
            online.turn_off_downloads()  # it's set for each thread by itself
            buf = reader.new_buffer()
            while True:
                with cv:
                    while not queue and busy[0]:
                        cv.wait()
                    if not queue:
                        return
                    d, real = queue.pop()
                    busy[0] += 1
                subs: list[tuple[Dir, str]] = []
                if not self._cancel.is_set():
                    stats.current = real
                    try:
                        subs = record(d, real, reader.list_dir(real, buf, dev), stats)
                    except OSError as e:
                        d.error = e.errno or -1
                with cv:
                    queue.extend(subs)
                    busy[0] -= 1
                    cv.notify_all()

        first = _Stats()
        self._stats.append(first)
        if self.path == "/":
            listing.dirs = [(n, m) for n, m in listing.dirs if n not in _LOOPS_AT_ROOT]
        queue.extend(record(root, self.path, listing, first))
        workers = []
        for _ in range(self.threads):
            stats = _Stats()
            self._stats.append(stats)
            workers.append(threading.Thread(target=worker, args=(stats,), daemon=True))
        for t in workers:
            t.start()
        for t in workers:
            t.join()

        for stats in self._stats:
            for d, i, clone_id, alloc in stats.clones:
                tree.clones.add(d, i, clone_id, alloc)
        tree.clones.rebalance(tree.clones.groups, propagate=False)
        tree.add_totals()
        tree.mounts = sorted(mounts)
        tree.hardlink_dupes = totals["dupes"]
        tree.entry_errors = totals["errors"]
        tree.cancelled = self._cancel.is_set()
        tree.elapsed = time.perf_counter() - t0
        return tree


def scan(path: str, **kwargs: Any) -> Tree:
    """Scan ``path`` and return the tree. Keyword arguments go to :class:`Scanner`."""
    return Scanner(path, **kwargs).run()


def rescan(tree: Tree, d: Dir, threads: int = DEFAULT_THREADS) -> Dir:
    """Scan folder ``d`` of ``tree`` again and put the result in its place.

    Hard links shared with files outside ``d`` may be counted twice until the next full scan.
    """
    fresh = Scanner(tree.real_path(d), display_root=d.path(), threads=threads).run()
    tree.replace(d, fresh.root, fresh.clones)
    tree.mounts = sorted({m for m in tree.mounts if not m.startswith(d.path())} | set(fresh.mounts))
    return fresh.root
