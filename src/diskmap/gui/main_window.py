"""The main window: the home page, a scan's progress, or the map with its breadcrumb and status bar."""

from __future__ import annotations

import dataclasses
import html
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast

from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__ as APP_VERSION
from .. import clonify, finder
from ..layout import changes, ignore, kinds
from ..layout import treemap as tm
from ..layout.changes import Comparison
from ..layout.kinds import KindHighlight, KindIndex, package_of
from ..layout.search import Matches
from ..scan import access, store, unseen, volumes, walker
from ..scan.duplicates import Copy, DuplicateFinder, Duplicates
from ..scan.tree import Dir, Tree, join
from ..settings import Settings
from ..units import fmt_count, fmt_size
from .action_button import ActionButton, set_short_text
from .elided_label import ElidedLabel
from .find import Finder, SearchField
from .home import HomePage
from .items import (
    Card,
    Item,
    describe,
    describe_unseen,
    file_item,
    folder_item,
    status_text,
    title,
)
from .jobs import STATUS_ERROR, JobContext, JobRunner
from .list_panel import ListPanel
from .map_view import MapView
from .preferences import PreferencesDialog
from .progress import ProgressPage
from .quick_look import QuickLook
from .slices import Sliced
from .unseen_dialog import UnseenDialog

log = logging.getLogger("diskmap.gui")

#: Room the bar keeps for the path above the map before its buttons take their short labels.
CRUMB_ROOM = 300
#: The list panel's width the first time it's shown, at most.
LIST_WIDTH = 520
WAITING_FOR_PASSWORD = "Waiting for an administrator's password…"
LOCKED_TEXT = "Scan Locked Folders as Administrator…"


def _scan_job(ctx: JobContext, scanner: walker.Scanner, keep_earlier: bool) -> Tree:
    tree = scanner.run()
    if not tree.cancelled:
        store.save(tree, keep_earlier=keep_earlier)
    return tree


def _admin_job(ctx: JobContext, scan: access.AdminScan, keep_earlier: bool) -> Tree:
    tree = scan.run()
    if not tree.cancelled:
        store.save(tree, keep_earlier=keep_earlier)
    return tree


def _admin_folders_job(ctx: JobContext, scan: access.AdminFolderScan) -> list[Tree] | None:
    return scan.run()


def _thin_job(ctx: JobContext, mount_point: str) -> unseen.Thinned:
    return unseen.thin_snapshots(mount_point)


def _earlier_job(ctx: JobContext, path: Path) -> Tree:
    return store.load(path)


def _duplicates_job(ctx: JobContext, finder: DuplicateFinder) -> Duplicates:
    return finder.run()


def _clones_job(
    ctx: JobContext, keep: str, copies: list[str], folders: list[tuple[str, str]]
) -> tuple[list[clonify.Outcome], list[tuple[str, Tree]]]:
    outcomes = clonify.replace_copies(keep, copies, lambda: ctx.cancelled)
    # Scan the folders again, so the map knows the copies now share their space.
    fresh = [(shown, walker.Scanner(real, display_root=shown).run()) for shown, real in folders]
    return outcomes, fresh


def _load_job(ctx: JobContext, path: Path) -> Tree | None:
    try:
        return store.load(path)
    except (OSError, ValueError) as e:
        log.warning("couldn't load %s, scanning instead: %s", path, e)
        return None


def _folder_job(ctx: JobContext, real: str, display: str) -> Tree:
    # Only the reading happens here; the tree is changed on the GUI thread, which is the one
    # that reads it to draw the map.
    return walker.Scanner(real, display_root=display).run()


def _save_job(ctx: JobContext, tree: Tree) -> None:
    store.save(tree)


def _package_holding(item: Item | None) -> Dir | None:
    """Return the app or library ``item`` is inside, if any: nothing in one may be trashed.

    Removing one file from inside could break the app or damage the library. The package itself
    (the whole app or library) can still be trashed.
    """
    if item is None or not item.is_single or (item.is_folder and item.dir.parent is None):
        return None
    return package_of(item.dir.parent if item.is_folder and item.dir.parent else item.dir)


def _when(t: float) -> str:
    return time.strftime("%-d %b %Y %H:%M", time.localtime(t))


def _tree_key(tree: Tree | None) -> tuple[int, int, int] | None:
    """Return something that changes when ``tree`` is replaced or changed (a file trashed)."""
    return (id(tree), tree.root.size, tree.root.count) if tree is not None else None


def _bold(font: QFont) -> QFont:
    bold = QFont(font)
    bold.setBold(True)
    return bold


def ancestors(d: Dir) -> list[Dir]:
    """Return the folders from the root down to ``d``."""
    chain = []
    node: Dir | None = d
    while node is not None:
        chain.append(node)
        node = node.parent
    chain.reverse()
    return chain


class MainWindow(QMainWindow):
    """The home page, a scan in progress, or a scan's map, with the menus for all three."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DiskMap")
        self.resize(1400, 900)
        self.tree: Tree | None = None
        self.root_name = ""
        self._target: tuple[str, str] | None = None
        #: The scan in progress, for its progress and Stop.
        self._scanner: (
            walker.Scanner | access.AdminScan | access.AdminFolderScan | DuplicateFinder | None
        ) = None
        self._summary = ""
        self._history: list[Dir] = []
        self._history_pos = -1
        self._unsaved = False
        self._rescanning: Dir | None = None
        #: Folders of the scan shown that only an administrator can read, and the ones being read.
        self._locked: list[Dir] = []
        #: Every folder the scan shown couldn't read, and the Not Scanned report with its time.
        self._denied: list[Dir] = []
        self._unseen: tuple[float, unseen.Unseen | None] | None = None
        self._filling: list[Dir] | None = None
        self.preview = QuickLook()
        self._return_to: QWidget | None = None
        self._load_failed = False
        self.settings = Settings.load()
        self._space: unseen.Space | None = None
        self._dialog: QDialog | None = None
        self._help: QDialog | None = None

        self.map = MapView()
        self.map.describe = self._describe
        self.map.topChanged.connect(self._show_location)
        self.map.topChanged.connect(self._list_follows)
        self.map.hoverChanged.connect(self._show_item)
        self.map.selectionChanged.connect(self._on_selection)
        self.map.activated.connect(self._on_activated)
        self.map.contextRequested.connect(self._on_context)

        self.home_button = ActionButton()
        self.back_button = ActionButton()
        self.forward_button = ActionButton()
        self.crumb = QLabel()
        self.crumb.setTextFormat(Qt.TextFormat.RichText)
        self.crumb.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.crumb.linkActivated.connect(self._on_crumb)
        # The path gets what room the bar has left, shortened to fit (see _render_crumb), rather
        # than setting the window's minimum width.
        self.crumb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.crumb.setMinimumWidth(60)
        self.bar = QWidget()
        self.bar.installEventFilter(self)  # to fit the bar to its width (see _fit_bar)
        # Its minimum width comes from _fit_bar (the short labels), not from the labels showing,
        # or the window could never get narrow enough for the short ones.
        self.bar.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar = self._bar_layout = QHBoxLayout(self.bar)
        bar.setContentsMargins(8, 6, 10, 6)
        # macOS draws push buttons inside a margin of their own, so the style's usual spacing
        # leaves wide gaps between them.
        bar.setSpacing(2)
        bar.addWidget(self.home_button)
        bar.addSpacing(4)
        bar.addWidget(self.back_button)
        bar.addWidget(self.forward_button)
        bar.addSpacing(6)
        bar.addWidget(self.crumb, 1)
        self.rescan_button = ActionButton()
        self.admin_button = ActionButton()
        self.locked_button = ActionButton()
        bar.addWidget(self.rescan_button)
        bar.addWidget(self.locked_button)
        bar.addWidget(self.admin_button)
        bar.addSpacing(10)
        self.search = SearchField()
        bar.addWidget(self.search)
        bar.addSpacing(6)
        self.kind_button = ActionButton()
        bar.addWidget(self.kind_button)
        self.list_button = ActionButton()
        bar.addWidget(self.list_button)
        self.finder = Finder(self.search, self)
        self.finder.started.connect(self._search_started)
        self.finder.finished.connect(self._search_finished)
        self.search.returnPressed.connect(self.find_next)
        self.search.escapePressed.connect(self.map.setFocus)
        #: Status bar text while a search is on, in place of the scan's summary.
        self._search_status = ""
        #: Which of the search's hits Find Next showed last.
        self._hit_pos = -1
        self.map_page = QWidget()
        layout = QVBoxLayout(self.map_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.bar)
        self.panel = ListPanel()
        self.panel.fileChosen.connect(self._list_chosen)
        self.panel.fileHovered.connect(self._list_hovered)
        self.panel.fileOpened.connect(self._list_opened)
        self.panel.contextRequested.connect(self._list_context)
        self.panel.kindChosen.connect(self._kind_chosen)
        self.panel.kindsWanted.connect(self._update_kinds)
        self.panel.compareRequested.connect(self.compare_with)
        self.panel.trashRequested.connect(self.move_to_trash)
        self.panel.clonesRequested.connect(self.replace_with_clones)
        #: Comparing with an earlier scan: the comparison, that scan (kept while comparing, to
        #: compare again after a change), its path and date, and the work in slices.
        self.comparison: Comparison | None = None
        self._then: Tree | None = None
        self._compare_path: str | None = None
        self._since = ""
        self._compare_key: tuple[int, int, int] | None = None
        self._compare_work = Sliced(self)
        self._compare_status = ""
        #: Each folder's totals by kind of file, worked out a slice at a time when needed.
        self.kinds: KindIndex | None = None
        self._kinds_work = Sliced(self)
        self._kinds_key: tuple[int, int, int] | None = None
        #: The file chosen in the list, which the map keeps in its spotlight while it's selected.
        self._list_choice: tuple[Dir, int] | None = None
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.map)
        self.split.addWidget(self.panel)
        self.split.setStretchFactor(0, 2)
        self.split.setStretchFactor(1, 1)
        self.split.setChildrenCollapsible(False)
        layout.addWidget(self.split, 1)

        self.home = HomePage()
        self.home.openRequested.connect(self.open_path)
        self.home.rescanRequested.connect(lambda path: self.open_path(path, rescan=True))
        self.home.newScanRequested.connect(self.choose_folder)
        self.progress = ProgressPage()
        self.progress.cancelRequested.connect(self.stop_scan)
        self.pages = QStackedWidget()
        for page in (self.home, self.progress, self.map_page):
            self.pages.addWidget(page)
        self.setCentralWidget(self.pages)

        self.info = ElidedLabel()
        self.statusBar().addWidget(self.info, 1)
        self.fda_label = QLabel()
        self.fda_button = QPushButton("Open Full Disk Access Settings…")
        self.fda_button.clicked.connect(access.open_full_disk_access_settings)
        self.statusBar().addPermanentWidget(self.fda_label)
        self.statusBar().addPermanentWidget(self.fda_button)
        self.refresh_access()

        self.runner = JobRunner(self)
        self.runner.result.connect(self._on_result)
        self.runner.finished.connect(self._on_finished)
        self._progress = QTimer(self, interval=200)
        self._progress.timeout.connect(self._show_progress)
        self._build_menus()
        # Short labels for the buttons; the menus keep the actions' full names.
        self.act_back.setIconText("‹")
        self.act_forward.setIconText("›")
        self.home_button.setDefaultAction(self.act_home)
        self.back_button.setDefaultAction(self.act_back)
        self.forward_button.setDefaultAction(self.act_forward)
        for b in (self.back_button, self.forward_button):
            b.setFixedWidth(36)
        self.rescan_button.setDefaultAction(self.act_rescan)
        self.admin_button.setDefaultAction(self.act_admin)
        self.locked_button.setDefaultAction(self.act_admin_locked)
        self.list_button.setDefaultAction(self.act_show_list)
        self.kind_button.setDefaultAction(self.act_colour_toggle)
        set_short_text(self.act_admin, "Admin Rescan")
        set_short_text(self.act_colour_toggle, "By Kind")
        # Tooltips go on the actions: a button takes its action's tooltip again whenever the
        # action changes (checked, or new text), dropping one set on the button.
        self.act_show_list.setToolTip(
            "Show or hide the list of the largest files beside the map (⌘L)"
        )
        self.act_rescan.setToolTip("Scan this again (⌘R)")
        self.act_admin.setToolTip(
            "Scan this again as root, to include folders only an administrator can read. "
            "macOS asks for the password."
        )
        self.act_admin_locked.setToolTip(
            "Read just the folders this scan couldn't open, as root, and add them to the map. "
            "macOS asks for the password."
        )
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.applicationStateChanged.connect(self._on_app_state)
            app.aboutToQuit.connect(self.save_geometry)
        self._restore_geometry()
        QTimer.singleShot(0, self._size_list)  # once the window has its size

    def _build_menus(self) -> None:
        a = self._action
        self.act_open = a("New Scan…", QKeySequence.StandardKey.New, self.choose_folder)
        self.act_startup = a("Scan Startup Disk", "Ctrl+Shift+S", lambda: self.open_path("/"))
        self.act_rescan = a("Rescan", "Ctrl+R", self.rescan)
        self.act_admin = a("Rescan as Administrator…", None, self.admin_scan)
        self.act_admin_locked = a(LOCKED_TEXT, None, self.admin_scan_locked)
        self.act_stop = a("Stop Scan", "Ctrl+.", self.stop_scan)
        file_menu = self._menu("&File", [self.act_open, self.act_startup, None, self.act_rescan, self.act_admin_locked, self.act_admin, self.act_stop, None])  # fmt: skip
        self.compare_menu = file_menu.addMenu("Compare With")
        self.compare_menu.aboutToShow.connect(self._fill_compare_menu)
        self.act_stop_comparing = a("Stop Comparing", None, self.stop_comparing)
        file_menu.addAction(self.act_stop_comparing)

        self.act_home = a("Home", "Ctrl+Shift+H", self.go_home)
        self.act_back = a("Back", "Ctrl+[", self.go_back)
        self.act_forward = a("Forward", "Ctrl+]", self.go_forward)
        self.act_up = a("Enclosing Folder", "Ctrl+Up", self.go_up)
        self.act_into = a("Zoom In", "Ctrl+Down", self.zoom_into_selection)
        self.act_top = a("Show Whole Scan", "Ctrl+Shift+Up", self.go_top)
        self.act_small = a("Show Small Items", None, self.show_small_items)
        self.act_find = a("Find…", QKeySequence.StandardKey.Find, self.focus_search)
        self.act_find_next = a("Find Next", QKeySequence.StandardKey.FindNext, lambda: self.find_next(1))  # fmt: skip
        self.act_find_previous = a("Find Previous", QKeySequence.StandardKey.FindPrevious, lambda: self.find_next(-1))  # fmt: skip
        self._menu("&Go", [self.act_home, None, self.act_back, self.act_forward, None, self.act_up, self.act_into, self.act_top, self.act_small, None, self.act_find, self.act_find_next, self.act_find_previous])  # fmt: skip

        self.act_quick_look = a("Quick Look", "Space", self.quick_look)
        self.act_open_item = a("Open", "Ctrl+O", lambda: self._with_item(lambda i: finder.open_item(i.real_path)))  # fmt: skip
        self.act_reveal = a("Show in Finder", "Ctrl+Shift+R", lambda: self._with_item(lambda i: finder.reveal(i.real_path)))  # fmt: skip
        self.act_copy_path = a("Copy Path", "Ctrl+Alt+C", self.copy_path)
        self.act_rescan_folder = a("Rescan This Folder", "Ctrl+Alt+R", self.rescan_folder)
        self.act_ignore_folder = a("Ignore This Folder", None, self.ignore_folder)
        self.act_ignore_name = a("Ignore Everything With This Name", None, self.ignore_name)
        self.act_trash = a("Move to Trash…", "Ctrl+Backspace", self.move_to_trash)
        self.act_find_duplicates = a("Find Duplicates…", None, self.find_duplicates)
        self.item_actions = [self.act_quick_look, self.act_open_item, self.act_reveal, self.act_copy_path, None, self.act_rescan_folder, self.act_find_duplicates, self.act_ignore_folder, self.act_ignore_name, None, self.act_trash]  # fmt: skip
        self._menu("&Item", self.item_actions)

        self.act_logical = a("Show File Lengths Instead of Space Used", None, self._toggle_logical)
        self.act_logical.setCheckable(True)
        self.act_hide_ignored = a("Leave Out Ignored Items", None, self._toggle_hide_ignored)
        self.act_hide_ignored.setCheckable(True)
        self.act_hide_ignored.setChecked(self.settings.hide_ignored)
        self.act_unseen = a("What Wasn't Scanned…", None, self.show_unseen)
        self.act_settings = a("Settings…", QKeySequence.StandardKey.Preferences, self.show_settings)
        self.act_settings.setMenuRole(QAction.MenuRole.PreferencesRole)
        self.act_colour_folder = a("Folder", None, lambda: self._set_colour_by("folder"))
        self.act_colour_kind = a("Kind of File", None, lambda: self._set_colour_by("kind"))
        colour_group = QActionGroup(self)
        for act in (self.act_colour_folder, self.act_colour_kind):
            act.setCheckable(True)
            colour_group.addAction(act)
        by_kind = self.settings.colour_by == "kind"
        (self.act_colour_kind if by_kind else self.act_colour_folder).setChecked(True)
        # The button's on/off twin of the menu's two choices, which can't be switched off by
        # choosing the one that's already on.
        self.act_colour_toggle = a(
            "Color by Kind",
            None,
            lambda: self._set_colour_by("kind" if self.act_colour_toggle.isChecked() else "folder"),
        )
        self.act_colour_toggle.setCheckable(True)
        self.act_colour_toggle.setChecked(by_kind)
        self.act_colour_toggle.setToolTip(
            "Color files by kind (video, photos, apps…) instead of by folder"
        )
        self.act_show_list = a("Show List", "Ctrl+L", self._toggle_list)
        self.act_show_list.setCheckable(True)
        self.act_show_list.setIconText("List")  # the button's label; the menu keeps "Show List"
        self.act_show_list.setChecked(self.settings.show_list)
        self.panel.setVisible(self.settings.show_list)
        view = self._menu("&View", [self.act_logical, self.act_hide_ignored, None])
        colour_by = view.addMenu("Color By")
        colour_by.addActions([self.act_colour_folder, self.act_colour_kind])
        view.addSeparator()
        view.addActions([self.act_show_list, self.act_unseen])
        view.addSeparator()
        view.addAction(self.act_settings)

        self.act_help = a("DiskMap Help", QKeySequence.StandardKey.HelpContents, self.show_help)
        self.act_about = a("About DiskMap", None, self.show_about)
        self.act_about.setMenuRole(QAction.MenuRole.AboutRole)
        self._menu("&Help", [self.act_help, self.act_about])
        self._update_actions()

    def _menu(self, name: str, actions: list[QAction | None]) -> QMenu:
        menu = self.menuBar().addMenu(name)
        for act in actions:
            if act is None:
                menu.addSeparator()
            else:
                menu.addAction(act)
        return menu

    def _action(
        self,
        text: str,
        shortcut: QKeySequence.StandardKey | str | None,
        slot: Callable[..., object],
    ) -> QAction:
        act = QAction(text, self)
        if shortcut is not None:
            act.setShortcut(QKeySequence(shortcut))
        act.triggered.connect(slot)
        self.addAction(act)  # so the shortcut works even while its menu is closed
        return act

    @property
    def on_map(self) -> bool:
        """Return True while the map is showing."""
        return self.pages.currentWidget() is self.map_page

    def _update_actions(self) -> None:
        busy = self.runner.is_running()
        on_map = self.on_map
        have = self._target is not None and on_map
        nested = on_map and self.map.top is not None and self.map.top.parent is not None
        for act, on in (
            (self.act_open, not busy),
            (self.act_startup, not busy),
            (self.act_rescan, not busy and have),
            (self.act_admin, not busy and have),
            (self.act_admin_locked, not busy and have and bool(self._locked)),
            (self.act_stop, busy and self._scanner is not None),
            (self.act_home, self.pages.currentWidget() is not self.progress),
            (self.act_back, on_map and (self._history_pos > 0 or bool(self.map.small_only))),
            (self.act_small, on_map and self._small_block() is not None),
            (self.act_forward, on_map and 0 <= self._history_pos < len(self._history) - 1),
            (self.act_up, nested),
            (self.act_top, nested),
            (self.act_logical, on_map),
            (self.act_hide_ignored, on_map),
            (self.act_unseen, on_map and self._space is not None),
            (self.act_find, on_map),
            (self.act_find_next, on_map and bool(self.finder.query)),
            (self.act_find_previous, on_map and bool(self.finder.query)),
        ):
            act.setEnabled(on)
        self.locked_button.setVisible(have and bool(self._locked))
        n = len(self._locked)
        set_short_text(self.act_admin_locked, f"Scan {n:,} Locked" if n else "Scan Locked")
        self.act_admin_locked.setText(
            f"Scan {fmt_count(n, 'Locked Folder')} as Administrator…" if n else LOCKED_TEXT
        )
        self._fit_bar()  # the labels or the buttons shown may have changed
        item = self.map.selected if self.tree is not None and on_map else None
        single = item is not None and item.is_single
        # The scan's own top folder can't be trashed from inside its map.
        package = _package_holding(item)
        trashable = (
            item is not None
            and item.is_single
            and not busy
            and not (item.is_folder and item.dir.parent is None)
            and package is None
        )
        for act, on in (
            (self.act_into, item is not None and self._zoom_target(item) is not None),
            (self.act_quick_look, on_map),  # it previews what's under the mouse, too
            (self.act_open_item, single),
            (self.act_reveal, item is not None and not item.is_extra),
            (self.act_copy_path, item is not None and not item.is_extra),
            (self.act_rescan_folder, item is not None and not item.is_extra and not busy),
            (
                self.act_ignore_folder,
                item is not None and item.is_folder and item.dir.parent is not None,
            ),  # fmt: skip
            (self.act_ignore_name, single),
            (self.act_trash, trashable),  # fmt: skip
            (self.act_find_duplicates, on_map and not busy and self.tree is not None),
        ):
            act.setEnabled(on)
        scope = self._duplicates_scope()
        name = (self.root_name if scope.parent is None else scope.name) if scope else ""
        self.act_find_duplicates.setText(
            f"Find Duplicates in “{name}”…" if scope is not None else "Find Duplicates…"
        )
        self.act_trash.setText(
            f"Can't Move to Trash: Inside {package.name}" if package else "Move to Trash…"
        )
        if item is not None and item.is_single:
            self.act_ignore_name.setText(f"Ignore Everything Named “{item.name}”")
        else:
            self.act_ignore_name.setText("Ignore Everything With This Name")

    # Opening and scanning

    def open_path(self, path: str, rescan: bool = False) -> None:
        """Show ``path``: its saved scan if there is one (unless ``rescan``), otherwise scan it."""
        if self.runner.is_running():
            return
        real, display = volumes.scan_target(path)
        self._target = (real, display)
        self.root_name = volumes.display_name(real, display)
        self.setWindowTitle(f"DiskMap — {self.root_name}")
        self._return_to = self.pages.currentWidget()
        saved = store.path_for(real)
        if not rescan and saved.exists():
            self.progress.start(f"Opening the saved scan of {self.root_name}…", None, False)
            self._show_page(self.progress)
            self.runner.start("load", f"load {saved}", _load_job, saved)
            self._update_actions()
        else:
            self._scan()

    def choose_folder(self) -> None:
        """Ask for a folder, then scan it."""
        folder = QFileDialog.getExistingDirectory(self, "New Scan", str(Path.home()))
        if folder:
            self.open_path(folder)

    def rescan(self) -> None:
        """Scan the current folder again."""
        if self._target is not None and not self.runner.is_running():
            self._scan()

    def admin_scan(self) -> None:
        """Scan the current folder again as root, after the macOS password prompt."""
        if self._target is None or self.runner.is_running():
            return
        real, display = self._target
        self._return_to = self.pages.currentWidget()
        scan = access.AdminScan(real, display, walker.DEFAULT_THREADS)
        self._scanner = scan
        vol = volumes.scanned_volume(real)
        self.progress.start(
            f"Scanning {self.root_name} as an administrator…",
            vol.used if vol else None,
            True,
            note=WAITING_FOR_PASSWORD,
        )
        self._show_page(self.progress)
        self.runner.start(
            "admin-scan", f"admin scan {real}", _admin_job, scan, self.settings.keep_earlier_scans
        )
        self._progress.start()
        self._update_actions()

    def admin_scan_locked(self) -> None:
        """Read only the folders this scan couldn't, as root, and put them into the map.

        Quicker than a full admin rescan, and the map keeps its place. The rest of the scan stays
        as it was.
        """
        tree = self.tree
        if tree is None or not self._locked or self.runner.is_running():
            return
        self._filling = list(self._locked)
        folders = [(tree.real_path(d), d.path()) for d in self._filling]
        scan = access.AdminFolderScan(folders, walker.DEFAULT_THREADS)
        self._scanner = scan
        self._return_to = self.pages.currentWidget()
        self.progress.start(
            f"Scanning {fmt_count(len(folders), 'locked folder')} as an administrator…",
            None,
            True,
            note=WAITING_FOR_PASSWORD,
        )
        self._show_page(self.progress)
        self.runner.start("admin-locked", "admin scan of locked folders", _admin_folders_job, scan)
        self._progress.start()
        self._update_actions()

    def stop_scan(self) -> None:
        """Stop a scan in progress. The map keeps showing the previous scan."""
        if self._scanner is not None:
            self._scanner.cancel()
            self.progress.stopping()

    def _scan(self) -> None:
        assert self._target is not None
        real, display = self._target
        self._scanner = walker.Scanner(real, display_root=display)
        if self.pages.currentWidget() is not self.progress:
            self._return_to = self.pages.currentWidget()
        vol = volumes.scanned_volume(real)
        self.progress.start(f"Scanning {self.root_name}…", vol.used if vol else None, True)
        self._show_page(self.progress)
        self.runner.start(
            "scan", f"scan {real}", _scan_job, self._scanner, self.settings.keep_earlier_scans
        )
        self._progress.start()
        self._update_actions()

    def _show_progress(self) -> None:
        if self._scanner is None:
            return
        if isinstance(self._scanner, DuplicateFinder):
            f = self._scanner.progress()
            self.progress.show_stage(f.stage, f.done, f.total, f.current, f.by_bytes)
            return
        p = self._scanner.progress()
        if p is None:
            return  # an admin scan still waiting for the password
        self.progress.show_counts(p.files, p.dirs, p.bytes, p.current)
        if self.progress.note.text() == WAITING_FOR_PASSWORD:
            self.progress.set_note("")

    def _on_result(self, job_id: str, payload: object) -> None:
        if job_id == "load" and payload is None:
            self._load_failed = True
            QTimer.singleShot(0, self._scan)  # the runner is still finishing this job
            return
        if job_id == "rescan-folder":
            assert isinstance(payload, Tree)
            self._replace_folder(payload)
            return
        if job_id == "save":
            return
        if job_id == "clones":
            outcomes, fresh = cast(tuple[list[clonify.Outcome], list[tuple[str, Tree]]], payload)
            self._clones_done(outcomes, fresh)
            return
        if job_id == "duplicates":
            assert isinstance(payload, Duplicates)
            self._duplicates_found(payload)
            return
        if job_id == "compare-load":
            assert isinstance(payload, Tree)
            self._then = payload
            self._compare_again()
            return
        if job_id == "thin":
            assert isinstance(payload, unseen.Thinned)
            self._snapshots_thinned(payload)
            return
        if job_id == "admin-locked":
            if payload is not None:
                assert isinstance(payload, list)
                self._fill_in(payload)
            return
        assert isinstance(payload, Tree)
        if payload.cancelled:
            return
        self.show_tree(payload)

    def _on_finished(self, job_id: str, status: int, elapsed_ms: int) -> None:
        self._progress.stop()
        self._scanner = None
        self._rescanning = None
        self._filling = None
        if status == STATUS_ERROR:
            err = self.runner.last_error
            if not isinstance(err, access.AdminScanCancelled):
                QMessageBox.warning(self, "DiskMap", f"That didn't finish:\n\n{err}")
        if self.pages.currentWidget() is self.progress and not self._load_failed:
            # Stopped or failed: go back to where the scan was started from.
            back = self._return_to if self._return_to is not self.progress else None
            if back is self.map_page and self.tree is not None:
                self._show_page(self.map_page)
            else:
                self.go_home()
        self._load_failed = False
        self._update_actions()
        if self._unsaved and job_id != "save":
            self._save()
        # After a save, freeing snapshot space or finding duplicates, the status bar still says
        # what happened; just keep the summary up to date.
        self.show_summary(show=job_id not in ("save", "thin", "duplicates", "clones"))

    def show_tree(self, tree: Tree) -> None:
        """Show a scan's result."""
        if self._then is not None and self._then.real_root != tree.real_root:
            self.stop_comparing()  # another disk or folder: the earlier scan isn't of it
        self.tree = tree
        self._history = []
        self._history_pos = -1
        self.map.root_label = self.root_name
        self.panel.root_label = self.root_name
        self.map.set_tree(tree)
        self._apply_view()
        self._search_again()
        self._show_page(self.map_page)
        self.show_summary()

    def _save(self) -> None:
        """Save the tree after a change, in the background."""
        if self.tree is None:
            return
        if self.runner.is_running():
            self._unsaved = True
            return
        self._unsaved = False
        self.runner.start("save", "save scan", _save_job, self.tree)
        self._update_actions()

    # Window size and place

    def _restore_geometry(self) -> None:
        """Put the window where it was when DiskMap last closed.

        Qt moves it onto a screen that's still connected if the old one isn't.
        """
        saved = self.settings.window_geometry
        if saved:
            self.restoreGeometry(QByteArray.fromBase64(saved.encode("ascii")))

    def save_geometry(self) -> None:
        """Remember the window's size and place for next time."""
        self.settings.window_geometry = bytes(self.saveGeometry().toBase64().data()).decode("ascii")
        if self.panel.isVisible():
            self.settings.list_width = self.panel.width()
        self.settings.save()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Remember the window's size and place, then close (Quick Look too)."""
        self.save_geometry()
        self.preview.close()
        super().closeEvent(event)

    # Pages

    def _show_page(self, page: QWidget) -> None:
        self.pages.setCurrentWidget(page)
        if page is self.map_page:
            self.statusBar().show()
            self._show_location(self.map.top)
            self.map.setFocus()
        else:
            self.statusBar().hide()
        self._update_actions()

    def go_home(self) -> None:
        """Show the home page: disks, recent scans and access."""
        if self.pages.currentWidget() is self.progress and self.runner.is_running():
            return
        self.home.refresh()
        self.setWindowTitle("DiskMap")
        self._show_page(self.home)

    # Moving around

    def zoom_to(self, d: Dir, record: bool = True) -> None:
        """Show folder ``d``, remembering where the map was for Back."""
        if d is self.map.top:
            self.map.set_small_only(0)  # its small items were open: show all of it again
            return
        if record:
            if self._history_pos < 0 and self.map.top is not None:
                self._history = [self.map.top]
                self._history_pos = 0
            del self._history[self._history_pos + 1 :]
            self._history.append(d)
            self._history_pos = len(self._history) - 1
        self.map.set_top(d)

    def open_small_items(self, d: Dir, count: int) -> None:
        """Show the ``count`` items merged into folder ``d``'s block of small items, on their own.

        Back, or clicking the folder in the path above the map, shows all of the folder again.
        """
        if d is not self.map.top:
            self.zoom_to(d)
        self.map.set_small_only(count)
        self._update_actions()

    def _small_block(self) -> tm.Box | None:
        """Return the folder shown's own block of small items, if it has one."""
        root = self.map.ensure_layout() if self.tree is not None else None
        return next((b for b in root.children if b.kind == tm.SMALL), None) if root else None

    def show_small_items(self) -> None:
        """Go ▸ Show Small Items: open the folder shown's block of small items, however small."""
        block = self._small_block()
        if block is not None and self.map.top is not None:
            self.open_small_items(self.map.top, block.index)

    def go_back(self) -> None:
        """Show the folder shown before, or all of it again after opening its small items."""
        if self.map.small_only:
            self.map.set_small_only(0)
            self._update_actions()
            return
        if self._history_pos > 0:
            self._history_pos -= 1
            self.zoom_to(self._history[self._history_pos], record=False)

    def go_forward(self) -> None:
        """Undo Back."""
        if 0 <= self._history_pos < len(self._history) - 1:
            self._history_pos += 1
            self.zoom_to(self._history[self._history_pos], record=False)

    def go_up(self) -> None:
        """Show the folder that holds the current one."""
        top = self.map.top
        if top is not None and top.parent is not None:
            self.zoom_to(top.parent)

    def go_top(self) -> None:
        """Show the whole scan."""
        if self.tree is not None:
            self.zoom_to(self.tree.root)

    def _zoom_target(self, item: Item) -> Dir | None:
        d = item.dir
        return d if d is not self.map.top else None

    def zoom_into_selection(self) -> None:
        """Show the selected folder, or the folder holding the selected file."""
        item = self.map.selected
        target = self._zoom_target(item) if item is not None else None
        if target is not None:
            self.zoom_to(target)

    def _on_activated(self, item: Item) -> None:
        if item.kind == tm.UNSEEN:
            self.show_unseen()
            return
        if item.kind == tm.SMALL:
            self.open_small_items(item.dir, item.index)
            return
        target = self._zoom_target(item)
        if target is not None:
            self.zoom_to(target)

    # Fitting the bar above the map to the window's width

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Fit the bar when it's resized."""
        if watched is self.bar and event.type() == QEvent.Type.Resize:
            self._fit_bar()
        return super().eventFilter(watched, event)

    def _bar_buttons(self) -> list[ActionButton]:
        buttons = [self.home_button, self.back_button, self.forward_button, self.rescan_button]
        buttons += [self.locked_button] if not self.locked_button.isHidden() else []
        return [*buttons, self.admin_button, self.kind_button, self.list_button]

    def _fit_bar(self) -> None:
        """Use the buttons' short labels when the full ones leave too little room for the path.

        The bar's minimum width is what it needs with the short labels, so the window can get that
        narrow. Both widths are asked of the layout itself, which knows the style's spacing.
        """
        buttons = self._bar_buttons()
        layout = self._bar_layout

        def needs(compact: bool) -> int:
            for b in buttons:
                b.set_compact(compact)
            layout.invalidate()
            return layout.minimumSize().width()

        least = needs(True)
        # With full labels, the path and the search field also get their full room.
        full = needs(False) + CRUMB_ROOM - self.crumb.minimumWidth()
        full += self.search.maximumWidth() - self.search.minimumWidth()
        self.bar.setMinimumWidth(least)
        compact = self.bar.width() < full
        for b in buttons:
            b.set_compact(compact)
        self._render_crumb()

    def _on_crumb(self, link: str) -> None:
        top = self.map.top
        if top is not None:
            self.zoom_to(ancestors(top)[int(link)])

    # Acting on the selected item

    def _with_item(self, fn: Callable[[Item], object]) -> None:
        item = self.map.selected
        if item is not None:
            fn(item)

    def _on_context(self, item: Item, pos: QPoint) -> None:
        menu = self.item_menu(item)
        chosen = self.panel.chosen_copy()
        if chosen is not None and (item.dir, item.index) == self._list_choice:
            # A copy chosen in the Duplicates list: it can be the one kept.
            copies, keep = chosen
            menu.addSeparator()
            act = menu.addAction("Keep This Copy, Replace the Others with Clones…")
            act.setEnabled(not self.runner.is_running())
            act.triggered.connect(lambda: self.replace_with_clones(copies, keep))
        menu.exec(pos)

    def item_menu(self, item: Item) -> QMenu:
        """Return the right-click menu for ``item`` (already selected)."""
        menu = QMenu(self)
        self._update_actions()
        if self._zoom_target(item) is not None:
            menu.addAction(self.act_into)
            menu.addSeparator()
        for act in self.item_actions:
            if act is None:
                menu.addSeparator()
            elif act is self.act_quick_look and not item.is_single:
                continue
            elif act.isEnabled():
                menu.addAction(act)
        return menu

    def quick_look(self) -> None:
        """Quick Look the file or folder under the mouse, or else the selected one.

        Like Space in Finder: the item previewed is selected too, and pressing Space again closes
        the preview. Pointing at another item first moves the preview to it instead.
        """
        hovered = self.map.hovered
        item = self.map.select_hovered() if hovered and hovered.is_single else self.map.selected
        path = item.real_path if item is not None and item.is_single else None
        if self.preview.is_open() and path in (None, self.preview.path):
            self.preview.close()
        elif path is not None:
            self.preview.show(path)

    def copy_path(self) -> None:
        """Copy the selected item's path."""
        item = self.map.selected
        if item is not None:
            QGuiApplication.clipboard().setText(item.real_path)

    def rescan_folder(self) -> None:
        """Scan the selected folder (or the one holding the selected file) again."""
        item = self.map.selected
        if item is None or self.tree is None or self.runner.is_running():
            return
        d = item.dir
        self._rescanning = d
        self.info.setText(f"Rescanning {d.path()}…")
        self.runner.start(
            "rescan-folder", f"rescan {d.path()}", _folder_job, self.tree.real_path(d), d.path()
        )
        self._update_actions()

    def _replace_folder(self, fresh: Tree) -> None:
        old, tree = self._rescanning, self.tree
        if old is None or tree is None or fresh.cancelled:
            return

        def change() -> None:
            tree.replace(old, fresh.root, fresh.clones)
            tree.mounts = sorted({*tree.mounts, *fresh.mounts})

        self._change_keeping_place(tree, change, fresh.root)

    def _fill_in(self, fresh: list[Tree]) -> None:
        old, tree = self._filling, self.tree
        if old is None or tree is None or len(old) != len(fresh):
            return
        self._change_keeping_place(tree, lambda: tree.fill_in(zip(old, fresh, strict=True)))
        self._show_page(self.map_page)

    def _change_keeping_place(
        self, tree: Tree, change: Callable[[], None], fallback: Dir | None = None
    ) -> None:
        """Make ``change`` to ``tree``'s folders, then show the same place in the map."""
        # Changed folders are new objects: find the ones shown and in the history again by path.
        top_path = self.map.top.path() if self.map.top is not None else ""
        history = [d.path() for d in self._history]
        change()
        self._history = [d for p in history if (d := tree.find(p)) is not None]
        self._history_pos = min(self._history_pos, len(self._history) - 1)
        self.map.top = tree.find(top_path) or fallback or tree.root
        self.map.refresh()
        self._apply_view()
        self._search_again()
        self._unsaved = True

    def move_to_trash(self) -> None:
        """Move the selected file or folder to the Trash, after asking."""
        item = self.map.selected
        tree = self.tree
        if item is None or tree is None or not item.is_single or self.runner.is_running():
            return
        if item.is_folder and item.dir.parent is None:
            return
        if _package_holding(item) is not None:
            return  # the menu says why; the delete key in the list mustn't get round it
        what = "folder" if item.is_folder else "file"
        answer = QMessageBox.question(
            self,
            "Move to Trash",
            f"Move the {what} “{item.name}” ({fmt_size(item.size)}) to the Trash?\n\n"
            f"{item.real_path}\n\nYou can put it back from the Trash.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        before = tree.root.size
        try:
            finder.trash(item.real_path)
        except OSError as e:
            QMessageBox.warning(self, "Move to Trash", str(e))
            return
        if item.is_folder:
            if self.map.top is not None and item.dir in ancestors(self.map.top):
                self.map.top = item.dir.parent
            self._history = [d for d in self._history if item.dir not in ancestors(d)]
            self._history_pos = min(self._history_pos, len(self._history) - 1)
            tree.remove_dir(item.dir)
        else:
            tree.remove_file(item.dir, item.index)
        self.map.select(None)
        self.map.refresh()
        self._apply_view()
        self._search_again()
        freed = before - tree.root.size
        if freed:
            self.info.setText(
                f"Moved {title(item)} to the Trash. Emptying the Trash frees {fmt_size(freed)}."
            )
        else:
            self.info.setText(
                f"Moved {title(item)} to the Trash. It frees no space: other copies share it."
            )
        self._save()

    # Ignore list, extra blocks and settings

    def _apply_view(self) -> None:
        """Rebuild what the map leaves out and shows beside the root, for the current tree."""
        tree = self.tree
        hidden = (
            ignore.build(self.settings.ignore, tree)
            if self.settings.hide_ignored
            else ignore.NOTHING
        )
        self._space = unseen.space(tree) if tree is not None else None
        self.panel.set_tree(tree, self.map.logical, hidden)
        self._update_kinds()
        self._update_earlier()
        if self._then is not None and self._compare_key != _tree_key(tree):
            self._compare_again()  # the scan changed (a file trashed, a folder rescanned)
        extras = []
        if self._space is not None:
            sp = self._space
            extras = [
                tm.Extra(tm.FREE, "Free Space", sp.free),
                tm.Extra(tm.UNSEEN, "Not Scanned", sp.unseen),
                tm.Extra(tm.SYSTEM, "macOS System", sp.system),
            ]
        self.map.set_view(hidden, extras)
        self._update_actions()

    def _change_settings(self, settings: Settings) -> None:
        if self.settings.keep_earlier_scans and not settings.keep_earlier_scans:
            freed = store.remove_history()
            self.info.setText(f"Deleted the earlier scans kept ({fmt_size(freed)}).")
        self.settings = settings
        settings.save()
        self.act_hide_ignored.setChecked(settings.hide_ignored)
        self._apply_view()

    def ignore_folder(self) -> None:
        """Add the selected folder to the ignore list."""
        item = self.map.selected
        if item is not None and item.is_folder and item.dir.parent is not None:
            self._ignore(item.path)

    def ignore_name(self) -> None:
        """Ignore everything with the selected item's name."""
        item = self.map.selected
        if item is not None and item.is_single:
            self._ignore(item.name)

    def _ignore(self, entry: str) -> None:
        self.map.select(None)
        self.settings.add_ignore(entry)
        self.settings.hide_ignored = True
        self._change_settings(self.settings)
        self.info.setText(f"Ignoring {entry}. Change the list in Settings (⌘,).")

    def _toggle_hide_ignored(self, checked: bool) -> None:
        self.settings.hide_ignored = checked
        self._change_settings(self.settings)

    def show_settings(self) -> None:
        """Open the Settings window."""
        dialog = PreferencesDialog(self.settings, self)
        dialog.accepted.connect(lambda: self._change_settings(dialog.result_settings()))
        self._dialog = dialog
        dialog.open()

    def _describe(self, item: Item) -> Card:
        """Make the hover card for ``item``, with its change when comparing, or why for Not Scanned."""
        if item.kind != tm.UNSEEN or self.tree is None:
            card = describe(item)
            change = self._change_text(item)
            return (
                card
                if change is None
                else dataclasses.replace(
                    card, rows=[*card.rows[:1], ("Change", change), *card.rows[1:]]
                )
            )
        # Kept for half a minute: the snapshot count and purgeable space change slowly.
        if self._unseen is None or time.monotonic() - self._unseen[0] > 30:
            self._unseen = (time.monotonic(), unseen.explain(self.tree, self._denied))
        report = self._unseen[1]
        return describe(item) if report is None else describe_unseen(item, report, self.root_name)

    # Duplicates

    def _duplicates_scope(self) -> Dir | None:
        """Return the folder to look in: the selected one, or the one the map shows."""
        if self.tree is None or not self.on_map:
            return None
        item = self.map.selected
        if item is not None and item.is_folder:
            return item.dir
        return self.map.top

    def find_duplicates(self) -> None:
        """Look for files with the same contents in the selected folder, or the one shown."""
        scope = self._duplicates_scope()
        if scope is None or self.tree is None or self.runner.is_running():
            return
        finder = DuplicateFinder(self.tree, scope)
        self._scanner = finder
        self._return_to = self.pages.currentWidget()
        name = self.root_name if scope.parent is None else scope.name
        self.progress.start(f"Finding duplicates in {name}…", None, True)
        self._show_page(self.progress)
        self.runner.start("duplicates", f"duplicates in {scope.path()}", _duplicates_job, finder)
        self._progress.start()
        self._update_actions()

    def _duplicates_found(self, found: Duplicates) -> None:
        self.panel.set_duplicates(found)
        if not self.act_show_list.isChecked():
            self.act_show_list.trigger()
        self.panel.tabs.setCurrentWidget(self.panel.duplicates)
        self._show_page(self.map_page)
        groups = fmt_count(len(found.groups), "group")
        self.info.setText(
            f"Found {groups} of duplicates: {fmt_size(found.extra)} in extra copies"
            if found.groups
            else "No duplicates found"
        )

    def _why_not_clone(self, keep: Copy, c: Copy) -> str | None:
        """Return why copy ``c`` can't be replaced with a clone of ``keep``, or None if it can."""
        if self.tree is not None:
            d = self.tree.find(c.folder)
            package = package_of(d) if d is not None else None
            if package is not None:
                return f"it's inside {package.name}"
        return clonify.why_not(keep.real_path, c.real_path)

    def replace_with_clones(self, copies: list[Copy], keep: Copy | None) -> None:
        """Replace all but one of ``copies`` with clones of it, after asking.

        Without ``keep``, a copy that couldn't be replaced itself is kept if there is one (one
        inside an app, say), so that all the others can be; otherwise the first.
        """
        if self.tree is None or self.runner.is_running() or len(copies) < 2:
            return
        if keep is None:

            def stuck(c: Copy) -> bool:
                """Return True if ``c`` couldn't be replaced, whichever other copy were kept."""
                other = copies[1] if c is copies[0] else copies[0]
                return self._why_not_clone(other, c) is not None

            keep = next((c for c in copies if stuck(c)), copies[0])
        others = [c for c in copies if c is not keep]
        reasons = {c.path: self._why_not_clone(keep, c) for c in others}
        replace = [c for c in others if reasons[c.path] is None]
        left = [f"• {c.name} in {c.folder}: {reasons[c.path]}" for c in others if reasons[c.path]]
        if not replace:
            QMessageBox.information(
                self,
                "Replace Copies with Clones",
                "None of the other copies can be replaced:\n\n" + "\n".join(left),
            )
            return
        freed = sum(c.alloc for c in replace)
        text = (
            f"Replace {fmt_count(len(replace), 'copy', 'copies')} of “{keep.name}” with clones of "
            f"the one in {keep.folder}?\n\nThis frees about {fmt_size(freed)}. Every copy stays "
            "where it is, with the same name, contents and details; they just share their space "
            "on disk. Each is checked byte for byte first."
        )
        if left:
            text += "\n\nLeft as they are:\n" + "\n".join(left)
        answer = QMessageBox.question(
            self,
            "Replace Copies with Clones",
            text,
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        folders = {keep.folder: os.path.dirname(keep.real_path)}
        folders |= {c.folder: os.path.dirname(c.real_path) for c in replace}
        self.info.setText(f"Replacing copies of “{keep.name}” with clones…")
        self.runner.start(
            "clones",
            f"clones of {keep.real_path}",
            _clones_job,
            keep.real_path,
            [c.real_path for c in replace],
            sorted(folders.items()),
        )
        self._update_actions()

    def _clones_done(self, outcomes: list[clonify.Outcome], fresh: list[tuple[str, Tree]]) -> None:
        tree = self.tree
        if tree is not None:

            def change() -> None:
                for shown, scan in fresh:
                    old = tree.find(shown)
                    if old is not None:
                        tree.replace(old, scan.root, scan.clones)
                        tree.mounts = sorted({*tree.mounts, *scan.mounts})

            self._change_keeping_place(tree, change)
        done = [o for o in outcomes if o.replaced]
        failed = [o for o in outcomes if not o.replaced]
        freed = sum(o.freed for o in done)
        self.info.setText(
            f"Replaced {fmt_count(len(done), 'copy', 'copies')} with clones, freeing "
            f"{fmt_size(freed)}"
        )
        if failed:
            QMessageBox.warning(
                self,
                "Replace Copies with Clones",
                f"{fmt_count(len(failed), 'copy', 'copies')} couldn't be replaced, and were left "
                "as they were:\n\n" + "\n".join(f"• {o.path}: {o.reason}" for o in failed),
            )

    # Comparing with an earlier scan

    def _earlier_scans(self) -> list[store.Saved]:
        return store.list_history(self.tree.real_root) if self.tree is not None else []

    def _update_earlier(self) -> None:
        scans = [
            (f"{_when(s.scanned_at)}  ·  {fmt_size(s.size)}", str(s.path))
            for s in self._earlier_scans()
        ]
        self.panel.set_earlier(scans, self._compare_path)
        self.act_stop_comparing.setEnabled(self._then is not None or self._compare_path is not None)

    def _fill_compare_menu(self) -> None:
        self.compare_menu.clear()
        scans = self._earlier_scans()
        for s in scans:
            act = self.compare_menu.addAction(f"{_when(s.scanned_at)}  ({fmt_size(s.size)})")
            act.setCheckable(True)
            act.setChecked(str(s.path) == self._compare_path)
            act.triggered.connect(lambda _=False, p=str(s.path): self.compare_with(p))
        if not scans:
            none = self.compare_menu.addAction("No earlier scans yet")
            none.setEnabled(False)

    def compare_with(self, path: str | None) -> None:
        """Compare the scan shown with the earlier one saved at ``path`` (None: stop)."""
        if path is None:
            self.stop_comparing()
            return
        if self.tree is None or self.runner.is_running() or path == self._compare_path:
            return
        try:
            self._since = _when(store.read_header(Path(path)).scanned_at)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Compare", f"That earlier scan can't be read:\n\n{e}")
            return
        self._compare_path = path
        self._compare_work.cancel()
        self.info.setText(f"Loading the scan of {self._since}…")
        self.panel.changes.summary.setText(f"Loading the scan of {self._since}…")
        self.runner.start("compare-load", f"load {path}", _earlier_job, Path(path))
        self._update_earlier()
        self._update_actions()

    def _compare_again(self) -> None:
        """Work out the comparison for the tree as it is now, a slice at a time."""
        tree, then = self.tree, self._then
        if tree is None or then is None:
            return
        comparison = Comparison(tree, then, self.map.logical)
        key = _tree_key(tree)

        def done() -> None:
            self.comparison, self._compare_key = comparison, key
            self.map.set_changes(comparison)
            self.panel.set_comparison(comparison, self._since)
            change = comparison.change_in(tree.root)
            if change is None:
                text = f"Compared with the scan of {self._since}"
            elif change == 0:
                text = f"No change since {self._since}"
            else:
                more = "more" if change > 0 else "less"
                text = f"Since {self._since}: {fmt_size(abs(change))} {more} used"
            self._compare_status = (
                f"{text}  ·  red grew, blue shrank, orange is new  ·  File ▸ Stop Comparing"
            )
            self._show_item(None)

        self._compare_work.start(lambda: comparison.step(2000), done)

    def stop_comparing(self) -> None:
        """Go back to the map's usual colors."""
        self._compare_work.cancel()
        self.comparison = self._then = None
        self._compare_path = self._compare_key = None
        self._compare_status = ""
        self.map.set_changes(None)
        self.panel.set_comparison(None, "")
        self._update_earlier()
        self._show_item(None)

    def _change_text(self, item: Item) -> str | None:
        """Describe how ``item`` changed, for its hover card, or None if not comparing."""
        c = self.comparison
        if c is None or not item.is_single:
            return None
        status = (
            c.folder_status(item.dir) if item.is_folder else c.file_status(item.dir, item.index)
        )
        if status is None:
            return "can't tell: unreadable in one of the scans"
        how, change = status
        if not how:
            return f"none since {self._since}"
        if how == changes.NEW:
            return f"new since {self._since}"
        return f"{'+' if change > 0 else '−'}{fmt_size(abs(change))} since {self._since} (was {fmt_size(item.size - change)})"

    def thin_snapshots(self) -> None:
        """Remove the scanned volume's local Time Machine snapshots, after asking."""
        tree = self.tree
        vol = volumes.scanned_volume(tree.real_root) if tree is not None else None
        if vol is None or self.runner.is_running():
            return
        held = f" (up to {fmt_size(self._space.unseen)})" if self._space else ""
        answer = QMessageBox.question(
            self,
            "Free Snapshot Space",
            f"Remove the local Time Machine snapshots on {self.root_name}?\n\n"
            f"This frees the space they hold{held}, as macOS does by itself when space runs "
            "low. You lose the hourly restore points kept on this disk; backups on your backup "
            "disks aren't touched.\n\nmacOS may ask for an administrator's password.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.info.setText("Removing local Time Machine snapshots…")
        self.runner.start(
            "thin", f"thin snapshots on {vol.mount_point}", _thin_job, vol.mount_point
        )
        self._update_actions()

    def _snapshots_thinned(self, done: unseen.Thinned) -> None:
        self._unseen = None
        self._apply_view()  # Free Space grows and Not Scanned shrinks
        removed = ""
        if done.before is not None and done.after is not None:
            removed = (
                f"Removed {fmt_count(done.before - done.after, 'snapshot')} of {done.before}. "
            )
        message = f"{removed}{fmt_size(done.freed)} more is free now."
        self.info.setText(message)
        QMessageBox.information(self, "Free Snapshot Space", message)

    # Search

    def focus_search(self) -> None:
        """Go ▸ Find: put the cursor in the search field."""
        if self.on_map:
            self.search.setFocus()
            self.search.selectAll()

    def _search_again(self) -> None:
        """Search the tree as it is now: it was replaced, changed, or is counted differently."""
        self.finder.set_tree(self.tree, self.map.logical)

    def _search_started(self, query: str) -> None:
        self.panel.clear_kind()
        self._hit_pos = -1
        self._set_search_status(f"Searching for “{query}”…")
        self._update_actions()

    def _search_finished(self, matches: Matches | None) -> None:
        self._hit_pos = -1
        self.map.set_matches(matches)
        if matches is None:
            self._set_search_status("")
        elif not matches.count:
            self._set_search_status(f"Nothing is named like “{matches.query}”.")
        else:
            self._set_search_status(
                f"{fmt_count(matches.count, 'match', 'matches')} for “{matches.query}” in "
                f"{fmt_count(matches.folders, 'folder')}, {fmt_size(matches.size)}  ·  "
                "Return or ⌘G shows each, largest first"
            )
        self._update_actions()

    def _set_search_status(self, text: str) -> None:
        self._search_status = text
        self._show_item(None)

    def reveal(self, d: Dir, index: int = -1) -> None:
        """Select file ``index`` of folder ``d`` on the map (or folder ``d``, for -1).

        If it has no block big enough to see, the map first zooms into the folder holding it.
        If it's still merged into a block of small items there, it's selected without an outline.
        """
        if self.tree is None:
            return
        box = self.map.box_for(d, index)
        if box is None or box.w < 40 or box.h < 24:
            self.zoom_to((d.parent or d) if index < 0 else d)
        self.map.select_item(self._item(d, index))

    def _item(self, d: Dir, index: int) -> Item:
        """Describe file ``index`` of folder ``d`` (or folder ``d``, for -1)."""
        assert self.tree is not None
        logical = self.map.logical
        if index < 0:
            return folder_item(self.tree, d, logical)
        return file_item(self.tree, d, index, logical)

    # Coloring by kind of file

    def _set_colour_by(self, how: str) -> None:
        self.settings.colour_by = how
        self.settings.save()
        # Keep the menu's choices and the button's toggle in step, whichever was used.
        self.act_colour_folder.setChecked(how == "folder")
        self.act_colour_kind.setChecked(how == "kind")
        self.act_colour_toggle.setChecked(how == "kind")
        self._update_kinds()

    def _kinds_needed(self) -> bool:
        return self.settings.colour_by == "kind" or self.panel.showing_kinds

    def _update_kinds(self) -> None:
        """Work out the kinds for the tree as it is now, if the map or the list needs them.

        Until a new index is ready the old one stays in use, so the colors don't flicker
        after a file is trashed.
        """
        tree = self.tree
        current = self.kinds
        fresh = (
            current is not None
            and current.tree is tree
            and current.logical == self.map.logical
            and self._kinds_key == _tree_key(tree)
        )
        if tree is None:
            self._kinds_work.cancel()
            self.kinds = None
        elif not fresh and self._kinds_needed():
            index = KindIndex(tree, self.map.logical)
            key = _tree_key(tree)

            def done() -> None:
                self.kinds, self._kinds_key = index, key
                self._show_kinds()
                chosen = self.panel.kinds.chosen()
                if chosen is not None:
                    self._kind_chosen(chosen)  # light it up from the new totals

            self._kinds_work.start(lambda: index.step(2000), done)
        self._show_kinds()

    def _show_kinds(self) -> None:
        by_kind = self.settings.colour_by == "kind"
        self.map.set_kinds(self.kinds if by_kind else None)
        self.panel.set_kind_index(self.kinds)

    def _kind_chosen(self, kind: int) -> None:
        """Light up a kind of file on the map, or stop (``kind`` -1)."""
        if kind < 0 or self.kinds is None:
            if self.map.matches is not None and not self.finder.query:
                self.map.set_matches(None)
                self._set_search_status("")
            return
        self.search.clear()  # one highlighting at a time
        self.map.set_matches(KindHighlight(self.kinds, kind))
        top = self.map.top or self.kinds.tree.root
        share = self.kinds.totals(top)
        where = top.path() if top.parent else self.root_name
        self._set_search_status(
            f"{kinds.NAMES[kind]}: {fmt_size(share.sizes[kind])} of {fmt_size(share.total)} "
            f"in {where}, lit up"
        )

    # The list panel

    def _toggle_list(self, checked: bool) -> None:
        if not checked and self.panel.isVisible():
            self.settings.list_width = self.panel.width()
        self.panel.setVisible(checked)
        self.settings.show_list = checked
        self.settings.save()
        if checked:
            self._size_list()

    def _size_list(self) -> None:
        """Give the list its last width, or a third of the window up to 520 points."""
        total = self.split.width()
        if total <= 0 or not self.panel.isVisible():
            return
        width = self.settings.list_width or min(LIST_WIDTH, total // 3)
        width = max(self.panel.minimumWidth(), min(width, total - 300))
        self.split.setSizes([total - width, width])

    def _list_follows(self, top: Dir) -> None:
        """The list always shows the folder the map shows."""
        self.panel.set_scope(top)

    def _list_chosen(self, d: Dir, index: int) -> None:
        """Select the row's file on the map, and keep it in the spotlight while it's selected."""
        if self.tree is None:
            return
        self._list_choice = (d, index)
        self.map.select_item(self._item(d, index))
        self.map.set_spotlight(self._list_choice)

    def _list_hovered(self, d: Dir | None, index: int) -> None:
        """Point out the row under the mouse on the map, or the chosen row again once it's gone."""
        if d is None or self.tree is None:
            self.map.set_spotlight(self._list_choice)
            self._show_item(None)
            return
        self.map.set_spotlight((d, index))
        self.info.setText(status_text(self._item(d, index)))

    def _list_opened(self, d: Dir, index: int) -> None:
        """Double-clicking a row zooms into the file's folder; the list follows."""
        self.zoom_to(d)
        self._list_chosen(d, index)

    def _list_context(self, d: Dir, index: int, pos: QPoint) -> None:
        self._list_chosen(d, index)
        item = self.map.selected
        if item is not None:
            self._on_context(item, pos)

    def find_next(self, step: int = 1) -> None:
        """Show the next match (or the previous one, for ``step`` -1), largest first."""
        matches = self.finder.finish_now()
        if matches is None or not matches.hits or self.tree is None:
            return
        self._hit_pos = (self._hit_pos + step) % len(matches.hits)
        hit = matches.hits[self._hit_pos]
        self.reveal(hit.dir, hit.index)
        which = f"{self._hit_pos + 1:,} of {matches.count:,}"
        if matches.count > len(matches.hits):
            which += f" (the {len(matches.hits):,} largest can be shown)"
        path = hit.dir.path() if hit.is_folder else join(hit.dir.path(), [hit.name()])
        # After selecting, which shows the selected item: this line says which match it is.
        self.info.setText(f"Match {which}: {path}  ·  {fmt_size(hit.size)}")

    def show_unseen(self) -> None:
        """Explain the space this scan of a whole volume couldn't see."""
        if self.tree is None:
            return
        report = unseen.explain(self.tree, self._denied)
        if report is None:
            return
        dialog = UnseenDialog(report, self.root_name, self)
        dialog.adminRequested.connect(self.admin_scan)
        dialog.lockedRequested.connect(self.admin_scan_locked)
        dialog.thinRequested.connect(self.thin_snapshots)
        self._dialog = dialog
        dialog.open()

    def show_help(self) -> None:
        """Help ▸ DiskMap Help: the User Guide, in a window beside the map."""
        from .help_viewer import show_user_guide

        self._help = show_user_guide(self)

    def show_about(self) -> None:
        """DiskMap ▸ About DiskMap."""
        QMessageBox.about(
            self,
            "About DiskMap",
            f"<b>DiskMap</b> {APP_VERSION}<br><br>See where disk space goes, as a zoomable map "
            "of nested blocks.<br><br>DiskMap never changes your files. Its only change is "
            "Move to Trash, after asking.",
        )

    # What's shown around the map

    def _show_location(self, d: Dir | None) -> None:
        self._update_actions()
        if d is None:
            self.crumb.setText("")
            return
        chain = ancestors(d)
        self._render_crumb()
        self.setWindowTitle(f"DiskMap — {self.root_name if len(chain) == 1 else d.name}")

    def _render_crumb(self) -> None:
        """Show the path to the folder on the map, leaving out middle folders if it's too long.

        The folders shown stay clickable; "…" stands for the ones left out. With the folder's
        small items open, they come last ("Projects › 23 small items"), and the folder is a link
        back to all of it.
        """
        d = self.map.top
        if d is None:
            self.crumb.setText("")
            return
        chain = ancestors(d)
        names = [self.root_name if i == 0 else c.name for i, c in enumerate(chain)]
        size = d.logical_size if self.map.logical else d.size
        if self.map.small_only:
            names.append(fmt_count(self.map.small_only, "small item"))
            root = self.map.ensure_layout()
            size = root.size if root is not None else size
        count = len(names)
        size_text = f"({fmt_size(size)})"
        room = self.crumb.contentsRect().width()
        plain, bold = self.crumb.fontMetrics(), QFontMetrics(_bold(self.crumb.font()))
        sep = "  ›  "

        def width(shown: list[int | None]) -> int:
            text = sep.join("…" if i is None else names[i] for i in shown[:-1])
            last = shown[-1]
            here = bold.horizontalAdvance(names[last] if last is not None else "")
            rest = plain.horizontalAdvance(text + sep if len(shown) > 1 else "")
            return rest + here + plain.horizontalAdvance("   " + size_text)

        # Leave out folders from just below the top, keeping the top, the parent and the folder.
        shown: list[int | None] = list(range(count))
        gone = 0
        while width(shown) > room and count - gone > 3:
            gone += 1
            shown = [0, None, *range(1 + gone, count)]
        if width(shown) > room and count > 2:
            shown = [None, count - 1]  # the folder alone
        parts = []
        for i in shown[:-1]:
            if i is None:
                parts.append("…")
            else:  # a folder: its link is its place in ancestors(), as _on_crumb expects
                parts.append(
                    f"<a href='{i}' style='text-decoration:none'>{html.escape(names[i])}</a>"
                )
        here = html.escape(names[count - 1])
        self.crumb.setText(sep.join([*parts, f"<b>{here}</b>"]) + f"&nbsp;&nbsp;&nbsp;{size_text}")
        self.crumb.setToolTip(d.path() if None in shown else "")

    def _show_item(self, item: Item | None) -> None:
        if item is None:
            item = self.map.selected
        if self.runner.is_running() and self._scanner is not None:
            return  # the scan's progress owns the status bar
        self.info.setText(
            status_text(item)
            if item is not None
            else self._search_status or self._compare_status or self._summary
        )

    def _on_selection(self, item: Item | None) -> None:
        choice = self._list_choice
        if choice is not None and (item is None or (item.dir, item.index) != choice):
            # Something else was selected, on the map: the list's choice is over.
            self._list_choice = None
            self.map.set_spotlight(None)
            self.panel.clear_choice()
        self._update_actions()
        self._show_item(item)

    def show_summary(self, show: bool = True) -> None:
        """Describe the scan being shown in the status bar (or just work it out, if not ``show``)."""
        tree = self.tree
        if tree is None:
            self._summary = ""
            self._locked = []
            self._denied = []
            if show:
                self.info.setText("")
            self._update_actions()
            return
        when = time.strftime("%-d %b %Y %H:%M", time.localtime(tree.scanned_at))
        parts = [
            f"Scanned {when} in {tree.elapsed:.0f} s",
            fmt_count(tree.root.count, "file"),
        ]
        vol = volumes.scanned_volume(tree.real_root)
        if vol is not None and tree.root.size > vol.used:
            parts.append(f"{fmt_size(tree.root.size - vol.used)} counted more than once (clones)")
        elif vol is not None:
            parts.append(f"{fmt_size(vol.used - tree.root.size)} not seen")
        denied = self._denied = tree.denied()
        self._unseen = None
        self._locked = access.locked(denied)
        if denied:
            parts.append(f"{fmt_count(len(denied), 'folder')} couldn't be read")
        copies, shared = tree.clones.counted_once()
        if copies:
            parts.append(f"{fmt_size(shared)} in clones counted once")
        self._summary = "  ·  ".join(parts)
        if show:
            self.info.setText(self._summary)
        self._update_actions()  # the locked folders may have changed

    def refresh_access(self) -> None:
        """Show whether the app has Full Disk Access."""
        fda = access.full_disk_access()
        self.fda_label.setText(
            {True: "Full Disk Access: on", False: "Full Disk Access: off", None: ""}[fda]
        )
        self.fda_button.setVisible(fda is False)

    def _on_app_state(self, state: Qt.ApplicationState) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            self.refresh_access()

    def _toggle_logical(self, checked: bool) -> None:
        self.map.logical = checked
        if self.tree is not None:
            self.map.set_tree(self.tree, self.map.top)
            self._search_again()
