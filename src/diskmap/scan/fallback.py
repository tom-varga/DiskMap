"""Read a folder with ``os.scandir`` and ``lstat``, for volumes without bulk attributes.

Slower than :mod:`.bulk` but works on any file system. Produces the same :class:`Listing`.
"""

from __future__ import annotations

import os
from typing import Any

from .listing import Listing
from .online import DATALESS


def new_buffer() -> None:
    """Return nothing: this reader needs no buffer. Matches :func:`.bulk.new_buffer`."""
    return None


def list_dir(path: str, buf: Any = None, dev: int = 0) -> Listing:
    """Read every entry of the folder at ``path``.

    Args:
        buf: unused; accepted so both readers share one signature.
        dev: the scanned volume's device number. A subfolder on another device is a mount point.

    Raises:
        OSError: if the folder can't be opened or read.
    """
    out = Listing()
    with os.scandir(path) as it:
        for entry in it:
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                out.errors += 1
                continue
            if entry.is_dir(follow_symlinks=False):
                if dev and st.st_dev != dev:
                    out.mounts.append(entry.name)
                else:
                    out.dirs.append((entry.name, int(st.st_mtime)))
                continue
            if st.st_nlink > 1:
                out.links.append((len(out.names), st.st_ino))
            if getattr(st, "st_flags", 0) & DATALESS:
                out.online.append(entry.name)
            out.names.append(entry.name)
            out.sizes.append(st.st_blocks * 512)
            out.logical.append(st.st_size)
            out.mtimes.append(int(st.st_mtime))
    return out
