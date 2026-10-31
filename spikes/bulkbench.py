"""Benchmark: getattrlistbulk via ctypes, one syscall returns many entries with sizes."""

import ctypes
import os
import struct
import sys
import threading
import time
from collections import deque

libc = ctypes.CDLL(None, use_errno=True)
libc.getattrlistbulk.argtypes = [
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.c_uint64,
]
libc.getattrlistbulk.restype = ctypes.c_int

ATTR_BIT_MAP_COUNT = 5
ATTR_CMN_NAME = 0x00000001
ATTR_CMN_OBJTYPE = 0x00000008
ATTR_CMN_FILEID = 0x02000000
ATTR_CMN_ERROR = 0x20000000
ATTR_CMN_RETURNED_ATTRS = 0x80000000
ATTR_FILE_LINKCOUNT = 0x00000001
ATTR_FILE_ALLOCSIZE = 0x00000004
FSOPT_PACK_INVAL_ATTRS = 0x00000008
VDIR = 2


class AttrList(ctypes.Structure):
    _fields_ = [
        ("bitmapcount", ctypes.c_ushort),
        ("reserved", ctypes.c_uint16),
        ("commonattr", ctypes.c_uint32),
        ("volattr", ctypes.c_uint32),
        ("dirattr", ctypes.c_uint32),
        ("fileattr", ctypes.c_uint32),
        ("forkattr", ctypes.c_uint32),
    ]


ALIST = AttrList(
    ATTR_BIT_MAP_COUNT,
    0,
    ATTR_CMN_RETURNED_ATTRS | ATTR_CMN_NAME | ATTR_CMN_ERROR | ATTR_CMN_OBJTYPE | ATTR_CMN_FILEID,
    0,
    0,
    ATTR_FILE_LINKCOUNT | ATTR_FILE_ALLOCSIZE,
    0,
)
# With FSOPT_PACK_INVAL_ATTRS every requested attribute is packed, so the layout is fixed:
# length, returned[5], error, name_ref(off,len), objtype, fileid, linkcount, allocsize
ENTRY = struct.Struct("<I20xIiIIQIq")
BUFSIZE = 256 * 1024


def list_dir(path, buf):
    """Yield (name, is_dir, fileid, nlink, allocsize) for each entry in path."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        addr = ctypes.addressof(buf)
        while True:
            n = libc.getattrlistbulk(fd, ctypes.byref(ALIST), addr, BUFSIZE, FSOPT_PACK_INVAL_ATTRS)
            if n < 0:
                raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()), path)
            if n == 0:
                return
            mv = memoryview(buf)
            off = 0
            for _ in range(n):
                length, err, name_off, name_len, objtype, fileid, nlink, alloc = ENTRY.unpack_from(
                    mv, off
                )
                name_at = off + 28 + name_off  # name_ref sits after length(4)+returned(20)+error(4)
                name = bytes(mv[name_at : name_at + name_len - 1]).decode(
                    "utf-8", "surrogateescape"
                )
                off += length
                if err:
                    continue
                yield name, objtype == VDIR, fileid, nlink, alloc
    finally:
        os.close(fd)


def scan(roots, nthreads):
    queue = deque(roots)
    cv = threading.Condition()
    pending = [len(roots)]
    totals = {"files": 0, "dirs": 0, "bytes": 0, "denied": 0}
    lock = threading.Lock()
    seen = set()

    def worker():
        buf = ctypes.create_string_buffer(BUFSIZE)
        files = dirs = nbytes = denied = 0
        while True:
            with cv:
                while not queue and pending[0]:
                    cv.wait()
                if not queue:
                    break
                path = queue.popleft()
            subdirs = []
            try:
                for name, is_dir, fileid, nlink, alloc in list_dir(path, buf):
                    if is_dir:
                        subdirs.append(path + "/" + name)
                        dirs += 1
                    else:
                        files += 1
                        if nlink > 1:
                            with lock:
                                if fileid in seen:
                                    continue
                                seen.add(fileid)
                        nbytes += alloc
            except OSError:
                denied += 1
            with cv:
                queue.extend(subdirs)
                pending[0] += len(subdirs) - 1
                cv.notify_all()
        with lock:
            totals["files"] += files
            totals["dirs"] += dirs
            totals["bytes"] += nbytes
            totals["denied"] += denied

    threads = [threading.Thread(target=worker) for _ in range(nthreads)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return time.perf_counter() - t0, totals


if __name__ == "__main__":
    roots = sys.argv[1:]
    print(sys.version.split()[0], "GIL" if sys._is_gil_enabled() else "free-threaded")
    for n in (1, 2, 4, 8):
        dt, t = scan(roots, n)
        print(
            f"threads={n:2d}  {dt:6.2f}s  files={t['files']:,}  dirs={t['dirs']:,}  "
            f"{t['bytes'] / 1e9:.1f} GB  denied={t['denied']}  "
            f"{(t['files'] + t['dirs']) / dt:,.0f} entries/s"
        )
