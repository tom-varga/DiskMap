"""Kinds of file: video, photos, music, and so on, for coloring the map and totalling by kind.

A file's kind comes from the folder it's in when that folder is special, otherwise from its
extension:
- **Packages and special folders** give everything inside them one kind: all of a Photos
  library is photos, all of an ``.app`` is apps, and everything in a ``Caches`` folder or a
  ``node_modules`` is caches or developer files. The outermost such folder decides.
- **Extensions** decide the rest. Files without a known extension are Other.

:class:`KindIndex` works out how much of each kind every folder holds, once per scan, a slice
at a time (a whole disk takes about a second). The map then colors a folder too small to show
its contents, or a block of small items, by the kind it holds most of.
"""

from __future__ import annotations

from array import array
from dataclasses import dataclass

from ..scan.tree import Dir, Tree
from . import treemap as tm

VIDEO, PHOTOS, AUDIO, DOCUMENTS, ARCHIVES, APPS, DEVELOPER, CACHES, OTHER = range(9)
COUNT = 9
#: Names for the Kinds tab and the menus, in kind order.
NAMES = (
    "Video",
    "Photos and Images",
    "Music and Audio",
    "Documents",
    "Archives and Disk Images",
    "Apps",
    "Developer",
    "Caches",
    "Other",
)


def _extensions(kind: int, names: str) -> dict[str, int]:
    return dict.fromkeys(names.split(), kind)


_BY_EXTENSION: dict[str, int] = {
    **_extensions(
        VIDEO,
        "mp4 m4v mov mkv avi wmv flv webm mpg mpeg m2ts mts ts vob 3gp braw r3d mxf insv lrv",
    ),
    **_extensions(
        PHOTOS,
        "jpg jpeg png gif heic heif tif tiff bmp webp dng cr2 cr3 nef arw orf rw2 raf srw "
        "psd psb xcf svg ico icns exr hdr avif jxl",
    ),
    **_extensions(
        AUDIO, "mp3 m4a m4b aac wav aif aiff flac alac ogg oga opus wma mid midi caf amr ape"
    ),
    **_extensions(
        DOCUMENTS,
        "pdf doc docx xls xlsx ppt pptx key pages numbers txt rtf rtfd md csv tsv odt ods odp "
        "epub mobi azw azw3 tex html htm eml mbox emlx",
    ),
    **_extensions(
        ARCHIVES,
        "zip gz tgz bz2 tbz xz txz zst 7z rar tar dmg iso img sparseimage sparsebundle cdr "
        "vmdk vdi qcow2 raw",
    ),
    **_extensions(APPS, "pkg mpkg ipa apk exe msi"),
    **_extensions(
        DEVELOPER,
        "o a so dylib pyc pyo class jar whl obj pdb dSYM swiftmodule pch gch map",
    ),
}

#: Packages and special folders whose whole contents take one kind, by suffix or by name.
_PACKAGE_SUFFIXES: dict[str, int] = {
    ".app": APPS,
    ".appex": APPS,
    ".framework": DEVELOPER,
    ".photoslibrary": PHOTOS,
    ".photolibrary": PHOTOS,
    ".aplibrary": PHOTOS,
    ".lrlibrary": PHOTOS,
    ".lrdata": PHOTOS,
    ".fcpbundle": VIDEO,
    ".imovielibrary": VIDEO,
    ".tvlibrary": VIDEO,
    ".musiclibrary": AUDIO,
    ".band": AUDIO,
    ".logicx": AUDIO,
    ".xcodeproj": DEVELOPER,
    ".xcworkspace": DEVELOPER,
    ".xcarchive": DEVELOPER,
    ".dsym": DEVELOPER,
    ".sparsebundle": ARCHIVES,
    ".docset": DEVELOPER,
}
_SPECIAL_FOLDERS: dict[str, int] = {
    "caches": CACHES,
    ".cache": CACHES,
    "cache": CACHES,
    ".git": DEVELOPER,
    "node_modules": DEVELOPER,
    "deriveddata": DEVELOPER,
    "__pycache__": DEVELOPER,
    ".venv": DEVELOPER,
    "venv": DEVELOPER,
    "site-packages": DEVELOPER,
    ".gradle": DEVELOPER,
    ".m2": DEVELOPER,
    ".cargo": DEVELOPER,
    ".rustup": DEVELOPER,
    "pods": DEVELOPER,
    ".npm": DEVELOPER,
    "coresimulator": DEVELOPER,
}


def folder_kind(name: str) -> int | None:
    """Return the kind everything in a folder called ``name`` takes, or None for most folders."""
    lower = name.lower()
    special = _SPECIAL_FOLDERS.get(lower)
    if special is not None:
        return special
    dot = lower.rfind(".")
    return _PACKAGE_SUFFIXES.get(lower[dot:]) if dot > 0 else None


def extension_kind(name: str) -> int:
    """Return the kind a file's name says it is, from its extension."""
    dot = name.rfind(".")
    if dot <= 0:
        return OTHER
    return _BY_EXTENSION.get(name[dot + 1 :].lower(), OTHER)


@dataclass(frozen=True)
class Totals:
    """How much of each kind a folder holds, with everything inside it."""

    sizes: tuple[int, ...]

    @property
    def total(self) -> int:
        """Return the bytes of every kind together."""
        return sum(self.sizes)

    def most(self) -> int | None:
        """Return the kind with the most bytes, or None if there's nothing."""
        best = max(range(COUNT), key=lambda k: self.sizes[k])
        return best if self.sizes[best] > 0 else None


class KindIndex:
    """Each folder's total of each kind, for one tree, worked out a slice at a time.

    Totals are kept in one flat array, :data:`COUNT` numbers per folder, so a whole disk costs
    about 25 MB rather than an array object per folder. Rows are found by folder object (they hash
    by identity), which costs less than keying by ``id()``.
    """

    def __init__(self, tree: Tree, logical: bool = False) -> None:
        self.tree = tree
        self.logical = logical
        self._dirs = list(tree.dirs())  # parents before children
        self._row: dict[Dir, int] = {d: i for i, d in enumerate(self._dirs)}
        #: The kind each folder's contents take from it or an enclosing folder, plus 1 (0: none).
        self._context = bytearray(len(self._dirs))
        for i, d in enumerate(self._dirs):
            parent = self._row.get(d.parent) if d.parent is not None else None
            inherited = self._context[parent] if parent is not None else 0
            if inherited:
                self._context[i] = inherited
            elif d.parent is not None:
                k = folder_kind(d.name)
                self._context[i] = k + 1 if k is not None else 0
        self._sizes = array("q", [0]) * (COUNT * len(self._dirs))
        self._next = len(self._dirs) - 1  # children before parents, from the end
        self.done = not self._dirs

    def step(self, folders: int = 5000) -> bool:
        """Total up to ``folders`` more folders; return True once every folder is done."""
        sizes = self._sizes
        stop = max(-1, self._next - folders)
        for i in range(self._next, stop, -1):
            d = self._dirs[i]
            base = i * COUNT
            own = d.logical if self.logical else d.sizes
            if len(own):
                context = self._context[i]
                if context:
                    sizes[base + context - 1] += sum(own)
                else:
                    for name, s in zip(d.file_names(), own, strict=True):
                        sizes[base + extension_kind(name)] += s
            for c in d.dirs:
                cb = self._row[c] * COUNT
                for k in range(COUNT):
                    sizes[base + k] += sizes[cb + k]
        self._next = stop
        self.done = stop < 0
        return self.done

    def run(self) -> KindIndex:
        """Finish the totals and return this index."""
        while not self.step(1 << 30):
            pass
        return self

    def has(self, d: Dir) -> bool:
        """Return True if ``d`` belongs to this index's tree."""
        return d in self._row

    def totals(self, d: Dir) -> Totals:
        """Return how much of each kind folder ``d`` holds (zeros until it's been totalled)."""
        row = self._row.get(d)
        if row is None:
            return Totals((0,) * COUNT)
        base = row * COUNT
        return Totals(tuple(self._sizes[base : base + COUNT]))

    def file_kind(self, d: Dir, name: str) -> int:
        """Return the kind of the file called ``name`` in folder ``d``."""
        row = self._row.get(d)
        context = self._context[row] if row is not None else 0
        return context - 1 if context else extension_kind(name)

    def folder_context(self, d: Dir) -> int | None:
        """Return the kind everything in ``d`` takes from it or an enclosing folder, if any."""
        row = self._row.get(d)
        context = self._context[row] if row is not None else 0
        return context - 1 if context else None


class KindHighlight:
    """Which blocks hold files of one kind, for lighting them up like a search's matches."""

    #: Lit blocks aren't outlined: a kind can be thousands of blocks, and dimming the rest is
    #: enough to see them.
    outlined = False

    def __init__(self, index: KindIndex, kind: int) -> None:
        self.index = index
        self.kind = kind

    def holds(self, d: Dir) -> bool:
        """Return True if folder ``d`` holds any files of the kind."""
        return self.index.totals(d).sizes[self.kind] > 0

    def lit(self, box: tm.Box, siblings: list[tm.Box]) -> bool:
        """Return True if block ``box`` stands for files of the kind, and nothing else."""
        ix, k = self.index, self.kind
        if box.kind == tm.FILE:
            return ix.file_kind(box.dir, box.name) == k
        if box.kind == tm.FOLDER:
            if ix.folder_context(box.dir) == k:
                return True  # a package or special folder: all of it is the kind
            return not box.children and self.holds(box.dir)
        if box.kind == tm.SMALL:
            # Lit if the folder holds more of the kind than its blocks with their own place show.
            shown = 0
            for b in siblings:
                if b.kind == tm.FILE and ix.file_kind(b.dir, b.name) == k:
                    shown += b.size
                elif b.kind == tm.FOLDER and b is not box:
                    shown += ix.totals(b.dir).sizes[k]
            return ix.totals(box.dir).sizes[k] > shown
        return False


#: Packages whose insides belong to the app that made them: removing one file from inside can
#: break the app, or damage a library such as Photos'. Move to Trash is off for what's inside one.
PROTECTED_SUFFIXES = (
    ".app",
    ".appex",
    ".framework",
    ".bundle",
    ".plugin",
    ".kext",
    ".photoslibrary",
    ".photolibrary",
    ".aplibrary",
    ".lrlibrary",
    ".lrdata",
    ".musiclibrary",
    ".tvlibrary",
    ".imovielibrary",
    ".fcpbundle",
    ".logicx",
    ".band",
    ".sparsebundle",
    ".xcarchive",
)


def package_of(d: Dir) -> Dir | None:
    """Return the outermost package that is or holds folder ``d``, or None if it's in none."""
    found = None
    node: Dir | None = d
    while node is not None:
        if node.parent is not None and node.name.lower().endswith(PROTECTED_SUFFIXES):
            found = node
        node = node.parent
    return found
