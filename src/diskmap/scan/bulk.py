"""Read a folder through macOS's ``getattrlistbulk()``, called with ctypes.

One system call fills a buffer with many entries at once, each with its type, sizes and dates. A
scan then makes about one call per folder instead of one ``lstat()`` per file, which measured
about twice as fast as ``os.scandir`` and keeps scaling to 8 threads (see docs/PLAN.md).
"""

from __future__ import annotations

import ctypes
import os
import struct

from .listing import Listing
from .online import DATALESS

_libc = ctypes.CDLL(None, use_errno=True)
try:
    _getattrlistbulk = _libc.getattrlistbulk
except AttributeError:  # not macOS
    AVAILABLE = False
else:
    AVAILABLE = True
    _getattrlistbulk.argtypes = [
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_uint64,
    ]
    _getattrlistbulk.restype = ctypes.c_int

# From <sys/attr.h> and <sys/vnode.h>.
_ATTR_BIT_MAP_COUNT = 5
_ATTR_CMN_NAME = 0x00000001
_ATTR_CMN_OBJTYPE = 0x00000008
_ATTR_CMN_MODTIME = 0x00000400
_ATTR_CMN_FLAGS = 0x00040000
_ATTR_CMN_FILEID = 0x02000000
_ATTR_CMN_ERROR = 0x20000000
_ATTR_CMN_RETURNED_ATTRS = 0x80000000
_ATTR_DIR_MOUNTSTATUS = 0x00000004
_ATTR_FILE_LINKCOUNT = 0x00000001
_ATTR_FILE_TOTALSIZE = 0x00000002
_ATTR_FILE_ALLOCSIZE = 0x00000004
# Extended common attributes go in the fork-attribute slot when FSOPT_ATTR_CMN_EXTENDED is set.
_ATTR_CMNEXT_CLONEID = 0x00000100
_ATTR_CMNEXT_CLONE_REFCNT = 0x00001000
_DIR_MNTSTATUS_MNTPOINT = 0x00000001
_FSOPT_PACK_INVAL_ATTRS = 0x00000008
_FSOPT_ATTR_CMN_EXTENDED = 0x00000020
_OPTIONS = _FSOPT_PACK_INVAL_ATTRS | _FSOPT_ATTR_CMN_EXTENDED
_VDIR = 2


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


_REQUEST = _AttrList(
    _ATTR_BIT_MAP_COUNT,
    0,
    _ATTR_CMN_RETURNED_ATTRS
    | _ATTR_CMN_NAME
    | _ATTR_CMN_ERROR
    | _ATTR_CMN_OBJTYPE
    | _ATTR_CMN_MODTIME
    | _ATTR_CMN_FLAGS
    | _ATTR_CMN_FILEID,
    0,
    _ATTR_DIR_MOUNTSTATUS,
    _ATTR_FILE_LINKCOUNT | _ATTR_FILE_TOTALSIZE | _ATTR_FILE_ALLOCSIZE,
    _ATTR_CMNEXT_CLONEID | _ATTR_CMNEXT_CLONE_REFCNT,
)

# Each entry starts with the same fields:
#   length, returned attribute set (common and volume skipped; folder, file, extended),
#   error, name reference (offset, length), object type, modified time (seconds, nanoseconds),
#   flags, file id.
# The kernel packs ATTR_CMN_ERROR straight after the returned set; the rest follow bit order.
# Folder attributes follow only for folders, and file attributes only for everything else, as the
# returned set says. The extended attributes (clone id, then how many clones share the blocks)
# come after those. FSOPT_PACK_INVAL_ATTRS fills in zeros for anything a file system lacks, so
# within each group the layout is fixed.
_COMMON = struct.Struct("<I8xIIIIiIIqqIQ")
_FILE = struct.Struct("<Iqq")  # link count, logical size, allocated size
_DIR = struct.Struct("<I")  # mount status
_CLONE = struct.Struct("<QI")  # clone id, clone reference count
_TAIL_AT = _COMMON.size
_NAME_REF_AT = 28  # the name offset counts from the name reference itself

#: Bytes per read buffer. About 2,500 entries fit; a bigger folder takes several calls.
BUFFER_SIZE = 256 * 1024


def new_buffer(size: int = BUFFER_SIZE) -> ctypes.Array[ctypes.c_char]:
    """Return a read buffer. Each thread needs its own."""
    return ctypes.create_string_buffer(size)


def list_dir(path: str, buf: ctypes.Array[ctypes.c_char], dev: int = 0) -> Listing:
    """Read every entry of the folder at ``path``.

    Args:
        buf: from :func:`new_buffer`, reused between calls.
        dev: unused; mount points are recognised from their mount status instead. Accepted so
            both readers share one signature.

    Raises:
        OSError: if the folder can't be opened or read.
    """
    out = Listing()
    dirs, names, sizes, logical, mtimes = out.dirs, out.names, out.sizes, out.logical, out.mtimes
    unpack, unpack_file, unpack_dir = _COMMON.unpack_from, _FILE.unpack_from, _DIR.unpack_from
    unpack_clone = _CLONE.unpack_from
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        addr = ctypes.addressof(buf)
        size = len(buf)
        mv = memoryview(buf).cast("B")
        while True:
            n = _getattrlistbulk(fd, ctypes.byref(_REQUEST), addr, size, _OPTIONS)
            if n < 0:
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err), path)
            if n == 0:
                return out
            off = 0
            for _ in range(n):
                (length, dirattr, fileattr, extattr, error, name_off, name_len, objtype, mtime, _ns, flags, fileid) = unpack(mv, off)  # fmt: skip
                at = off + _NAME_REF_AT + name_off
                name = mv[at : at + name_len - 1].tobytes().decode("utf-8", "surrogateescape")
                if error:
                    out.errors += 1
                elif objtype == _VDIR:
                    if dirattr and unpack_dir(mv, off + _TAIL_AT)[0] & _DIR_MNTSTATUS_MNTPOINT:
                        out.mounts.append(name)
                    else:
                        dirs.append((name, mtime))
                else:
                    nlink, total, alloc = unpack_file(mv, off + _TAIL_AT) if fileattr else (1, 0, 0)
                    if nlink > 1:
                        out.links.append((len(names), fileid))
                    if extattr & _ATTR_CMNEXT_CLONE_REFCNT:
                        at = off + _TAIL_AT + (_FILE.size if fileattr else 0)
                        clone_id, refs = unpack_clone(mv, at)
                        if refs > 1:
                            out.clones.append((len(names), clone_id))
                    if flags & DATALESS:
                        out.online.append(name)
                    names.append(name)
                    sizes.append(alloc)
                    logical.append(total)
                    mtimes.append(mtime)
                off += length
    finally:
        os.close(fd)
