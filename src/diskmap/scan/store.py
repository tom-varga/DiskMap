"""Save and load scans, so reopening a recent one is instant.

A scan is a zstd-compressed stream of ``marshal``-encoded plain values (strings, ints and the
arrays' raw bytes, no custom classes): a header, then the folders in chunks, then ``None``, then
the APFS clone groups, each preceded by its length. The header alone says what was scanned, when, and the totals, so the list
of recent scans reads only that.
``marshal`` is fast and, unlike ``pickle``, never runs code while loading. Chunking keeps saving
and loading from holding a second copy of the whole tree in memory.
"""

from __future__ import annotations

import hashlib
import io
import marshal
import os
import struct
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from compression import zstd

from .tree import Clones, Dir, Tree

FORMAT = 3  # 2: the header has the shown root and the totals; 3: clone groups
_CHUNK = 4096  # folders per marshal record
_LENGTH = struct.Struct("<I")
SUFFIX = ".dmscan"


def support_dir() -> Path:
    """Return the app's folder in Application Support (``$DISKMAP_SUPPORT_DIR`` overrides it)."""
    override = os.environ.get("DISKMAP_SUPPORT_DIR")
    if override:
        return Path(override)
    return Path.home() / "Library" / "Application Support" / "DiskMap"


def path_for(real_root: str) -> Path:
    """Return where the scan of ``real_root`` is saved by default."""
    digest = hashlib.sha256(real_root.encode("utf-8", "surrogateescape")).hexdigest()[:16]
    return support_dir() / "scans" / f"{digest}{SUFFIX}"


@dataclass(frozen=True)
class Saved:
    """A saved scan, as its header describes it."""

    path: Path
    real_root: str
    #: The root as shown, such as "/" for Macintosh HD.
    display_root: str
    scanned_at: float
    size: int
    logical_size: int
    count: int


def _to_bytes(a: array[int]) -> bytes:
    return a.tobytes() if a else b""


def _from_bytes(b: bytes) -> array[int]:
    a = array("q")
    a.frombytes(b)
    return a


def _header(tree: Tree) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "real_root": tree.real_root,
        "display_root": tree.root.name,
        "size": tree.root.size,
        "logical_size": tree.root.logical_size,
        "count": tree.root.count,
        "scanned_at": tree.scanned_at,
        "elapsed": tree.elapsed,
        "mounts": tree.mounts,
        "hardlink_dupes": tree.hardlink_dupes,
        "entry_errors": tree.entry_errors,
        "cancelled": tree.cancelled,
    }


def _put(z: zstd.ZstdFile, value: Any) -> None:
    data = marshal.dumps(value)
    z.write(_LENGTH.pack(len(data)))
    z.write(data)


def _get(z: zstd.ZstdFile) -> Any:
    head = z.read(_LENGTH.size)
    if len(head) != _LENGTH.size:
        raise EOFError("saved scan ends early")
    (n,) = _LENGTH.unpack(head)
    data = z.read(n)
    if len(data) != n:
        raise EOFError("saved scan ends early")
    return marshal.loads(data)


def _check(header: Any) -> dict[str, Any]:
    if not isinstance(header, dict) or header.get("format") != FORMAT:
        raise ValueError("saved scan is from another version")
    return header


def write(tree: Tree, f: BinaryIO) -> None:
    """Write ``tree`` to the binary file ``f``."""
    with zstd.ZstdFile(f, "wb", level=3) as z:
        _put(z, _header(tree))
        index: dict[int, int] = {}
        chunk = []
        for i, d in enumerate(tree.dirs()):
            index[id(d)] = i
            parent = index[id(d.parent)] if d.parent is not None else -1
            chunk.append(
                (
                    parent,
                    d.name,
                    d.mtime,
                    d.error,
                    d.names,
                    _to_bytes(d.sizes),
                    _to_bytes(d.logical),
                    _to_bytes(d.mtimes),
                )
            )
            if len(chunk) == _CHUNK:
                _put(z, chunk)
                chunk = []
        _put(z, chunk)
        _put(z, None)
        _put(
            z,
            [
                (index[id(c.dir)], c.index, c.clone_id, c.alloc)
                for group in tree.clones.groups.values()
                for c in group
            ],
        )


def read(f: BinaryIO) -> Tree:
    """Read a tree written by :func:`write`.

    Raises:
        ValueError: if the data isn't a saved scan this version can read.
    """
    dirs: list[Dir] = []
    try:
        with zstd.ZstdFile(f, "rb") as z:
            header = _check(_get(z))
            while (chunk := _get(z)) is not None:
                for parent, name, mtime, error, names, sizes, logical, mtimes in chunk:
                    d = Dir(name, dirs[parent] if parent >= 0 else None, mtime)
                    d.error = error
                    if names:
                        d.names = names
                        d.sizes, d.logical, d.mtimes = _from_bytes(sizes), _from_bytes(logical), _from_bytes(mtimes)  # fmt: skip
                    if d.parent is not None:
                        d.parent.dirs.append(d)
                    dirs.append(d)
            clones = Clones()
            for dir_index, file_index, clone_id, alloc in _get(z):
                clones.add(dirs[dir_index], file_index, clone_id, alloc)
    except (zstd.ZstdError, EOFError, TypeError, IndexError, ValueError) as e:
        raise ValueError(f"not a saved scan: {e}") from e
    if not dirs:
        raise ValueError("saved scan is empty")
    tree = Tree(
        root=dirs[0],
        real_root=header["real_root"],
        scanned_at=header["scanned_at"],
        elapsed=header["elapsed"],
        mounts=header["mounts"],
        hardlink_dupes=header["hardlink_dupes"],
        entry_errors=header["entry_errors"],
        cancelled=header["cancelled"],
        clones=clones,
    )
    tree.add_totals()
    return tree


def dumps(tree: Tree) -> bytes:
    """Encode ``tree`` as compressed bytes."""
    buf = io.BytesIO()
    write(tree, buf)
    return buf.getvalue()


def loads(data: bytes) -> Tree:
    """Decode bytes from :func:`dumps`.

    Raises:
        ValueError: if the data isn't a saved scan this version can read.
    """
    return read(io.BytesIO(data))


def save(tree: Tree, path: Path | None = None) -> Path:
    """Write ``tree`` to ``path`` (default: :func:`path_for` its root) and return the path."""
    path = path or path_for(tree.real_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("wb") as f:
        write(tree, f)
    tmp.replace(path)
    return path


def load(path: Path) -> Tree:
    """Read a saved scan.

    Raises:
        OSError: if the file can't be read.
        ValueError: if it isn't a saved scan this version can read.
    """
    with path.open("rb") as f:
        return read(f)


def read_header(path: Path) -> Saved:
    """Read just the header of a saved scan.

    Raises:
        OSError: if the file can't be read.
        ValueError: if it isn't a saved scan this version can read.
    """
    try:
        with path.open("rb") as f, zstd.ZstdFile(f, "rb") as z:
            h = _check(_get(z))
    except (zstd.ZstdError, EOFError, TypeError) as e:
        raise ValueError(f"not a saved scan: {e}") from e
    return Saved(
        path=path,
        real_root=h["real_root"],
        display_root=h["display_root"],
        scanned_at=h["scanned_at"],
        size=h["size"],
        logical_size=h["logical_size"],
        count=h["count"],
    )


def list_saved() -> list[Saved]:
    """Return the saved scans, newest first. Files this version can't read are left out."""
    found = []
    for path in (support_dir() / "scans").glob(f"*{SUFFIX}"):
        try:
            found.append(read_header(path))
        except (OSError, ValueError):
            continue
    found.sort(key=lambda s: s.scanned_at, reverse=True)
    return found


def remove(path: Path) -> None:
    """Delete a saved scan (DiskMap's own file, never anything scanned)."""
    path.unlink(missing_ok=True)
