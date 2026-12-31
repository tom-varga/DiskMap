"""The home page: disks and folders to scan, recent scans, and what DiskMap is allowed to see."""

from __future__ import annotations

import html
import os
import time

from PySide6.QtCore import QFileInfo, QProcess, QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileIconProvider,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import growth
from ..growth import Growth
from ..scan import access, cloud, store, volumes
from ..units import fmt_count, fmt_size
from . import themed

_ROLE = Qt.ItemDataRole.UserRole


def when(t: float) -> str:
    """Return a scan time the way Finder shows dates: "Today 09:10", "Yesterday…", or the date."""
    then = time.localtime(t)
    now = time.localtime()
    clock = time.strftime("%H:%M", then)
    if then[:3] == now[:3]:
        return f"Today {clock}"
    if time.localtime(time.time() - 86400)[:3] == then[:3]:
        return f"Yesterday {clock}"
    return time.strftime("%-d %b %Y", then)


class LocationTile(QFrame):
    """A disk or folder to scan: its icon, name, a used/free bar, and when it was last scanned."""

    clicked = Signal(str)

    def __init__(
        self,
        path: str,
        name: str,
        detail: str,
        used: float | None,
        last_scan: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.path = path
        self.setObjectName("tile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"Scan {path}")
        self.setFixedWidth(260)
        icon = QLabel()
        icon.setPixmap(QFileIconProvider().icon(QFileInfo(path)).pixmap(QSize(40, 40)))
        title = QLabel(f"<b>{html.escape(name)}</b>")
        text = QVBoxLayout()
        text.setSpacing(3)
        text.addWidget(title)
        self.bar: QProgressBar | None = None
        if used is not None:
            self.bar = QProgressBar()
            self.bar.setRange(0, 1000)
            self.bar.setValue(round(used * 1000))
            self.bar.setTextVisible(False)
            self.bar.setFixedHeight(6)
            text.addWidget(self.bar)
        self.detail = QLabel(detail)
        self.detail.setStyleSheet("color: gray")
        text.addWidget(self.detail)
        self.last_scan = QLabel(last_scan)
        self.last_scan.setStyleSheet("color: gray")
        text.addWidget(self.last_scan)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(text, 1)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Scan this location on a click."""
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self.clicked.emit(self.path)


#: Lines shown under What Changed, for the newest scans.
GROWTH_LINES = 4


def growth_text(g: Growth, name: str) -> str:
    """Say in one line, as rich text, how much ``name`` grew or shrank."""
    since = when(g.then_at)
    since = since[0].lower() + since[1:]  # "today 09:10", not "Today 09:10"
    if not g.is_noticeable:
        return f"<b>{html.escape(name)}</b> uses about the same as {since}"
    more = "more" if g.change > 0 else "less"
    text = f"<b>{html.escape(name)}</b> uses <b>{fmt_size(abs(g.change))} {more}</b> than {since}"
    return text + (f", mostly in “{html.escape(g.where_name)}”" if g.where else "")


class GrowthLine(QFrame):
    """How much one disk or folder grew or shrank, with a button to see where."""

    def __init__(self, g: Growth, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.growth = g
        self.text = QLabel(growth_text(g, name))
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setWordWrap(True)
        self.text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.text.setToolTip(g.where)
        self.show_button = QPushButton("Show")
        self.show_button.setToolTip("Show what grew and what shrank on the map")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        row.addWidget(self.text, 1)
        row.addWidget(self.show_button)


#: The page's width at which the location tiles go into two columns: two tiles, the Recent Scans
#: list at its narrowest, and the margins and gaps between.
TWO_COLUMNS = 900


class HomePage(QWidget):
    """What DiskMap opens to."""

    #: Show a location: its saved scan if there is one, otherwise a fresh scan (a path).
    openRequested = Signal(str)
    #: Scan a location again (a path).
    rescanRequested = Signal(str)
    #: Ask for a folder to scan.
    newScanRequested = Signal()
    #: The user answered whether to check for updates every day (a bool).
    updateChecksChosen = Signal(bool)
    #: Open the page to download a newer version from.
    downloadRequested = Signal()
    #: Show on the map what changed since an earlier scan (a Growth).
    growthRequested = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        themed.set_sheet(
            self,
            "#tile { border: 1px solid palette(mid); border-radius: 8px; }"
            "#tile:hover { background: palette(midlight); }"
            "#banner, #note { border-radius: 8px; background: palette(alternate-base); }",
        )
        self.banner = QFrame()
        self.banner.setObjectName("banner")
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        # A wrapping label still asks for a wide minimum; let it wrap into what room there is.
        self.banner_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.banner_text.setMinimumWidth(200)
        self.banner_text.setTextFormat(Qt.TextFormat.RichText)
        self.fda_button = QPushButton("Turn On Full Disk Access…")
        self.fda_button.clicked.connect(access.open_full_disk_access_settings)
        banner_row = QHBoxLayout(self.banner)
        banner_row.setContentsMargins(14, 10, 14, 10)
        banner_row.addWidget(self.banner_text, 1)
        banner_row.addWidget(self.fda_button)
        self.new_scan = QPushButton("New Scan…")
        self.new_scan.setToolTip("Choose any folder to scan (⌘N)")
        self.new_scan.clicked.connect(self.newScanRequested)
        top = QHBoxLayout()
        top.addWidget(self.banner, 1)
        top.addSpacing(12)
        top.addWidget(self.new_scan, 0, Qt.AlignmentFlag.AlignTop)

        # A quiet line about updates: whether to check for them, or that there's a new version.
        self.note = QFrame()
        self.note.setObjectName("note")
        self.note_text = QLabel()
        self.note_text.setWordWrap(True)
        self.note_no = QPushButton()
        self.note_no.clicked.connect(lambda: self._answer_note(False))
        self.note_yes = QPushButton()
        self.note_yes.clicked.connect(lambda: self._answer_note(True))
        note_row = QHBoxLayout(self.note)
        note_row.setContentsMargins(14, 8, 14, 8)
        note_row.addWidget(self.note_text, 1)
        note_row.addWidget(self.note_no)
        note_row.addWidget(self.note_yes)
        self._asking = False
        self.note.hide()

        self.locations = QGridLayout()
        self.locations.setSpacing(10)
        self.locations.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.tiles: list[LocationTile] = []
        self._columns = 0
        left = QVBoxLayout()
        left.addWidget(_heading("Locations"))
        left.addLayout(self.locations)
        # What grew or shrank since earlier scans, filled in as it's worked out.
        self.growth_box = QWidget()
        self._growth_rows = QVBoxLayout(self.growth_box)
        self._growth_rows.setContentsMargins(0, 14, 0, 0)
        self._growth_rows.addWidget(_heading("What Changed"))
        self.growth_lines: list[GrowthLine] = []
        self.growth_box.hide()
        left.addWidget(self.growth_box)
        left.addStretch(1)

        self.recents = QTreeWidget()
        self.recents.setHeaderLabels(["Name", "Size", "Scanned"])
        self.recents.setRootIsDecorated(False)
        self.recents.setUniformRowHeights(True)
        self.recents.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.recents.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.recents.itemActivated.connect(lambda item, _col: self._open_recent(item))
        self.recents.itemSelectionChanged.connect(self._update_buttons)
        self.open_button = QPushButton("Open")
        self.rescan_button = QPushButton("Rescan")
        self.remove_button = QPushButton("Remove")
        self.remove_button.setToolTip("Forget this saved scan. Nothing on the disk is changed.")
        self.open_button.clicked.connect(lambda: self._open_recent(self.recents.currentItem()))
        self.rescan_button.clicked.connect(self._rescan_recent)
        self.remove_button.clicked.connect(self._remove_recent)
        buttons = QHBoxLayout()
        buttons.addWidget(self.remove_button)
        buttons.addStretch(1)
        buttons.addWidget(self.rescan_button)
        buttons.addWidget(self.open_button)
        right = QVBoxLayout()
        right.addWidget(_heading("Recent Scans"))
        right.addWidget(self.recents, 1)
        right.addLayout(buttons)
        right_box = QWidget()
        right_box.setLayout(right)
        right_box.setMinimumWidth(300)  # narrower in a narrow window
        right_box.setMaximumWidth(420)

        body = QHBoxLayout()
        body.addLayout(left, 1)
        body.addSpacing(16)
        body.addWidget(right_box)
        page = QVBoxLayout(self)
        page.setContentsMargins(20, 16, 20, 16)
        page.addLayout(top)
        page.addWidget(self.note)
        page.addSpacing(14)
        page.addLayout(body, 1)
        #: Bytes left in the user's iCloud plan, once macOS has said (None: not known).
        self._cloud_free: int | None = None
        self._quota = QProcess(self)
        self._quota.finished.connect(self._read_quota)
        #: Works out what changed for one saved scan at a time, in a process of its own.
        self._growing = QProcess(self)
        self._growing.finished.connect(self.check_growth)
        self._growing.errorOccurred.connect(self._growth_not_started)
        #: The scans it was started for, by root, time and size: each is tried once.
        self._growth_tried: set[tuple[str, float, int]] = set()
        self.refresh()

    def ask_about_updates(self) -> None:
        """Offer to check for updates every day."""
        self._asking = True
        self._show_note(
            "Check for updates once a day? DiskMap asks GitHub for the latest version number, and "
            "sends nothing about you or your files.",
            "No Thanks",
            "Check Daily",
        )

    def show_update(self, version: str) -> None:
        """Say that ``version`` can be downloaded."""
        self._asking = False
        self._show_note(f"DiskMap {version} is available.", "Not Now", "Open Download Page")

    def _show_note(self, text: str, no: str, yes: str) -> None:
        self.note_text.setText(text)
        self.note_no.setText(no)
        self.note_yes.setText(yes)
        self.note.show()

    def hide_note(self) -> None:
        """Take the line about updates away."""
        self.note.hide()

    def _answer_note(self, yes: bool) -> None:
        self.hide_note()
        if self._asking:
            self.updateChecksChosen.emit(yes)
        elif yes:
            self.downloadRequested.emit()

    def refresh(self) -> None:
        """Re-read the mounted disks, saved scans and access."""
        saved = store.list_saved()
        by_root = {s.real_root: s for s in saved}
        self._fill_locations(by_root)
        self._fill_recents(saved)
        self._show_access()
        self._show_growth(saved)

    def check_growth(self) -> None:
        """Show what's been worked out about what changed, and work out what hasn't."""
        self._show_growth(store.list_saved())

    def stop_growth(self) -> None:
        """Stop working out what changed, because the app is quitting."""
        self._growing.blockSignals(True)
        self._growing.kill()
        self._growing.waitForFinished(1000)

    def _growth_not_started(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:  # otherwise ``finished`` follows
            self.check_growth()

    def _show_growth(self, saved: list[store.Saved]) -> None:
        for line in self.growth_lines:
            self._growth_rows.removeWidget(line)
            line.deleteLater()
        self.growth_lines = []
        for s in saved:
            g = growth.load(s)
            if g is None:
                self._work_out_growth(s)
            elif len(self.growth_lines) < GROWTH_LINES:
                line = GrowthLine(g, volumes.display_name(s.real_root, s.display_root))
                line.show_button.clicked.connect(lambda _=False, g=g: self.growthRequested.emit(g))
                self.growth_lines.append(line)
                self._growth_rows.addWidget(line)
        self.growth_box.setVisible(bool(self.growth_lines))

    def _work_out_growth(self, s: store.Saved) -> None:
        key = (s.real_root, s.scanned_at, s.size)
        if (
            key in self._growth_tried
            or self._growing.state() != QProcess.ProcessState.NotRunning
            or growth.earlier_scan(s) is None
        ):
            return
        self._growth_tried.add(key)
        program, *arguments = access.growth_command(s.real_root)
        self._growing.start(program, arguments)

    def _fill_locations(self, by_root: dict[str, store.Saved]) -> None:
        for tile in self.tiles:
            tile.deleteLater()
        self.tiles = []
        entries: list[tuple[str, str, str, float | None]] = []
        try:
            vols = volumes.list_volumes()
        except OSError:
            vols = []
        for v in vols:
            in_use = v.capacity - v.available
            used = in_use / v.capacity if v.capacity else None
            detail = f"{fmt_size(v.available)} free of {fmt_size(v.capacity)}"
            entries.append((v.mount_point, v.name, detail, used))
        home = os.path.expanduser("~")
        entries.append((home, "Home folder", home, None))
        if cloud.exists():
            entries.append((cloud.FOLDER, cloud.NAME, self._cloud_detail(), None))
            self._ask_quota()
        for path, name, detail, used in entries:
            saved = by_root.get(volumes.scan_target(path)[0])
            last = f"Scanned {when(saved.scanned_at)}" if saved else "Not scanned yet"
            tile = LocationTile(path, name, detail, used, last)
            if path == cloud.FOLDER:
                tile.setToolTip(
                    "Files and app documents in iCloud Drive, downloaded or not.\n"
                    "Photos, backups and messages in iCloud aren't included: for those, see "
                    "System Settings ▸ your name ▸ iCloud."
                )
            tile.clicked.connect(self.openRequested)
            self.tiles.append(tile)
        self._columns = 0
        self._place_tiles()

    def _cloud_detail(self) -> str:
        if self._cloud_free is None:
            return "Your files and apps' documents"
        return f"{fmt_size(self._cloud_free)} free in your iCloud plan"

    def _ask_quota(self) -> None:
        """Ask macOS for the space left in the iCloud plan, without waiting for the answer."""
        if self._quota.state() == QProcess.ProcessState.NotRunning:
            program, *arguments = cloud.QUOTA_COMMAND
            self._quota.start(program, arguments)

    def _read_quota(self) -> None:
        output = bytes(self._quota.readAllStandardOutput().data()).decode("utf-8", "replace")
        free = cloud.parse_quota(output)
        if free is None:
            return
        self._cloud_free = free
        for tile in self.tiles:
            if tile.path == cloud.FOLDER:
                tile.detail.setText(self._cloud_detail())

    def _place_tiles(self) -> None:
        """Lay the tiles out in two columns, or one when the window is too narrow for two."""
        columns = 2 if self.width() >= TWO_COLUMNS else 1
        if columns == self._columns:
            return
        self._columns = columns
        for tile in self.tiles:
            self.locations.removeWidget(tile)
        for i, tile in enumerate(self.tiles):
            self.locations.addWidget(tile, i // columns, i % columns)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Change between one and two columns of tiles to suit the width."""
        super().resizeEvent(event)
        self._place_tiles()

    def _fill_recents(self, saved: list[store.Saved]) -> None:
        self.recents.clear()
        for s in saved:
            name = volumes.display_name(s.real_root, s.display_root)
            size = s.logical_size if cloud.is_cloud(s.real_root) else s.size
            item = QTreeWidgetItem([name, fmt_size(size), when(s.scanned_at)])
            item.setToolTip(0, f"{s.display_root}\n{fmt_count(s.count, 'file')}")
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setData(0, _ROLE, s)
            self.recents.addTopLevelItem(item)
        first = self.recents.topLevelItem(0)
        if first is not None:
            self.recents.setCurrentItem(first)
        self._update_buttons()

    def _show_access(self) -> None:
        fda = access.full_disk_access()
        if fda:
            text = (
                "<b>Access: Full Disk Access.</b> Scans see everything except folders only an "
                "administrator can read. To include those too, open a scan and choose "
                "File › Rescan as Administrator."
            )
        elif fda is False:
            text = (
                "<b>Access: Standard.</b> macOS keeps some folders private, such as Mail, "
                "Messages, Safari and other apps' data, so scans can't see what they hold. "
                "Turn on Full Disk Access for DiskMap to include them, then quit and reopen it."
            )
        else:
            text = "<b>Access:</b> couldn't tell whether DiskMap has Full Disk Access."
        self.banner_text.setText(text)
        self.fda_button.setVisible(not fda)

    def selected_saved(self) -> store.Saved | None:
        """Return the saved scan selected in Recent Scans."""
        item = self.recents.currentItem()
        return item.data(0, _ROLE) if item is not None else None

    def _update_buttons(self) -> None:
        on = self.selected_saved() is not None
        for b in (self.open_button, self.rescan_button, self.remove_button):
            b.setEnabled(on)

    def _open_recent(self, item: QTreeWidgetItem | None) -> None:
        if item is not None:
            self.openRequested.emit(item.data(0, _ROLE).display_root)

    def _rescan_recent(self) -> None:
        s = self.selected_saved()
        if s is not None:
            self.rescanRequested.emit(s.display_root)

    def _remove_recent(self) -> None:
        s = self.selected_saved()
        if s is None:
            return
        earlier = store.list_history(s.real_root)
        if earlier:
            answer = QMessageBox.question(
                self,
                "Remove Saved Scan",
                f"Remove the saved scan of {s.display_root}, and the "
                f"{fmt_count(len(earlier), 'earlier scan')} kept for comparing?\n\n"
                "Earlier scans can't be made again.",
                QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            store.remove_history(s.real_root)
        growth.remove(s.real_root)
        store.remove(s.path)
        self.refresh()


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    font.setPointSizeF(font.pointSizeF() + 2)
    label.setFont(font)
    return label
