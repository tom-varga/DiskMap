"""The panel beside the map: lists that help find what to clean up.

- **This Folder:** everything directly in the folder, like a Finder window, small files included.
- **Search:** the matches of the search typed above the map, everywhere or in the folder shown.
- **Largest:** the largest files in a folder, with size and age filters.
- **Kinds:** how much of each kind of file a folder holds; choosing one lights it up on the map.
- **Changes:** what changed since an earlier scan of the same disk or folder.
- **Duplicates:** groups of identical files found by Item ▸ Find Duplicates.
- **Caches:** build folders, tools' caches and agents' worktrees, ticked to move to the Trash.
- **Basket:** what the user collected with Add to Basket, to move to the Trash together.

The panel lists one folder (its scope): always the one the map shows. Pointing at a row points the
file out on the map; double-clicking a row zooms the map into the file's folder.
"""

from __future__ import annotations

import html
import time
from functools import cache

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QKeyEvent, QPainter, QPixmap, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..basket import Held
from ..layout import caches, changes, kinds
from ..layout.ignore import NOTHING, Ignore
from ..layout.kinds import KindIndex, Totals, package_of
from ..layout.largest import FileRef, largest_files
from ..layout.search import Matches
from ..scan import duplicates
from ..scan.tree import Dir, Tree, join
from ..units import fmt_count, fmt_size
from . import colours

YEAR = 365.25 * 24 * 3600
#: (label, bytes) for the size filter; the default is marked by DEFAULT_SIZE.
SIZES = [("Any size", 0), ("1 MB", 10**6), ("10 MB", 10**7), ("100 MB", 10**8), ("1 GB", 10**9)]
DEFAULT_SIZE = 3
#: (label, years) for the age filter.
AGES = [
    ("Any age", 0),
    ("Not modified for 1 year", 1),
    ("Not modified for 2 years", 2),
    ("Not modified for 5 years", 5),
]
NAME, SIZE, MODIFIED, FOLDER = range(4)


class _Row(QTreeWidgetItem):
    """A file in the list, sorting by size and date as numbers."""

    def __init__(self, ref: FileRef, folder: str) -> None:
        when = time.strftime("%-d %b %Y", time.localtime(ref.mtime)) if ref.mtime > 0 else "—"
        super().__init__([ref.name(), fmt_size(ref.size), when, folder or "—"])
        self.ref = ref
        self.setTextAlignment(SIZE, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setToolTip(FOLDER, folder)

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        if not isinstance(other, _Row):
            return super().__lt__(other)
        column = self.treeWidget().sortColumn() if self.treeWidget() else SIZE
        if column == SIZE:
            return self.ref.size < other.ref.size
        if column == MODIFIED:
            return self.ref.mtime < other.ref.mtime
        return self.text(column).lower() < other.text(column).lower()


class _EntryRow(QTreeWidgetItem):
    """A file or folder directly in the panel's folder, sorting by size, date and name."""

    def __init__(
        self, name: str, d: Dir, index: int, size: int, mtime: int, kind: str, is_folder: bool
    ) -> None:
        when = time.strftime("%-d %b %Y", time.localtime(mtime)) if mtime > 0 else "—"
        super().__init__([name + ("/" if is_folder else ""), fmt_size(size), when, kind])
        #: The file's folder and its index there, or for a folder, itself and -1.
        self.dir, self.index = d, index
        self.size, self.mtime, self.is_folder = size, mtime, is_folder
        self.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setToolTip(0, d.path() if is_folder else join(d.path(), [name]))

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        if not isinstance(other, _EntryRow):
            return super().__lt__(other)
        column = self.treeWidget().sortColumn() if self.treeWidget() else 1
        if column == 1:
            return self.size < other.size
        if column == 2:
            return self.mtime < other.mtime
        return self.text(column).lower() < other.text(column).lower()


class FolderTab(QWidget):
    """Everything directly in the panel's folder, like a Finder window: the small files too."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.entries = QTreeWidget()
        self.entries.setHeaderLabels(["Name", "Size", "Modified", "Kind"])
        self.entries.setRootIsDecorated(False)
        self.entries.setUniformRowHeights(True)
        self.entries.setAlternatingRowColors(True)
        self.entries.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.entries.setSortingEnabled(True)
        self.entries.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        self.entries.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header = self.entries.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in ((0, 220), (1, 75), (2, 95)):
            header.resizeSection(column, width)
        self.summary = QLabel()
        self.summary.setStyleSheet("color: gray")
        self.summary.setWordWrap(True)
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 6, 6, 6)
        box.addWidget(self.entries, 1)
        box.addWidget(self.summary)

    def fill(self, scope: Dir, logical: bool, ignore: Ignore, where: str) -> None:
        """List what's directly in ``scope`` (named ``where``), leaving out what's ignored."""
        rows: list[QTreeWidgetItem] = []
        for c in scope.dirs:
            if not ignore.hides_dir(c):
                size = c.logical_size if logical else c.size
                rows.append(_EntryRow(c.shown_name, c, -1, size, c.mtime, "Folder", True))
        sizes = scope.logical if logical else scope.sizes
        for i, name in enumerate(scope.file_names()):
            if not ignore.hides_name(name):
                kind = kinds.NAMES[kinds.extension_kind(name)]
                rows.append(_EntryRow(name, scope, i, sizes[i], scope.mtimes[i], kind, False))
        self.entries.setSortingEnabled(False)
        self.entries.clear()
        self.entries.addTopLevelItems(rows)
        self.entries.setSortingEnabled(True)
        folders = sum(1 for r in rows if isinstance(r, _EntryRow) and r.is_folder)
        self.summary.setText(
            f"{fmt_count(folders, 'folder')} and {fmt_count(len(rows) - folders, 'file')} directly "
            f"in {where}. Double-click a folder to open it."
        )

    def chosen(self) -> _EntryRow | None:
        """Return the file or folder in the selected row, if any."""
        row = self.entries.currentItem()
        return row if isinstance(row, _EntryRow) and row.isSelected() else None


class SearchTab(QWidget):
    """The matches of the search typed above the map, as a list, largest first."""

    #: Where to look, as for find.Finder.mode, in the order of the "Look in" menu.
    MODES = (
        ("Everywhere", "everywhere"),
        ("In the folder shown", "below"),
        ("Only directly in the folder shown", "here"),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.look_in = QComboBox()
        for label, mode in self.MODES:
            self.look_in.addItem(label, mode)
        self.matches = QTreeWidget()
        self.matches.setHeaderLabels(["Name", "Size", "Modified", "Folder"])
        self.matches.setRootIsDecorated(False)
        self.matches.setUniformRowHeights(True)
        self.matches.setAlternatingRowColors(True)
        self.matches.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.matches.setSortingEnabled(True)
        self.matches.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        self.matches.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header = self.matches.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in ((0, 210), (1, 75), (2, 95)):
            header.resizeSection(column, width)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        look = QHBoxLayout()
        look.addWidget(QLabel("Look in:"))
        look.addWidget(self.look_in, 1)
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 6, 6, 6)
        box.addLayout(look)
        box.addWidget(self.summary)
        box.addWidget(self.matches, 1)

    def fill(self, found: Matches | None, where: str, logical: bool) -> None:
        """List the matches of a search in ``where`` (None: no search)."""
        self.matches.setSortingEnabled(False)
        self.matches.clear()
        if found is None:
            self.summary.setText(
                "Type in the search field above the map (⌘F) to list matches here."
            )
            self.matches.setSortingEnabled(True)
            return
        rows = []
        for hit in found.hits:
            d = hit.dir
            if hit.is_folder:
                size = d.logical_size if logical else d.size
                rows.append(_EntryRow(d.shown_name, d, -1, size, d.mtime, "Folder", True))
            else:
                name = hit.name()
                kind = kinds.NAMES[kinds.extension_kind(name)]
                size = (d.logical if logical else d.sizes)[hit.index]
                rows.append(_EntryRow(name, d, hit.index, size, d.mtimes[hit.index], kind, False))
            rows[-1].setText(3, hit.folder.path())
        self.matches.addTopLevelItems(rows)
        self.matches.setSortingEnabled(True)
        if not found.count:
            text = f"Nothing {where} is named like “{html.escape(found.query)}”."
        else:
            shown = (
                f" The {len(found.hits):,} largest are listed."
                if found.count > len(found.hits)
                else ""
            )
            text = (
                f"<b>{fmt_count(found.count, 'match', 'matches')}</b> for "
                f"“{html.escape(found.query)}” {where}, {fmt_size(found.size)}.{shown}"
            )
        self.summary.setText(text)

    def chosen(self) -> _EntryRow | None:
        """Return the match in the selected row, if any."""
        row = self.matches.currentItem()
        return row if isinstance(row, _EntryRow) and row.isSelected() else None


class LargestTab(QWidget):
    """The largest files in the panel's folder."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.min_size = QComboBox()
        for label, size in SIZES:
            self.min_size.addItem(f"At least {label}" if size else label, size)
        self.min_size.setCurrentIndex(DEFAULT_SIZE)
        self.age = QComboBox()
        for label, years in AGES:
            self.age.addItem(label, years)
        self.files = QTreeWidget()
        self.files.setHeaderLabels(["Name", "Size", "Modified", "Folder"])
        self.files.setRootIsDecorated(False)
        self.files.setUniformRowHeights(True)
        self.files.setAlternatingRowColors(True)
        self.files.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.files.setSortingEnabled(True)
        self.files.sortByColumn(SIZE, Qt.SortOrder.DescendingOrder)
        self.files.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        # Every column can be dragged wider or narrower; Folder, the last, takes what's left.
        header = self.files.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setMinimumSectionSize(40)
        for column, width in ((NAME, 210), (SIZE, 70), (MODIFIED, 95)):
            header.resizeSection(column, width)
        self.summary = QLabel()
        self.summary.setStyleSheet("color: gray")
        self.summary.setWordWrap(True)
        filters = QHBoxLayout()
        filters.addWidget(self.min_size)
        filters.addWidget(self.age)
        filters.addStretch(1)
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 6, 6, 6)
        box.addLayout(filters)
        box.addWidget(self.files, 1)
        box.addWidget(self.summary)

    def fill(self, tree: Tree, scope: Dir, logical: bool, ignore: Ignore, root_label: str) -> None:
        """List the largest files in ``scope`` that pass the filters.

        ``root_label`` names the scan's root in the summary, such as "Macintosh HD" for /.
        """
        years = self.age.currentData()
        found = largest_files(
            scope,
            min_size=self.min_size.currentData(),
            modified_before=time.time() - years * YEAR if years else None,
            logical=logical,
            ignore=ignore,
        )
        base = len(scope.parts())
        self.files.setSortingEnabled(False)
        self.files.clear()
        self.files.addTopLevelItems(
            [_Row(ref, "/".join(ref.dir.parts()[base:])) for ref in found.files]
        )
        self.files.setSortingEnabled(True)
        where = scope.path() if scope.parent else root_label or tree.root.name
        if not found.count:
            self.summary.setText(f"No files in {where} pass these filters.")
        elif found.count > len(found.files):
            self.summary.setText(
                f"The {len(found.files):,} largest of {fmt_count(found.count, 'file')} "
                f"({fmt_size(found.size)}) in {where}."
            )
        else:
            self.summary.setText(
                f"{fmt_count(found.count, 'file')} ({fmt_size(found.size)}) in {where}."
            )

    def chosen(self) -> FileRef | None:
        """Return the file in the selected row, if any."""
        row = self.files.currentItem()
        return row.ref if isinstance(row, _Row) and row.isSelected() else None


class KindsTab(QWidget):
    """How much of each kind of file the panel's folder holds."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kinds = QTreeWidget()
        self.kinds.setHeaderLabels(["Kind", "Size", "Share"])
        self.kinds.setRootIsDecorated(False)
        self.kinds.setUniformRowHeights(True)
        self.kinds.setIconSize(QSize(14, 14))
        header = self.kinds.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.resizeSection(1, 80)
        header.resizeSection(2, 60)
        self.summary = QLabel()
        self.summary.setStyleSheet("color: gray")
        self.summary.setWordWrap(True)
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 6, 6, 6)
        box.addWidget(self.kinds, 1)
        box.addWidget(self.summary)

    def fill(self, totals: Totals | None, where: str) -> None:
        """Show ``totals`` for the folder named ``where`` (None: still being worked out)."""
        chosen = self.chosen()
        self.kinds.blockSignals(True)
        self.kinds.clear()
        if totals is None:
            self.summary.setText("Working out the kinds of file…")
            self.kinds.blockSignals(False)
            return
        whole = totals.total or 1
        for k in sorted(range(kinds.COUNT), key=lambda k: -totals.sizes[k]):
            size = totals.sizes[k]
            if not size:
                continue
            row = QTreeWidgetItem([kinds.NAMES[k], fmt_size(size), f"{size * 100 / whole:.0f}%"])
            row.setData(0, Qt.ItemDataRole.UserRole, k)
            row.setIcon(0, _swatch(k))
            for column in (1, 2):
                row.setTextAlignment(
                    column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
            self.kinds.addTopLevelItem(row)
            if k == chosen:
                row.setSelected(True)
        self.kinds.blockSignals(False)
        self.summary.setText(
            f"{fmt_size(totals.total)} in {where}. Click a kind to light it up on the map."
        )

    def chosen(self) -> int | None:
        """Return the kind in the selected row, if any."""
        rows = self.kinds.selectedItems()
        return rows[0].data(0, Qt.ItemDataRole.UserRole) if rows else None


def _signed(change: int) -> str:
    return ("+" if change > 0 else "−" if change < 0 else "") + fmt_size(abs(change))


class _ChangeRow(QTreeWidgetItem):
    """A change in the list, sorting by size of change, and by the sizes, as numbers."""

    def __init__(self, entry: changes.Entry, folder: str) -> None:
        name = entry.path.rsplit("/", 1)[-1] or entry.path
        now = "—" if entry.how == changes.REMOVED else fmt_size(entry.now)
        then = "—" if entry.how == changes.NEW else fmt_size(entry.then)
        label = {changes.NEW: "new", changes.REMOVED: "gone"}.get(entry.how, "")
        change = _signed(entry.change) + (f" ({label})" if label else "")
        super().__init__(
            [change, name + ("/" if entry.is_folder else ""), now, then, folder or "—"]
        )
        self.entry = entry
        color = colours.CHANGE_BASES.get("grew" if entry.change > 0 else "shrank")
        if color is not None:
            self.setForeground(0, color)
        for column in (0, 2, 3):
            self.setTextAlignment(
                column, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
        self.setToolTip(1, entry.path)

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        if not isinstance(other, _ChangeRow):
            return super().__lt__(other)
        column = self.treeWidget().sortColumn() if self.treeWidget() else 0
        key = {
            0: lambda r: abs(r.entry.change),
            2: lambda r: r.entry.now,
            3: lambda r: r.entry.then,
        }.get(column)
        if key is not None:
            return key(self) < key(other)
        return self.text(column).lower() < other.text(column).lower()


class ChangesTab(QWidget):
    """What changed in the panel's folder since an earlier scan."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.earlier = QComboBox()
        self.earlier.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.changes = QTreeWidget()
        self.changes.setHeaderLabels(["Change", "Name", "Now", "Then", "Folder"])
        self.changes.setRootIsDecorated(False)
        self.changes.setUniformRowHeights(True)
        self.changes.setAlternatingRowColors(True)
        self.changes.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.changes.setSortingEnabled(True)
        self.changes.sortByColumn(0, Qt.SortOrder.DescendingOrder)
        self.changes.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header = self.changes.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in ((0, 110), (1, 170), (2, 70), (3, 70)):
            header.resizeSection(column, width)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        compare = QHBoxLayout()
        compare.addWidget(QLabel("Compare with:"))
        compare.addWidget(self.earlier, 1)
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 6, 6, 6)
        box.addLayout(compare)
        box.addWidget(self.summary)
        box.addWidget(self.changes, 1)

    def fill(
        self, comparison: changes.Comparison | None, scope: Dir, where: str, since: str
    ) -> None:
        """Show what changed in ``scope`` (named ``where``) since the scan of ``since``."""
        self.changes.setSortingEnabled(False)
        self.changes.clear()
        if comparison is None:
            self.summary.setText(
                "Choose an earlier scan above to see what's changed since."
                if self.earlier.count() > 1
                else "No earlier scans of this yet. DiskMap keeps the one a rescan replaces, "
                "so after your next rescan you can compare with this one."
            )
            self.changes.setSortingEnabled(True)
            return
        if not comparison.done:
            self.summary.setText(f"Comparing with the scan of {since}…")
            self.changes.setSortingEnabled(True)
            return
        change = comparison.change_in(scope)
        if change is None:
            self.summary.setText(f"{where} couldn't be read in one of the scans.")
        elif change == 0:
            self.summary.setText(f"Since {since}: no change in {where}.")
        else:
            more = "more" if change > 0 else "less"
            self.summary.setText(
                f"Since {since}: <b>{fmt_size(abs(change))} {more}</b> used in {html.escape(where)}."
            )
        base = len(scope.parts())
        rows = []
        for e in comparison.entries:
            if caches.within(e.dir, scope):
                rows.append(_ChangeRow(e, "/".join(e.dir.parts()[base:])))
        self.changes.addTopLevelItems(rows)
        self.changes.setSortingEnabled(True)

    def chosen(self) -> changes.Entry | None:
        """Return the change in the selected row, if any."""
        row = self.changes.currentItem()
        return row.entry if isinstance(row, _ChangeRow) and row.isSelected() else None


class _CopyRow(QTreeWidgetItem):
    """One copy in a group of duplicates, found in the tree as it is now."""

    def __init__(self, copy: duplicates.Copy, d: Dir, index: int, package: Dir | None) -> None:
        when = time.strftime("%-d %b %Y", time.localtime(copy.mtime)) if copy.mtime > 0 else "—"
        super().__init__([copy.name, fmt_size(copy.alloc), when, copy.folder])
        self.copy, self.dir, self.index = copy, d, index
        self.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setToolTip(0, copy.path)
        self.setToolTip(3, copy.folder)
        if package is not None:
            # Removing a file from inside an app or a library could damage it.
            for column in range(4):
                self.setForeground(column, QColor("gray"))
            self.setToolTip(
                0, f"{copy.path}\nInside {package.name}: remove it from there, not here."
            )


class DuplicatesTab(QWidget):
    """Groups of identical files found in a folder, largest extra space first."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.summary = QLabel(
            "Choose Item ▸ Find Duplicates to look for files with the same contents."
        )
        self.summary.setWordWrap(True)
        self.groups = QTreeWidget()
        self.groups.setHeaderLabels(["Name", "Size", "Modified", "Folder"])
        self.groups.setUniformRowHeights(True)
        self.groups.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.groups.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        #: Each group's rows, by its heading row's id().
        self._heads: dict[int, list[_CopyRow]] = {}
        header = self.groups.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in ((0, 230), (1, 70), (2, 95)):
            header.resizeSection(column, width)
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 6, 6, 6)
        box.addWidget(self.summary)
        box.addWidget(self.groups, 1)

    def fill(self, found: duplicates.Duplicates | None, tree: Tree) -> None:
        """Show ``found``, leaving out copies no longer in ``tree`` (moved to the Trash)."""
        self.groups.clear()
        if found is None:
            return
        self._heads = {}
        groups = []
        for group in found.groups:
            rows = [r for c in group.copies if (r := _copy_row(c, tree)) is not None]
            # The space the copies take now: a copy moved to the Trash is gone, and one replaced
            # with a clone takes none of its own, so a group with nothing left to gain goes.
            taken = [r.dir.sizes[r.index] for r in rows]
            spare = sum(taken) - max(taken, default=0)
            if len(rows) > 1 and spare > 0:
                groups.append((group, rows, spare))
        extra = 0
        for group, rows, spare in groups:
            extra += spare
            head = QTreeWidgetItem(
                [f"{len(rows)} copies of {rows[0].text(0)}", fmt_size(spare), "", ""]
            )
            head.setToolTip(0, f"{len(rows)} identical files of {fmt_size(group.size)}")
            head.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            font = head.font(0)
            font.setBold(True)
            head.setFont(0, font)
            head.addChildren(rows)
            self.groups.addTopLevelItem(head)
            self._heads[id(head)] = rows
        self.groups.expandAll()
        where = found.scope
        if found.cancelled:
            self.summary.setText(
                f"Stopped before finishing; these are the duplicates found in {where} so far."
            )
        elif not groups:
            self.summary.setText(
                f"No duplicates of {fmt_size(duplicates.MIN_SIZE)} or more in {where}."
            )
        else:
            unread = f" {found.unreadable:,} files couldn't be read." if found.unreadable else ""
            self.summary.setText(
                f"<b>{fmt_count(len(groups), 'group')}</b> of identical files in "
                f"{html.escape(where)}. The extra copies take <b>{fmt_size(extra)}</b>; Size is "
                f"what removing all but one would free.{unread}"
            )

    def chosen(self) -> _CopyRow | None:
        """Return the copy in the selected row, if any."""
        row = self.groups.currentItem()
        return row if isinstance(row, _CopyRow) and row.isSelected() else None

    def copies_of(self, row: QTreeWidgetItem) -> list[duplicates.Copy]:
        """Return the copies in the group ``row`` heads or belongs to."""
        head = row.parent() or row
        return [r.copy for r in self._heads.get(id(head), [])]


def _copy_row(c: duplicates.Copy, tree: Tree) -> _CopyRow | None:
    """Find copy ``c`` in the tree as it is now; None if it's gone (moved to the Trash)."""
    d = tree.find(c.folder)
    if d is None:
        return None
    names = d.file_names()
    if c.name not in names:
        return None
    return _CopyRow(c, d, names.index(c.name), package_of(d))


class _CacheRow(QTreeWidgetItem):
    """One cache, with a box to tick."""

    def __init__(self, cache: caches.Cache, folder: str) -> None:
        when = time.strftime("%-d %b %Y", time.localtime(cache.mtime)) if cache.mtime > 0 else "—"
        d = cache.dir
        super().__init__([cache.label, fmt_size(cache.size), when, folder or "—"])
        self.cache, self.path = cache, d.path()
        self.setFlags(self.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        self.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setToolTip(0, f"{cache.rule.what}: {self.path}")
        self.setToolTip(3, self.path)


class CachesTab(QWidget):
    """Caches and build folders in the panel's folder, grouped by tool, to tick and clean."""

    #: Move these to the Trash (a list of caches).
    cleanRequested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.groups = QTreeWidget()
        self.groups.setHeaderLabels(["Name", "Size", "Last Changed", "In"])
        self.groups.setUniformRowHeights(True)
        self.groups.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.groups.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.groups.itemChanged.connect(self._ticks_changed)
        header = self.groups.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in ((0, 230), (1, 70), (2, 95)):
            header.resizeSection(column, width)
        self.button = QPushButton()
        self.button.clicked.connect(lambda: self.cleanRequested.emit(self.ticked()))
        self._busy = False
        self._rows: list[_CacheRow] = []
        #: The paths ticked, in other folders too, so looking inside one row keeps the rest.
        self._kept: set[str] = set()
        #: The groups folded away, kept that way when the list is made again.
        self._folded: set[str] = set()
        self.groups.itemCollapsed.connect(lambda i: self._folded.add(i.data(0, _GROUP)))
        self.groups.itemExpanded.connect(lambda i: self._folded.discard(i.data(0, _GROUP)))
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 6, 6, 6)
        box.addWidget(self.summary)
        box.addWidget(self.groups, 1)
        box.addWidget(self.button)
        self._show_ticked()

    def fill(self, found: list[caches.Cache], scope: Dir, where: str) -> None:
        """List the caches ``found`` in ``scope`` (named ``where``), keeping the ticks."""
        self._remember_ticks()
        base = len(scope.parts())
        self.groups.blockSignals(True)
        self.groups.clear()
        self._rows = []
        for key, (name, how) in caches.GROUPS.items():
            members = [c for c in found if c.group == key]
            if not members:
                continue
            head = QTreeWidgetItem([f"{name} ({len(members):,})", fmt_size(caches.total(members))])
            head.setData(0, _GROUP, key)
            head.setToolTip(0, how)
            head.setFlags(
                head.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate
            )
            head.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            font = head.font(0)
            font.setBold(True)
            head.setFont(0, font)
            for c in members:
                row = _CacheRow(c, "/".join(c.dir.parts()[base:-1]))
                on = row.path in self._kept
                row.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                head.addChild(row)
                self._rows.append(row)
            self.groups.addTopLevelItem(head)
            head.setExpanded(key not in self._folded)
        self.groups.blockSignals(False)
        if found:
            self.summary.setText(
                f"<b>{fmt_size(caches.total(found))}</b> in {html.escape(where)} that tools can "
                "make again. Tick what to clean; worktrees with work in them are left alone."
            )
        else:
            self.summary.setText(
                f"No caches of {fmt_size(caches.MIN_SIZE)} or more in {html.escape(where)}."
            )
        self._show_ticked()

    def ticked(self) -> list[caches.Cache]:
        """Return the caches ticked, of those listed: never one that's out of sight."""
        return [r.cache for r in self._rows if r.checkState(0) == Qt.CheckState.Checked]

    def _remember_ticks(self) -> None:
        self._kept -= {r.path for r in self._rows}
        self._kept |= {r.path for r in self._rows if r.checkState(0) == Qt.CheckState.Checked}

    def set_busy(self, busy: bool) -> None:
        """Turn the button off while a job runs."""
        if busy != self._busy:
            self._busy = busy
            self._show_ticked()

    def chosen(self) -> _CacheRow | None:
        """Return the cache in the selected row, if any."""
        row = self.groups.currentItem()
        return row if isinstance(row, _CacheRow) and row.isSelected() else None

    def _ticks_changed(self, row: QTreeWidgetItem, column: int) -> None:
        # A group's box changes too, once, after those of its rows.
        if column == 0 and row.parent() is None:
            self._show_ticked()

    def _show_ticked(self) -> None:
        ticked = self.ticked()
        self.button.setEnabled(bool(ticked) and not self._busy)
        self.button.setText(
            f"Move {fmt_count(len(ticked), 'Folder')} to Trash… ({fmt_size(caches.total(ticked))})"
            if ticked
            else "Move to Trash…"
        )


class _HeldRow(_EntryRow):
    """An item in the basket."""

    def __init__(self, item: Held, logical: bool) -> None:
        folder = item.dir.parent if item.is_folder and item.dir.parent else item.dir
        size = item.size(logical)
        name = item.dir.shown_name if item.is_folder else item.name
        super().__init__(
            name, item.dir, item.index, size, item.mtime, folder.path(), item.is_folder
        )
        self.path = item.path
        self.setToolTip(3, folder.path())


class BasketTab(QWidget):
    """What's been collected to move to the Trash together, from anywhere in the scan."""

    #: Move everything in the basket to the Trash.
    moveRequested = Signal()
    #: Take an item out of the basket (its path), or everything (None).
    takeOutRequested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.items = QTreeWidget()
        self.items.setHeaderLabels(["Name", "Size", "Modified", "Folder"])
        self.items.setRootIsDecorated(False)
        self.items.setUniformRowHeights(True)
        self.items.setAlternatingRowColors(True)
        self.items.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.items.setSortingEnabled(True)
        self.items.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        self.items.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.items.itemSelectionChanged.connect(self.update_buttons)
        header = self.items.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in ((0, 210), (1, 75), (2, 95)):
            header.resizeSection(column, width)
        self.take_out = QPushButton("Take Out")
        self.take_out.setToolTip("Take the selected item out of the basket. It stays on the disk.")
        self.take_out.clicked.connect(self.take_out_chosen)
        self.take_all = QPushButton("Take Everything Out")
        self.take_all.setToolTip("Start again with an empty basket. Everything stays on the disk.")
        self.take_all.clicked.connect(lambda: self.takeOutRequested.emit(None))
        self.move_button = QPushButton()
        self.move_button.clicked.connect(self.moveRequested)
        self._busy = False
        self._size = 0
        row = QHBoxLayout()
        row.addWidget(self.take_out)
        row.addWidget(self.take_all)
        row.addStretch(1)
        box = QVBoxLayout(self)
        box.setContentsMargins(6, 6, 6, 6)
        box.addWidget(self.summary)
        box.addWidget(self.items, 1)
        box.addLayout(row)
        box.addWidget(self.move_button)
        self.fill([], False)

    def fill(self, held: list[Held], logical: bool) -> None:
        """List what's in the basket."""
        self.items.setSortingEnabled(False)
        self.items.clear()
        self.items.addTopLevelItems([_HeldRow(i, logical) for i in held])
        self.items.setSortingEnabled(True)
        self._size = sum(i.size(logical) for i in held)
        self.summary.setText(
            f"<b>{fmt_count(len(held), 'item')}, {fmt_size(self._size)}.</b> Everything stays "
            "where it is until you move it to the Trash."
            if held
            else "The basket is empty. Right-click something on the map or in a list and choose "
            "<b>Add to Basket</b> (⌘B), then move it all to the Trash from here."
        )
        self.update_buttons()

    def set_busy(self, busy: bool) -> None:
        """Turn the buttons off while a job runs."""
        if busy != self._busy:
            self._busy = busy
            self.update_buttons()

    def chosen(self) -> _HeldRow | None:
        """Return the item in the selected row, if any."""
        row = self.items.currentItem()
        return row if isinstance(row, _HeldRow) and row.isSelected() else None

    def take_out_chosen(self) -> None:
        """Take the selected item out of the basket."""
        row = self.chosen()
        if row is not None:
            self.takeOutRequested.emit(row.path)

    def update_buttons(self) -> None:
        """Name the buttons, and turn them on or off."""
        count = self.items.topLevelItemCount()
        self.take_out.setEnabled(self.chosen() is not None and not self._busy)
        self.take_all.setEnabled(count > 0 and not self._busy)
        self.move_button.setEnabled(count > 0 and not self._busy)
        self.move_button.setText(
            f"Move {fmt_count(count, 'Item')} to Trash… ({fmt_size(self._size)})"
            if count
            else "Move to Trash…"
        )


#: Where a group's row in the Caches tab keeps its key.
_GROUP = Qt.ItemDataRole.UserRole


def _spot(entry: changes.Entry) -> tuple[Dir, int]:
    """Return what to point out on the map for a change (its folder, if it's gone)."""
    return entry.dir, entry.index


@cache
def _swatch(kind: int) -> QIcon:
    pm = QPixmap(28, 28)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setPen(colours.kind_edge(kind))
    p.setBrush(colours.kind_shade(kind))
    p.drawRoundedRect(QRectF(1, 1, 12, 12), 3, 3)
    p.end()
    return QIcon(pm)


class ListPanel(QWidget):
    """Tabs of lists beside the map, for one folder of the scan."""

    #: A row was chosen: the file's folder and its index there.
    fileChosen = Signal(object, int)
    #: The mouse moved onto a row (its file's folder and index), or off the rows (None, -1).
    fileHovered = Signal(object, int)
    #: A row was double-clicked.
    fileOpened = Signal(object, int)
    #: A row was right-clicked: the file's folder, its index, and where to put a menu.
    contextRequested = Signal(object, int, QPoint)
    #: A kind was chosen in the Kinds tab (its number), or none was (-1).
    kindChosen = Signal(int)
    #: The Kinds tab was shown and needs the kinds worked out.
    kindsWanted = Signal()
    #: An earlier scan was chosen to compare with (its path), or none was (None).
    compareRequested = Signal(object)
    #: The delete key was pressed on a chosen row in This Folder, Search, Largest or Duplicates.
    trashRequested = Signal()
    #: "Look in" was changed in the Search tab (find.Finder's mode).
    searchModeChanged = Signal(str)
    #: Replace copies with clones: the group's copies, and the one to keep (None: DiskMap picks).
    clonesRequested = Signal(object, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.tree: Tree | None = None
        self.logical = False
        self.ignore: Ignore = NOTHING
        #: Names the scan's root, such as "Macintosh HD" for /.
        self.root_label = ""
        #: The folder listed, by path, so it's found again when the tree is changed or replaced.
        self.scope_path = ""
        self._stale = True
        #: Each folder's totals by kind, once worked out for the tree.
        self.kind_index: KindIndex | None = None
        self.largest = LargestTab()
        self.kinds = KindsTab()
        self.folder = FolderTab()
        self.searching = SearchTab()
        #: The search typed above the map, and where it looked, for the Search tab.
        self.search_found: Matches | None = None
        self.search_where = ""
        self.changes = ChangesTab()
        self.duplicates = DuplicatesTab()
        self.caches = CachesTab()
        self.basket = BasketTab()
        #: The caches in the whole scan, once found.
        self._caches: list[caches.Cache] | None = None
        #: What the last search for duplicates found.
        self.found: duplicates.Duplicates | None = None
        #: The comparison with an earlier scan, and that scan's date, while comparing.
        self.comparison: changes.Comparison | None = None
        self.since = ""
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.folder, "This Folder")
        self.tabs.addTab(self.searching, "Search")
        self.tabs.addTab(self.largest, "Largest")
        self.tabs.addTab(self.kinds, "Kinds")
        self.tabs.addTab(self.changes, "Changes")
        self.tabs.addTab(self.duplicates, "Duplicates")
        self.tabs.addTab(self.caches, "Caches")
        self.tabs.addTab(self.basket, "Basket")
        self.searching.look_in.currentIndexChanged.connect(
            lambda i: self.searchModeChanged.emit(self.searching.look_in.itemData(i))
        )
        hits = self.searching.matches
        hits.itemSelectionChanged.connect(self._hit_chosen)
        hits.setMouseTracking(True)
        hits.itemEntered.connect(
            lambda row, _c: (
                self.fileHovered.emit(row.dir, row.index) if isinstance(row, _EntryRow) else None
            )
        )
        hits.itemDoubleClicked.connect(
            lambda row, _c: (
                self.fileOpened.emit(row.dir, row.index) if isinstance(row, _EntryRow) else None
            )
        )
        hits.customContextMenuRequested.connect(self._hit_context)
        hits.viewport().installEventFilter(self)
        hits.installEventFilter(self)  # the delete key
        entries = self.folder.entries
        entries.itemSelectionChanged.connect(self._entry_chosen)
        entries.setMouseTracking(True)
        entries.itemEntered.connect(
            lambda row, _c: (
                self.fileHovered.emit(row.dir, row.index) if isinstance(row, _EntryRow) else None
            )
        )
        entries.itemDoubleClicked.connect(
            lambda row, _c: (
                self.fileOpened.emit(row.dir, row.index) if isinstance(row, _EntryRow) else None
            )
        )
        entries.customContextMenuRequested.connect(self._entry_context)
        entries.viewport().installEventFilter(self)
        entries.installEventFilter(self)  # the delete key
        copies = self.duplicates.groups
        copies.itemSelectionChanged.connect(self._copy_chosen)
        copies.setMouseTracking(True)
        copies.itemEntered.connect(
            lambda row, _c: (
                self.fileHovered.emit(row.dir, row.index) if isinstance(row, _CopyRow) else None
            )
        )
        copies.itemDoubleClicked.connect(
            lambda row, _c: (
                self.fileOpened.emit(row.dir, row.index) if isinstance(row, _CopyRow) else None
            )
        )
        copies.customContextMenuRequested.connect(self._copy_context)
        copies.viewport().installEventFilter(self)
        copies.installEventFilter(self)  # the delete key
        cleanable = self.caches.groups
        cleanable.itemSelectionChanged.connect(self._cache_chosen)
        cleanable.setMouseTracking(True)
        cleanable.itemEntered.connect(
            lambda row, _c: (
                self.fileHovered.emit(row.cache.dir, -1) if isinstance(row, _CacheRow) else None
            )
        )
        cleanable.itemDoubleClicked.connect(
            lambda row, _c: (
                self.fileOpened.emit(row.cache.dir, -1) if isinstance(row, _CacheRow) else None
            )
        )
        cleanable.customContextMenuRequested.connect(self._cache_context)
        cleanable.viewport().installEventFilter(self)
        held = self.basket.items
        held.itemSelectionChanged.connect(self._held_chosen)
        held.setMouseTracking(True)
        held.itemEntered.connect(
            lambda row, _c: (
                self.fileHovered.emit(row.dir, row.index) if isinstance(row, _HeldRow) else None
            )
        )
        held.itemDoubleClicked.connect(
            lambda row, _c: (
                self.fileOpened.emit(row.dir, row.index) if isinstance(row, _HeldRow) else None
            )
        )
        held.customContextMenuRequested.connect(self._held_context)
        held.viewport().installEventFilter(self)
        held.installEventFilter(self)  # the delete key
        self.changes.earlier.activated.connect(
            lambda i: self.compareRequested.emit(self.changes.earlier.itemData(i))
        )
        rows = self.changes.changes
        rows.itemSelectionChanged.connect(self._change_chosen)
        rows.setMouseTracking(True)
        rows.itemEntered.connect(
            lambda row, _c: (
                self.fileHovered.emit(*_spot(row.entry)) if isinstance(row, _ChangeRow) else None
            )
        )
        rows.itemDoubleClicked.connect(
            lambda row, _c: (
                self.fileOpened.emit(*_spot(row.entry)) if isinstance(row, _ChangeRow) else None
            )
        )
        rows.customContextMenuRequested.connect(self._change_context)
        rows.viewport().installEventFilter(self)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.kinds.kinds.itemSelectionChanged.connect(
            lambda: self.kindChosen.emit(self._chosen_kind())
        )
        self.setMinimumWidth(360)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.tabs)
        self.largest.min_size.currentIndexChanged.connect(self.refresh)
        self.largest.age.currentIndexChanged.connect(self.refresh)
        files = self.largest.files
        files.itemSelectionChanged.connect(self._chosen)
        files.customContextMenuRequested.connect(self._context)
        files.setMouseTracking(True)
        files.itemEntered.connect(self._entered)
        files.itemDoubleClicked.connect(self._opened)
        files.viewport().installEventFilter(self)
        files.installEventFilter(self)  # the delete key

    @property
    def scope(self) -> Dir | None:
        """Return the folder listed."""
        if self.tree is None:
            return None
        return self.tree.find(self.scope_path) or self.tree.root

    def set_tree(self, tree: Tree | None, logical: bool, ignore: Ignore) -> None:
        """List from ``tree`` (new or changed), counted as the map counts it."""
        self.tree, self.logical, self.ignore = tree, logical, ignore
        self._caches = None
        if tree is not None and tree.find(self.scope_path) is None:
            self.scope_path = tree.root.path()  # a new scan, or the folder is gone
        self.refresh()

    def set_scope(self, d: Dir) -> None:
        """List folder ``d``."""
        if d.path() != self.scope_path:
            self.scope_path = d.path()
            self.refresh()

    def refresh(self) -> None:
        """List again now if the panel is showing, or when it's next shown."""
        self._stale = True
        if self.isVisible():
            self._fill()

    def showEvent(self, event: QShowEvent) -> None:
        """Catch up on changes made while hidden."""
        super().showEvent(event)
        if self._stale:
            self._fill()

    @property
    def showing_kinds(self) -> bool:
        """Return True while the Kinds tab is on screen."""
        return self.isVisible() and self.tabs.currentWidget() is self.kinds

    def set_kind_index(self, index: KindIndex | None) -> None:
        """Use ``index`` for the Kinds tab (None: it's being worked out)."""
        self.kind_index = index
        self.refresh()

    def clear_kind(self) -> None:
        """Deselect the kind, after a search took over the map's highlighting."""
        self.kinds.kinds.blockSignals(True)
        self.kinds.kinds.clearSelection()
        self.kinds.kinds.blockSignals(False)

    def _chosen_kind(self) -> int:
        k = self.kinds.chosen()
        return -1 if k is None else k

    def _tab_changed(self) -> None:
        if self.showing_kinds and (
            self.kind_index is None or self.kind_index.tree is not self.tree
        ):
            self.kindsWanted.emit()
        self.refresh()

    def _fill(self) -> None:
        self._stale = False
        scope = self.scope
        if self.tree is None or scope is None:
            self.largest.files.clear()
            self.largest.summary.setText("")
            self.kinds.kinds.clear()
            self.kinds.summary.setText("")
            return
        where = scope.path() if scope.parent else self.root_label or scope.name
        if self.tabs.currentWidget() is self.folder:
            self.folder.fill(scope, self.logical, self.ignore, where)
        elif self.tabs.currentWidget() is self.searching:
            self.searching.fill(self.search_found, self.search_where, self.logical)
        elif self.tabs.currentWidget() is self.largest:
            self.largest.fill(self.tree, scope, self.logical, self.ignore, self.root_label)
        elif self.tabs.currentWidget() is self.changes:
            self.changes.fill(self.comparison, scope, where, self.since)
        elif self.tabs.currentWidget() is self.duplicates:
            self.duplicates.fill(self.found, self.tree)
        elif self.tabs.currentWidget() is self.caches:
            if self._caches is None:
                self._caches = caches.find_caches(self.tree, self.ignore)
            inside = [c for c in self._caches if caches.within(c.dir, scope)]
            self.caches.fill(inside, scope, where)
        elif self.tabs.currentWidget() is self.kinds:
            index = self.kind_index
            usable = index is not None and index.done and index.has(scope)
            self.kinds.fill(index.totals(scope) if usable and index else None, where)

    def clear_choice(self) -> None:
        """Deselect the rows, after something else was selected on the map."""
        for rows in (
            self.folder.entries,
            self.searching.matches,
            self.largest.files,
            self.changes.changes,
            self.duplicates.groups,
            self.caches.groups,
            self.basket.items,
        ):
            rows.blockSignals(True)
            rows.clearSelection()
            rows.blockSignals(False)
        self.basket.update_buttons()

    def set_earlier(self, scans: list[tuple[str, str]], chosen: str | None) -> None:
        """List the earlier scans to compare with, as (label, path), choosing ``chosen``."""
        combo = self.changes.earlier
        combo.clear()
        combo.addItem("Don't compare" if scans else "No earlier scans yet", None)
        for label, path in scans:
            combo.addItem(label, path)
            if path == chosen:
                combo.setCurrentIndex(combo.count() - 1)
        combo.setEnabled(bool(scans))

    def set_comparison(self, comparison: changes.Comparison | None, since: str) -> None:
        """Show what changed since the scan of ``since`` (None: not comparing)."""
        self.comparison, self.since = comparison, since
        self.refresh()

    def set_duplicates(self, found: duplicates.Duplicates | None) -> None:
        """Show what a search for duplicates found, in the Duplicates tab."""
        self.found = found
        self.refresh()

    def set_search_scope(self, mode: str) -> None:
        """Show ``mode`` in the Search tab's "Look in" menu, without searching again."""
        combo = self.searching.look_in
        combo.blockSignals(True)
        combo.setCurrentIndex(max(0, combo.findData(mode)))
        combo.blockSignals(False)

    def set_search(self, found: Matches | None, where: str) -> None:
        """Show a search's matches (None: no search), found ``where`` ("in /Users", say)."""
        self.search_found, self.search_where = found, where
        self.refresh()

    def _hit_chosen(self) -> None:
        row = self.searching.chosen()
        if row is not None:
            self.fileChosen.emit(row.dir, row.index)

    def _hit_context(self, pos: QPoint) -> None:
        rows = self.searching.matches
        row = rows.itemAt(pos)
        if isinstance(row, _EntryRow):
            rows.setCurrentItem(row)
            self.contextRequested.emit(row.dir, row.index, rows.viewport().mapToGlobal(pos))

    def _entry_chosen(self) -> None:
        row = self.folder.chosen()
        if row is not None:
            self.fileChosen.emit(row.dir, row.index)

    def _entry_context(self, pos: QPoint) -> None:
        rows = self.folder.entries
        row = rows.itemAt(pos)
        if isinstance(row, _EntryRow):
            rows.setCurrentItem(row)
            self.contextRequested.emit(row.dir, row.index, rows.viewport().mapToGlobal(pos))

    def _copy_chosen(self) -> None:
        row = self.duplicates.chosen()
        if row is not None:
            self.fileChosen.emit(row.dir, row.index)

    def _copy_context(self, pos: QPoint) -> None:
        rows = self.duplicates.groups
        row = rows.itemAt(pos)
        if isinstance(row, _CopyRow):
            rows.setCurrentItem(row)
            self.contextRequested.emit(row.dir, row.index, rows.viewport().mapToGlobal(pos))
        elif row is not None:  # a group's heading
            menu = QMenu(self)
            copies = self.duplicates.copies_of(row)
            act = menu.addAction("Replace Copies with Clones…")
            act.triggered.connect(lambda: self.clonesRequested.emit(copies, None))
            menu.exec(rows.viewport().mapToGlobal(pos))

    def chosen_copy(self) -> tuple[list[duplicates.Copy], duplicates.Copy] | None:
        """Return the group and the copy chosen in the Duplicates list, while it's showing."""
        row = self.duplicates.chosen()
        if row is None or self.tabs.currentWidget() is not self.duplicates:
            return None
        return self.duplicates.copies_of(row), row.copy

    def _cache_chosen(self) -> None:
        row = self.caches.chosen()
        if row is not None:
            self.fileChosen.emit(row.cache.dir, -1)

    def _cache_context(self, pos: QPoint) -> None:
        rows = self.caches.groups
        row = rows.itemAt(pos)
        if isinstance(row, _CacheRow):
            rows.setCurrentItem(row)
            self.contextRequested.emit(row.cache.dir, -1, rows.viewport().mapToGlobal(pos))

    def set_basket(self, held: list[Held], logical: bool) -> None:
        """Show what's in the basket, and how many items in the tab's name."""
        self.basket.fill(held, logical)
        label = f"Basket ({len(held):,})" if held else "Basket"
        self.tabs.setTabText(self.tabs.indexOf(self.basket), label)

    def _held_chosen(self) -> None:
        row = self.basket.chosen()
        if row is not None:
            self.fileChosen.emit(row.dir, row.index)

    def _held_context(self, pos: QPoint) -> None:
        rows = self.basket.items
        row = rows.itemAt(pos)
        if isinstance(row, _HeldRow):
            rows.setCurrentItem(row)
            self.contextRequested.emit(row.dir, row.index, rows.viewport().mapToGlobal(pos))

    def _change_chosen(self) -> None:
        entry = self.changes.chosen()
        if entry is not None:
            self.fileChosen.emit(*_spot(entry))

    def _change_context(self, pos: QPoint) -> None:
        rows = self.changes.changes
        row = rows.itemAt(pos)
        if isinstance(row, _ChangeRow) and row.entry.how != changes.REMOVED:
            rows.setCurrentItem(row)
            self.contextRequested.emit(*_spot(row.entry), rows.viewport().mapToGlobal(pos))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Report the mouse leaving the rows, and the delete key on a chosen file."""
        if (
            event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete)
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
        ):
            # The Mac's delete key is Backspace to Qt; fn-delete is Delete.
            if watched is self.basket.items:
                self.basket.take_out_chosen()  # out of the basket, not off the disk
                return True
            lists = {
                id(self.folder.entries): self.folder.chosen,
                id(self.searching.matches): self.searching.chosen,
                id(self.largest.files): self.largest.chosen,
                id(self.duplicates.groups): self.duplicates.chosen,
            }
            chosen = lists[id(watched)]() if id(watched) in lists else None
            if chosen is not None:
                self.trashRequested.emit()
                return True
        viewports = (
            self.folder.entries.viewport(),
            self.searching.matches.viewport(),
            self.largest.files.viewport(),
            self.changes.changes.viewport(),
            self.duplicates.groups.viewport(),
            self.caches.groups.viewport(),
            self.basket.items.viewport(),
        )
        if event.type() == QEvent.Type.Leave and watched in viewports:
            self.fileHovered.emit(None, -1)
        return super().eventFilter(watched, event)

    def _entered(self, row: QTreeWidgetItem, column: int) -> None:
        if isinstance(row, _Row):
            self.fileHovered.emit(row.ref.dir, row.ref.index)

    def _opened(self, row: QTreeWidgetItem, column: int) -> None:
        if isinstance(row, _Row):
            self.fileOpened.emit(row.ref.dir, row.ref.index)

    def _chosen(self) -> None:
        ref = self.largest.chosen()
        if ref is not None:
            self.fileChosen.emit(ref.dir, ref.index)

    def _context(self, pos: QPoint) -> None:
        row = self.largest.files.itemAt(pos)
        if isinstance(row, _Row):
            self.largest.files.setCurrentItem(row)
            ref = row.ref
            viewport = self.largest.files.viewport()
            self.contextRequested.emit(ref.dir, ref.index, viewport.mapToGlobal(pos))
