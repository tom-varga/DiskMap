"""The panel beside the map: lists that help find what to clean up.

- **Largest:** the largest files in a folder, with size and age filters.
- **Kinds:** how much of each kind of file a folder holds; choosing one lights it up on the map.
- **Changes:** what changed since an earlier scan of the same disk or folder.

A later milestone adds a tab for duplicates.

The panel lists one folder (its scope): always the one the map shows. Pointing at a row points the
file out on the map; double-clicking a row zooms the map into the file's folder.
"""

from __future__ import annotations

import html
import time
from functools import cache

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPixmap, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..layout import changes, kinds
from ..layout.ignore import NOTHING, Ignore
from ..layout.kinds import KindIndex, Totals
from ..layout.largest import FileRef, largest_files
from ..scan.tree import Dir, Tree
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
            if _within(e.dir, scope):
                rows.append(_ChangeRow(e, "/".join(e.dir.parts()[base:])))
        self.changes.addTopLevelItems(rows)
        self.changes.setSortingEnabled(True)

    def chosen(self) -> changes.Entry | None:
        """Return the change in the selected row, if any."""
        row = self.changes.currentItem()
        return row.entry if isinstance(row, _ChangeRow) and row.isSelected() else None


def _within(d: Dir, scope: Dir) -> bool:
    node: Dir | None = d
    while node is not None:
        if node is scope:
            return True
        node = node.parent
    return False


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
        self.changes = ChangesTab()
        #: The comparison with an earlier scan, and that scan's date, while comparing.
        self.comparison: changes.Comparison | None = None
        self.since = ""
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.largest, "Largest")
        self.tabs.addTab(self.kinds, "Kinds")
        self.tabs.addTab(self.changes, "Changes")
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

    @property
    def scope(self) -> Dir | None:
        """Return the folder listed."""
        if self.tree is None:
            return None
        return self.tree.find(self.scope_path) or self.tree.root

    def set_tree(self, tree: Tree | None, logical: bool, ignore: Ignore) -> None:
        """List from ``tree`` (new or changed), counted as the map counts it."""
        self.tree, self.logical, self.ignore = tree, logical, ignore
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
        if self.tabs.currentWidget() is self.largest:
            self.largest.fill(self.tree, scope, self.logical, self.ignore, self.root_label)
        elif self.tabs.currentWidget() is self.changes:
            self.changes.fill(self.comparison, scope, where, self.since)
        else:
            index = self.kind_index
            usable = index is not None and index.done and index.has(scope)
            where = scope.path() if scope.parent else self.root_label or scope.name
            self.kinds.fill(index.totals(scope) if usable and index else None, where)

    def clear_choice(self) -> None:
        """Deselect the rows, after something else was selected on the map."""
        for rows in (self.largest.files, self.changes.changes):
            rows.blockSignals(True)
            rows.clearSelection()
            rows.blockSignals(False)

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
        """Report the mouse leaving the rows."""
        viewports = (self.largest.files.viewport(), self.changes.changes.viewport())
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
