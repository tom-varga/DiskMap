"""Replacing identical copies of a file with APFS clones of one of them, to free their space.

A clone is a file of its own that shares its data blocks with the file it was cloned from, until
either is changed. Replacing a copy with a clone of the one kept frees the copy's space, while the
file stays where it was, with the same name, contents and details.

This is one of the three changes DiskMap may make to the user's files, and only after the user
confirms it (see CLAUDE.md). Each copy is made safe in turn:

1. **Checked:** it must still be byte-for-byte the same as the file kept, on the same volume, a
   plain file with no other hard links, owned by the user, and not in a synced folder.
2. **Cloned:** ``clonefile`` makes a clone of the file kept, beside the copy, under a temporary
   name (as Finder does when it duplicates a file).
3. **Given the copy's details:** ``copyfile`` copies its permissions, dates, flags, extended
   attributes (Finder tags among them) and access list onto the clone, and its creation date is
   set too.
4. **Swapped:** ``renamex_np`` with ``RENAME_SWAP`` exchanges the two in one step, so the copy's
   name never points at nothing. The old copy, now under the temporary name, is then removed: its
   contents are exactly the clone's, so nothing is lost.

If anything fails before the swap, the temporary clone is removed and the copy is left as it was.
"""

from __future__ import annotations

import ctypes
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass

from .scan.online import ONLINE_ONLY, no_downloads

_libc = ctypes.CDLL(None, use_errno=True)

_clonefile = _libc.clonefile
_clonefile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
_clonefile.restype = ctypes.c_int
CLONE_NOFOLLOW = 0x0001

_copyfile = _libc.copyfile
_copyfile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
_copyfile.restype = ctypes.c_int
#: COPYFILE_ACL | COPYFILE_STAT | COPYFILE_XATTR: everything but the contents.
COPYFILE_METADATA = 0x1 | 0x2 | 0x4

_renamex_np = _libc.renamex_np
_renamex_np.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
_renamex_np.restype = ctypes.c_int
RENAME_SWAP = 0x00000002

_setattrlist = _libc.setattrlist
_setattrlist.argtypes = [
    ctypes.c_char_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.c_uint32,
]
_setattrlist.restype = ctypes.c_int
ATTR_BIT_MAP_COUNT = 5
ATTR_CMN_CRTIME = 0x00000200
FSOPT_NOFOLLOW = 0x00000001


class _AttrList(ctypes.Structure):
    _fields_ = [
        ("bitmapcount", ctypes.c_ushort),
        ("reserved", ctypes.c_uint16),
        ("commonattr", ctypes.c_uint32),
        ("volattr", ctypes.c_uint32),
        ("dirattr", ctypes.c_uint32),
        ("fileattr", ctypes.c_uint32),
        ("forkattr", ctypes.c_uint32),
    ]


class _Timespec(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_nsec", ctypes.c_long)]


#: Parts of a path that mean a folder synced with a server, where a file whose identity changes
#: could be uploaded again, or turned into a placeholder.
SYNCED = ("/Library/Mobile Documents/", "/Library/CloudStorage/", "/Dropbox/")
CHUNK = 4 << 20


@dataclass(frozen=True)
class Outcome:
    """What happened to one copy."""

    path: str
    replaced: bool
    #: Why it was left as it was, when it wasn't replaced.
    reason: str = ""
    #: The space its own data took, now freed.
    freed: int = 0


def _check(result: int, what: str, path: str) -> None:
    if result != 0:
        err = ctypes.get_errno()
        raise OSError(err, f"{what}: {os.strerror(err)}", path)


def why_not(keep: str, copy: str) -> str | None:
    """Return why ``copy`` can't be replaced with a clone of ``keep``, or None if it can."""
    if os.path.realpath(keep) == os.path.realpath(copy):
        return "it's the copy being kept"
    if any(part in copy for part in SYNCED):
        return "it's in a synced folder (iCloud Drive, Dropbox and the like)"
    try:
        k, c = os.lstat(keep), os.lstat(copy)
    except OSError as e:
        return f"it can't be read: {e.strerror}"
    if not stat.S_ISREG(c.st_mode) or not stat.S_ISREG(k.st_mode):
        return "it isn't a plain file"
    if c.st_nlink > 1:
        return "it has other hard links, which would no longer be the same file"
    if c.st_uid != os.getuid():
        return "it belongs to another user"
    if c.st_dev != k.st_dev:
        return "it's on another volume, and clones only work within one"
    if c.st_size != k.st_size:
        return "it has changed since the search"
    return None


def same_bytes(a: str, b: str, stop: Callable[[], bool] | None = None) -> bool:
    """Return True if files ``a`` and ``b`` have exactly the same contents."""
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            if stop is not None and stop():
                return False
            ca, cb = fa.read(CHUNK), fb.read(CHUNK)
            if ca != cb:
                return False
            if not ca:
                return True


def replace_with_clone(keep: str, copy: str) -> int:
    """Replace ``copy`` with a clone of ``keep`` that has the copy's details; return the bytes freed.

    The caller has checked that the two are the same (see :func:`why_not` and :func:`same_bytes`).

    Raises:
        OSError: if it couldn't be done. The copy is then left as it was.
    """
    before = os.lstat(copy)
    folder, name = os.path.split(copy)
    temp = os.path.join(folder, f".{name}.diskmap-clone-{os.getpid()}")
    temp_b, copy_b = os.fsencode(temp), os.fsencode(copy)
    _check(_clonefile(os.fsencode(keep), temp_b, CLONE_NOFOLLOW), "making the clone", temp)
    try:
        _check(_copyfile(copy_b, temp_b, None, COPYFILE_METADATA), "copying details", copy)
        _set_created(temp_b, before.st_birthtime)
        _check(_renamex_np(temp_b, copy_b, RENAME_SWAP), "swapping in the clone", copy)
    except OSError:
        os.unlink(temp)  # the clone; the copy is untouched
        raise
    # The swap put the old copy under the temporary name: its contents are the clone's.
    os.unlink(temp)
    return before.st_blocks * 512


def _set_created(path: bytes, created: float) -> None:
    attrs = _AttrList(ATTR_BIT_MAP_COUNT, 0, ATTR_CMN_CRTIME, 0, 0, 0, 0)
    secs = int(created)
    when = _Timespec(secs, int((created - secs) * 1e9))
    result = _setattrlist(
        path, ctypes.byref(attrs), ctypes.byref(when), ctypes.sizeof(when), FSOPT_NOFOLLOW
    )
    _check(result, "setting the creation date", os.fsdecode(path))


def replace_copies(
    keep: str, copies: list[str], stop: Callable[[], bool] | None = None
) -> list[Outcome]:
    """Replace each of ``copies`` with a clone of ``keep``, checking each first.

    Copies that can't be replaced, or no longer match, are left as they are, with the reason.
    """
    outcomes = []
    for copy in copies:
        if stop is not None and stop():
            outcomes.append(Outcome(copy, False, "stopped"))
            continue
        reason = why_not(keep, copy)
        try:
            with no_downloads():
                if reason is None and not same_bytes(keep, copy, stop):
                    reason = "its contents have changed since the search"
        except OSError as e:
            online = e.errno == ONLINE_ONLY
            reason = (
                "one of them is only in iCloud" if online else f"it can't be read: {e.strerror}"
            )
        if reason is not None:
            outcomes.append(Outcome(copy, False, reason))
            continue
        try:
            outcomes.append(Outcome(copy, True, freed=replace_with_clone(keep, copy)))
        except OSError as e:
            outcomes.append(Outcome(copy, False, e.strerror or str(e)))
    return outcomes
