"""What reading one folder produces, whichever reader did it."""

from __future__ import annotations

from array import array
from dataclasses import dataclass, field


@dataclass(slots=True)
class Listing:
    """One folder's entries, split into subfolders and files.

    Files are kept in parallel arrays (one slot per file) rather than one object each, because a
    full disk has millions of them.
    """

    #: Subfolders as ``(name, mtime)``. Mount points are left out.
    dirs: list[tuple[str, int]] = field(default_factory=list)
    #: File names, including symlinks and anything else that isn't a folder.
    names: list[str] = field(default_factory=list)
    #: Allocated bytes on disk, per file.
    sizes: array[int] = field(default_factory=lambda: array("q"))
    #: Logical length in bytes, per file.
    logical: array[int] = field(default_factory=lambda: array("q"))
    #: Modification time in whole seconds, per file.
    mtimes: array[int] = field(default_factory=lambda: array("q"))
    #: ``(index, file id)`` for files with more than one hard link, so the walker can count each
    #: once.
    links: list[tuple[int, int]] = field(default_factory=list)
    #: ``(index, clone id)`` for files whose blocks are shared with APFS clones, so the walker can
    #: count the shared space once. Only the bulk reader can tell.
    clones: list[tuple[int, int]] = field(default_factory=list)
    #: Names of the files whose contents are only online, such as in iCloud.
    online: list[str] = field(default_factory=list)
    #: Entries that couldn't be read, such as files that vanished mid-scan.
    errors: int = 0
    #: Subfolders skipped because another volume is mounted on them.
    mounts: list[str] = field(default_factory=list)
