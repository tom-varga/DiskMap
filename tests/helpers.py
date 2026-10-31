"""Building test trees, and a plain-lstat reference to compare scans with."""

from __future__ import annotations

import os
from pathlib import Path


def write(path: Path, size: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def oracle(top: str) -> tuple[int, int, int]:
    """(allocated bytes, logical bytes, files) under ``top`` by plain lstat, as du counts them."""
    alloc = logical = files = 0
    seen: set[int] = set()
    dev = os.lstat(top).st_dev
    stack = [top]
    while stack:
        d = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            st = e.stat(follow_symlinks=False)
            if e.is_dir(follow_symlinks=False):
                if st.st_dev == dev:
                    stack.append(e.path)
                continue
            files += 1
            if st.st_nlink > 1:
                if st.st_ino in seen:
                    continue
                seen.add(st.st_ino)
            alloc += st.st_blocks * 512
            logical += st.st_size
    return alloc, logical, files
