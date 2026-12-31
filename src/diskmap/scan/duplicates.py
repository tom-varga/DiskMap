"""Finding files with exactly the same contents, cheapest checks first.

1. **Same length:** only files of at least :data:`MIN_SIZE` that share their exact length with
   another can be copies. Files already sharing their space don't count, since removing one frees
   nothing: hard links (counted as 0 bytes after the first) and APFS clones of each other (one
   copy per clone group is kept).
2. **Same start and end:** the first and last :data:`EDGE` bytes of each, hashed. Most files of
   the same length differ there.
3. **Same contents:** a full SHA-256, read :data:`CHUNK` at a time, only for files still alike.

Full hashes are remembered in ``hashes.sqlite3`` in DiskMap's folder, by path, length and modified
time, so checking again only reads files that changed. Files are read with :data:`THREADS` threads.
This module only reads files; it never changes them, or downloads any that are only in iCloud.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from .online import turn_off_downloads
from .store import support_dir
from .tree import Dir, Tree, join

MIN_SIZE = 1_000_000
EDGE = 64 * 1024
CHUNK = 4 << 20
THREADS = 4

K = TypeVar("K")  # what reading a file gives: a key for grouping


@dataclass(frozen=True)
class Copy:
    """One of a group of identical files."""

    #: The path shown, and the one to read.
    path: str
    real_path: str
    #: Its length, the space it takes, and when it was last modified.
    size: int
    alloc: int
    mtime: int

    @property
    def folder(self) -> str:
        """Return the path shown of the folder it's in."""
        return self.path.rsplit("/", 1)[0] or "/"

    @property
    def name(self) -> str:
        """Return the file's name."""
        return self.path.rsplit("/", 1)[-1]


@dataclass
class Group:
    """Files with the same contents."""

    size: int
    digest: str
    copies: list[Copy]

    @property
    def extra(self) -> int:
        """Return the space all but one copy take: what removing the others would free."""
        return sum(c.alloc for c in self.copies) - max(c.alloc for c in self.copies)


@dataclass
class Duplicates:
    """What a search for duplicates found in one folder."""

    scope: str
    #: Largest extra space first.
    groups: list[Group] = field(default_factory=list)
    #: Files looked at (big enough and sharing a length with another), and read in full.
    candidates: int = 0
    hashed: int = 0
    #: Files that couldn't be read.
    unreadable: int = 0
    cancelled: bool = False

    @property
    def extra(self) -> int:
        """Return the space the extra copies take, in every group."""
        return sum(g.extra for g in self.groups)


@dataclass(frozen=True)
class FindProgress:
    """How far a search has got."""

    stage: str
    done: int
    total: int
    current: str
    #: Whether done and total are bytes (reading in full) rather than files.
    by_bytes: bool = False


class Cancelled(Exception):
    """The search was stopped."""


class DuplicateFinder:
    """Finds duplicates under one folder of a tree. Runs on a worker thread; see :meth:`run`."""

    def __init__(
        self,
        tree: Tree,
        top: Dir,
        min_size: int = MIN_SIZE,
        cache: Path | None = None,
        threads: int = THREADS,
    ) -> None:
        self.tree = tree
        self.top = top
        self.min_size = min_size
        self.cache = cache or support_dir() / "hashes.sqlite3"
        self.threads = threads
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._progress = FindProgress("Looking for files of the same length…", 0, 0, "")

    def progress(self) -> FindProgress:
        """Return how far the search has got (safe from any thread)."""
        with self._lock:
            return self._progress

    def cancel(self) -> None:
        """Ask the search to stop."""
        self._stop.set()

    def _report(
        self, stage: str, done: int, total: int, current: str = "", by_bytes: bool = False
    ) -> None:
        with self._lock:
            self._progress = FindProgress(stage, done, total, current, by_bytes)

    def _check(self) -> None:
        if self._stop.is_set():
            raise Cancelled

    # The search

    def run(self) -> Duplicates:
        """Search, and return what was found (``cancelled`` set if it was stopped)."""
        found = Duplicates(self.top.path())
        try:
            by_length = self._same_length()
            found.candidates = sum(len(c) for c in by_length)
            alike = self._same_edges(by_length, found)
            found.groups = self._same_contents(alike, found)
        except Cancelled:
            found.cancelled = True
        found.groups.sort(key=lambda g: (-g.extra, g.copies[0].path))
        return found

    def _same_length(self) -> list[list[Copy]]:
        """Return the files that share their exact length with another, by length."""
        tree = self.tree
        by_length: dict[int, list[Copy]] = defaultdict(list)
        seen_clones: set[int] = set()
        for d in tree.dirs(self.top):
            if not d.names or max(d.logical, default=0) < self.min_size:
                continue
            names = d.file_names()
            for i, size in enumerate(d.logical):
                if size < self.min_size:
                    continue
                found = tree.clones.find(d, i)
                if found is not None:
                    clone = found[0]
                    if clone.clone_id in seen_clones:
                        continue  # shares its space with a copy already counted
                    seen_clones.add(clone.clone_id)
                    alloc = clone.alloc
                elif d.sizes[i] == 0:
                    continue  # a hard link to a file already counted
                else:
                    alloc = d.sizes[i]
                by_length[size].append(
                    Copy(
                        join(d.path(), [names[i]]),
                        join(tree.real_path(d), [names[i]]),
                        size,
                        alloc,
                        d.mtimes[i],
                    )
                )
            self._check()
        return [copies for copies in by_length.values() if len(copies) > 1]

    def _same_edges(self, groups: list[list[Copy]], found: Duplicates) -> list[list[Copy]]:
        """Split each group by a hash of the files' first and last EDGE bytes."""
        files = [c for g in groups for c in g]
        stage = f"Comparing the starts and ends of {len(files):,} files…"
        keys = self._map(_edges, files, stage, found)
        alike: list[list[Copy]] = []
        for g in groups:
            by_key: dict[bytes, list[Copy]] = defaultdict(list)
            for c in g:
                key = keys.get(c.real_path)
                if key is not None:
                    by_key[key].append(c)
            alike += [same for same in by_key.values() if len(same) > 1]
        return alike

    def _same_contents(self, groups: list[list[Copy]], found: Duplicates) -> list[Group]:
        """Split each group by the files' full SHA-256, read or remembered."""
        files = [c for g in groups for c in g]
        known = self._remembered(files)
        to_read = [c for c in files if c.real_path not in known]
        found.hashed = len(to_read)
        stage = f"Reading {len(to_read):,} files in full…"
        digests = {**known, **self._map(_digest, to_read, stage, found, by_bytes=True)}
        self._remember(
            {c.real_path: digests[c.real_path] for c in to_read if c.real_path in digests}, to_read
        )
        result: list[Group] = []
        for g in groups:
            by_digest: dict[str, list[Copy]] = defaultdict(list)
            for c in g:
                digest = digests.get(c.real_path)
                if digest is not None:
                    by_digest[digest].append(c)
            result += [
                Group(same[0].size, digest, sorted(same, key=lambda c: c.path))
                for digest, same in by_digest.items()
                if len(same) > 1
            ]
        return result

    def _map(
        self,
        read: Callable[[Copy, threading.Event], K],
        files: list[Copy],
        stage: str,
        found: Duplicates,
        by_bytes: bool = False,
    ) -> dict[str, K]:
        """Run ``read`` on every file with THREADS threads; return the results by real path."""
        total = sum(c.size for c in files) if by_bytes else len(files)
        done = 0
        results: dict[str, K] = {}
        self._report(stage, 0, total, by_bytes=by_bytes)
        with ThreadPoolExecutor(self.threads, initializer=turn_off_downloads) as pool:
            futures = {pool.submit(read, c, self._stop): c for c in files}
            for future, c in futures.items():
                try:
                    results[c.real_path] = future.result()
                except Cancelled:
                    pool.shutdown(cancel_futures=True)
                    raise
                except OSError:
                    found.unreadable += 1
                done += c.size if by_bytes else 1
                self._report(stage, done, total, c.path, by_bytes)
                self._check()
        return results

    # Remembered hashes

    def _connect(self) -> sqlite3.Connection:
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.cache)
        db.execute(
            "CREATE TABLE IF NOT EXISTS hashes "
            "(path TEXT PRIMARY KEY, size INTEGER, mtime INTEGER, sha256 TEXT)"
        )
        return db

    def _remembered(self, files: Iterable[Copy]) -> dict[str, str]:
        known = {}
        with self._connect() as db:
            for c in files:
                row = db.execute(
                    "SELECT sha256 FROM hashes WHERE path = ? AND size = ? AND mtime = ?",
                    (c.real_path, c.size, c.mtime),
                ).fetchone()
                if row is not None:
                    known[c.real_path] = row[0]
        return known

    def _remember(self, digests: dict[str, str], files: list[Copy]) -> None:
        by_path = {c.real_path: c for c in files}
        with self._connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO hashes VALUES (?, ?, ?, ?)",
                [(p, by_path[p].size, by_path[p].mtime, d) for p, d in digests.items()],
            )


def _edges(c: Copy, stop: threading.Event) -> bytes:
    """Hash a file's first and last EDGE bytes (the whole file, if it's shorter than both)."""
    if stop.is_set():
        raise Cancelled
    h = hashlib.blake2b(digest_size=16)
    with open(c.real_path, "rb") as f:
        h.update(f.read(EDGE))
        if c.size > 2 * EDGE:
            f.seek(-EDGE, os.SEEK_END)
        h.update(f.read(EDGE))
    return h.digest()


def _digest(c: Copy, stop: threading.Event) -> str:
    """Hash a whole file with SHA-256, CHUNK bytes at a time."""
    h = hashlib.sha256()
    with open(c.real_path, "rb") as f:
        while chunk := f.read(CHUNK):
            if stop.is_set():
                raise Cancelled
            h.update(chunk)
    return h.hexdigest()
