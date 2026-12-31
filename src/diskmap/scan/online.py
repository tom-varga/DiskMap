"""Leave what's only in iCloud there: reading must never make macOS download anything.

macOS can keep files and whole folders online only ("dataless"), in iCloud Drive and services like
it. Opening one downloads it, and the program waits. A scan opens every folder, so one scan
downloaded 1.3 GB of books and took 3 minutes instead of 15 seconds. macOS can refuse instead, one
thread at a time: reading then fails at once with :data:`ONLINE_ONLY`.
"""

from __future__ import annotations

import contextlib
import ctypes
import errno
from collections.abc import Iterator

#: The error from opening something that's only online, while downloads are off.
ONLINE_ONLY = errno.EDEADLK
#: ``SF_DATALESS`` from <sys/stat.h>: the flag on a file or folder whose contents are only online.
DATALESS = 0x40000000

# From <sys/resource.h>.
_IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES = 3
_IOPOL_SCOPE_THREAD = 1
_IOPOL_MATERIALIZE_DATALESS_FILES_OFF = 1

_libc = ctypes.CDLL(None, use_errno=True)
_AVAILABLE = hasattr(_libc, "setiopolicy_np")  # only on macOS


def _policy() -> int:
    return int(
        _libc.getiopolicy_np(_IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, _IOPOL_SCOPE_THREAD)
    )


def _set_policy(policy: int) -> None:
    _libc.setiopolicy_np(_IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, _IOPOL_SCOPE_THREAD, policy)


def turn_off_downloads() -> None:
    """Never download anything for the calling thread, from now on. For threads that only read."""
    if _AVAILABLE:
        _set_policy(_IOPOL_MATERIALIZE_DATALESS_FILES_OFF)


@contextlib.contextmanager
def no_downloads() -> Iterator[None]:
    """Never download anything for the calling thread inside this ``with``."""
    if not _AVAILABLE:
        yield
        return
    before = _policy()
    turn_off_downloads()
    try:
        yield
    finally:
        _set_policy(before)
