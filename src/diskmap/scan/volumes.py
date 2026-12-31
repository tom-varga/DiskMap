"""Mounted volumes: names, capacity, free space and how much each volume itself uses.

Read with ``statfs``/``getfsstat`` and ``getattrlist`` through ctypes. On APFS, ``statfs``
reports the whole container's used space, shared by every volume in it, so a volume's own usage
comes from ``ATTR_VOL_SPACEUSED`` instead. That is the figure a scan's total is compared with.
"""

from __future__ import annotations

import ctypes
import os
import platform
import struct
from dataclasses import dataclass

from . import cloud

_libc = ctypes.CDLL(None, use_errno=True)

# The macOS root volume is the sealed, read-only system volume. Everything else (/Users,
# /Applications, /Library and so on) lives on the Data volume and is linked into / by firmlinks,
# so a scan of Macintosh HD reads this instead.
DATA_VOLUME = "/System/Volumes/Data"

_MNT_RDONLY = 0x00000001
_MNT_LOCAL = 0x00001000
_MNT_DONTBROWSE = 0x00100000
_MNT_NOWAIT = 2
_MAXPATHLEN = 1024


class _StatFS(ctypes.Structure):
    # struct statfs with 64-bit inodes, the only layout on Apple Silicon (see _INODE64).
    _fields_ = [
        ("f_bsize", ctypes.c_uint32),
        ("f_iosize", ctypes.c_int32),
        ("f_blocks", ctypes.c_uint64),
        ("f_bfree", ctypes.c_uint64),
        ("f_bavail", ctypes.c_uint64),
        ("f_files", ctypes.c_uint64),
        ("f_ffree", ctypes.c_uint64),
        ("f_fsid", ctypes.c_int32 * 2),
        ("f_owner", ctypes.c_uint32),
        ("f_type", ctypes.c_uint32),
        ("f_flags", ctypes.c_uint32),
        ("f_fssubtype", ctypes.c_uint32),
        ("f_fstypename", ctypes.c_char * 16),
        ("f_mntonname", ctypes.c_char * _MAXPATHLEN),
        ("f_mntfromname", ctypes.c_char * _MAXPATHLEN),
        ("f_flags_ext", ctypes.c_uint32),
        ("f_reserved", ctypes.c_uint32 * 7),
    ]


# On Intel, the plain names are kept for old programs and fill in an older, smaller structure.
_INODE64 = "$INODE64" if platform.machine() == "x86_64" else ""
_statfs = _libc["statfs" + _INODE64]
_statfs.argtypes = [ctypes.c_char_p, ctypes.POINTER(_StatFS)]
_getfsstat = _libc["getfsstat" + _INODE64]
_getfsstat.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]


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


_ATTR_CMN_RETURNED_ATTRS = 0x80000000
_ATTR_VOL_INFO = 0x80000000
_ATTR_VOL_SIZE = 0x00000004
_ATTR_VOL_SPACEAVAIL = 0x00000010
_ATTR_VOL_NAME = 0x00002000
_ATTR_VOL_SPACEUSED = 0x00800000
_FSOPT_PACK_INVAL_ATTRS = 0x00000008
_VOL_REQUEST = _AttrList(
    5,
    0,
    _ATTR_CMN_RETURNED_ATTRS,
    _ATTR_VOL_INFO | _ATTR_VOL_SIZE | _ATTR_VOL_SPACEAVAIL | _ATTR_VOL_NAME | _ATTR_VOL_SPACEUSED,
    0,
    0,
    0,
)
# length, returned set (volume attributes at +8), size, available, space used, name reference.
# The kernel packs the space-used figure with the other sizes, ahead of the name, not in bit order.
_VOL = struct.Struct("<I4xI12xqqqiI")
_VOL_NAME_REF_AT = 48
_getattrlist = _libc.getattrlist
_getattrlist.argtypes = [
    ctypes.c_char_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.c_uint32,
]


@dataclass(frozen=True)
class Volume:
    """A mounted volume."""

    mount_point: str
    name: str
    fs_type: str
    #: The device or source it's mounted from, such as ``/dev/disk3s5``.
    source: str
    #: Total capacity in bytes. On APFS this is the whole container's size.
    capacity: int
    #: Bytes free for new files.
    available: int
    #: Bytes this volume itself uses. On APFS, the other volumes in its container use more.
    used: int
    flags: int

    @property
    def local(self) -> bool:
        """Return True for a disk attached to this Mac rather than a network share."""
        return bool(self.flags & _MNT_LOCAL)

    @property
    def read_only(self) -> bool:
        """Return True if the volume is mounted read-only."""
        return bool(self.flags & _MNT_RDONLY)


def _check(result: int, what: str) -> None:
    if result < 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), what)


def _decode(b: bytes) -> str:
    return b.decode("utf-8", "surrogateescape")


def _from_statfs(sf: _StatFS) -> Volume:
    mount_point = _decode(sf.f_mntonname)
    capacity = sf.f_blocks * sf.f_bsize
    available = sf.f_bavail * sf.f_bsize
    name, used = os.path.basename(mount_point) or mount_point, capacity - sf.f_bfree * sf.f_bsize
    buf = ctypes.create_string_buffer(2048)
    req = ctypes.byref(_VOL_REQUEST)
    if _getattrlist(sf.f_mntonname, req, buf, len(buf), _FSOPT_PACK_INVAL_ATTRS) == 0:
        _length, returned, size, avail, space_used, name_off, name_len = _VOL.unpack_from(buf.raw)
        if returned & _ATTR_VOL_NAME and name_len > 1:
            at = _VOL_NAME_REF_AT + name_off
            name = _decode(buf.raw[at : at + name_len - 1])
        if returned & _ATTR_VOL_SPACEUSED:
            used = space_used
        if returned & _ATTR_VOL_SIZE:
            capacity = size
        if returned & _ATTR_VOL_SPACEAVAIL:
            available = avail
    return Volume(
        mount_point=mount_point,
        name=name,
        fs_type=_decode(sf.f_fstypename),
        source=_decode(sf.f_mntfromname),
        capacity=capacity,
        available=available,
        used=used,
        flags=sf.f_flags,
    )


def volume_for(path: str) -> Volume:
    """Return the volume ``path`` is on.

    Raises:
        OSError: if ``path`` doesn't exist.
    """
    sf = _StatFS()
    _check(_statfs(os.fsencode(path), ctypes.byref(sf)), path)
    return _from_statfs(sf)


def list_volumes() -> list[Volume]:
    """Return the volumes Finder shows: the startup disk, external drives and network shares."""
    count = _getfsstat(None, 0, _MNT_NOWAIT)
    _check(count, "getfsstat")
    arr = (_StatFS * (count + 4))()
    count = _getfsstat(arr, ctypes.sizeof(arr), _MNT_NOWAIT)
    _check(count, "getfsstat")
    found = []
    for sf in arr[:count]:
        if sf.f_flags & _MNT_DONTBROWSE and _decode(sf.f_mntonname) != "/":
            continue
        found.append(_from_statfs(sf))
    return found


def is_mount_point(path: str) -> bool:
    """Return True if a volume is mounted at ``path``."""
    try:
        return volume_for(path).mount_point == os.path.abspath(path)
    except OSError:
        return False


def scan_target(path: str) -> tuple[str, str]:
    """Return ``(folder to read, path to show)`` for a scan of ``path``.

    Scanning ``/`` reads the Data volume and shows it as ``/``. Reading ``/`` itself would stop
    at the firmlinks into the Data volume and see only the small system volume.
    """
    path = os.path.abspath(path)
    if path == "/" and is_mount_point(DATA_VOLUME):
        return DATA_VOLUME, "/"
    return path, path


def display_name(real_root: str, display_root: str) -> str:
    """Return what to call a scan's root: a volume's name, or the folder's own name."""
    if cloud.is_cloud(real_root):
        return cloud.NAME
    try:
        if display_root == "/":
            return volume_for("/").name
        vol = scanned_volume(real_root)
    except OSError:
        vol = None
    if vol is not None:
        return vol.name
    return os.path.basename(display_root.rstrip("/")) or display_root


def scanned_volume(real_root: str) -> Volume | None:
    """Return the volume, if ``real_root`` is the top of one, so totals can be compared with it."""
    try:
        vol = volume_for(real_root)
    except OSError:
        return None
    return vol if vol.mount_point == os.path.abspath(real_root) else None
