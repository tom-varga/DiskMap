"""The main window: the home page, a scan's progress, or the map with its bar and status bar.

It's put together from the parts in :mod:`diskmap.gui.window`, one per job; this module makes it,
its menus and status bar, and keeps its commands enabled or not.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QGuiApplication,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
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
from .. import basket, cleanup, finder, growth
from ..layout import ignore
from ..layout import treemap as tm
from ..layout.changes import Comparison
from ..layout.kinds import KindIndex
from ..scan import access, cloud, store, unseen, volumes, walker
from ..scan.duplicates import DuplicateFinder
from ..scan.online import ONLINE_ONLY
from ..scan.tree import Dir, Tree
from ..settings import Settings
from ..units import fmt_count, fmt_size
from .action_button import ActionButton, set_short_text
from .compare_bar import CompareBar
from .elided_label import ElidedLabel
from .find import Finder, SearchField
from .home import HomePage
from .items import (
    Item,
    status_text,
)
from .jobs import JobRunner
from .list_panel import ListPanel
from .map_view import MapView
from .preferences import PreferencesDialog
from .progress import ProgressPage
from .quick_look import QuickLook
from .slices import Sliced
from .window.base import LOCKED_TEXT, WAITING_FOR_PASSWORD
from .window.baskets import Baskets
from .window.caches import CleaningCaches
from .window.compare import Comparing
from .window.duplicates import DuplicatesParts
from .window.item_actions import ItemActions, _package_holding
from .window.kinds import Kinds, _tree_key
from .window.listing import Listing
from .window.navigation import Navigation
from .window.scanning import Scanning
from .window.search import Searching
from .window.space import Space
from .window.updates import Updates

log = logging.getLogger("diskmap.gui")

__all__ = ["WAITING_FOR_PASSWORD", "MainWindow"]

#: The block kind for another volume in the container, by its APFS role.
_VOLUME_KINDS = {"System": tm.SYSTEM, "VM": tm.SWAP}


class MainWindow(
    Scanning,
    Navigation,
    ItemActions,
    Space,
    DuplicatesParts,
    CleaningCaches,
    Baskets,
    Comparing,
    Searching,
    Kinds,
    Listing,
    Updates,
):
    """The home page, a scan in progress, or a scan's map, with the menus for all three."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DiskMap")
        self.resize(1400, 900)
        self.tree: Tree | None = None
        self.root_name = ""
        #: While iCloud Drive is shown: whether file lengths were shown before it.
        self._sizes_before: bool | None = None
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
        #: What cleaning the caches ticked would do, once checked, until it's been asked about.
        self._clean_plan: cleanup.Plan | None = None
        #: The cleanup basket of each disk or folder, by its real root.
        self._baskets: dict[str, basket.Basket] = {}
        #: What moving the basket would do, once checked, until it's been asked about.
        self._basket_plan: basket.Plan | None = None
        #: What's being moved from the basket.
        self._basket_moving: list[basket.Held] = []
        #: The line under What Changed to show once its scan has loaded.
        self._growth_wanted: growth.Growth | None = None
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
        self.search.returnPressed.connect(self.search_now)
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
        self.compare_bar = CompareBar()
        self.compare_bar.stopRequested.connect(self.stop_comparing)
        layout.addWidget(self.compare_bar)
        self.panel = ListPanel()
        self.panel.fileChosen.connect(self._list_chosen)
        self.panel.fileHovered.connect(self._list_hovered)
        self.panel.fileOpened.connect(self._list_opened)
        self.panel.contextRequested.connect(self._list_context)
        self.panel.kindChosen.connect(self._kind_chosen)
        self.panel.kindsWanted.connect(self._update_kinds)
        self.panel.compareRequested.connect(self.compare_with)
        self.panel.trashRequested.connect(self.move_to_trash)
        self.finder.current_folder = lambda: self.map.top
        self.finder.mode = self.settings.search_scope
        self.panel.set_search_scope(self.settings.search_scope)
        self.panel.searchModeChanged.connect(self._search_scope_changed)
        self.panel.clonesRequested.connect(self.replace_with_clones)
        self.panel.caches.cleanRequested.connect(self.clean_caches)
        self.panel.basket.moveRequested.connect(self.move_basket)
        self.panel.basket.takeOutRequested.connect(self.take_out)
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
        self.home.growthRequested.connect(self.show_growth)
        self.progress = ProgressPage()
        self.progress.cancelRequested.connect(self.stop_scan)
        self.pages = QStackedWidget()
        for page in (self.home, self.progress, self.map_page):
            self.pages.addWidget(page)
        self.setCentralWidget(self.pages)

        self.info = ElidedLabel()
        self.statusBar().addWidget(self.info, 1)
        self.basket_button = QPushButton()
        self.basket_button.setToolTip("Show what's in the cleanup basket")
        self.basket_button.clicked.connect(lambda: self.show_basket())
        self.basket_button.hide()
        self.statusBar().addPermanentWidget(self.basket_button)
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
        self.act_basket_item = a("Add to Basket", "Ctrl+B", self.toggle_basket)
        self.act_find_duplicates = a("Find Duplicates…", None, self.find_duplicates)
        self.item_actions = [self.act_quick_look, self.act_open_item, self.act_reveal, self.act_copy_path, None, self.act_rescan_folder, self.act_find_duplicates, self.act_ignore_folder, self.act_ignore_name, None, self.act_basket_item, self.act_trash]  # fmt: skip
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
        self.act_caches = a("Caches to Clean Up", None, self.show_caches)
        self.act_basket = a("Cleanup Basket", "Ctrl+Shift+B", self.show_basket)
        view = self._menu("&View", [self.act_logical, self.act_hide_ignored, None])
        colour_by = view.addMenu("Color By")
        colour_by.addActions([self.act_colour_folder, self.act_colour_kind])
        view.addSeparator()
        view.addActions([self.act_show_list, self.act_basket, self.act_caches, self.act_unseen])
        view.addSeparator()
        view.addAction(self.act_settings)

        self.act_help = a("DiskMap Help", QKeySequence.StandardKey.HelpContents, self.show_help)
        self.act_about = a("About DiskMap", None, self.show_about)
        self.act_about.setMenuRole(QAction.MenuRole.AboutRole)
        self.act_updates = a("Check for Updates…", None, self.check_for_updates)
        # In the app menu, under About, as in other Mac apps.
        self.act_updates.setMenuRole(QAction.MenuRole.ApplicationSpecificRole)
        self._menu("&Help", [self.act_help, self.act_updates, self.act_about])
        self._build_updates()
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
            (self.act_caches, on_map),
            (self.act_basket, on_map),
            (self.act_find, on_map),
            (self.act_find_next, on_map and bool(self.finder.query)),
            (self.act_find_previous, on_map and bool(self.finder.query)),
        ):
            act.setEnabled(on)
        self.panel.caches.set_busy(busy)
        self.panel.basket.set_busy(busy)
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
        self._update_basket_action(item, trashable)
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

    # Ignore list, extra blocks and settings

    def _apply_view(self) -> None:
        """Rebuild what the map leaves out and shows beside the root, for the current tree."""
        tree = self.tree
        if tree is not None:
            cloud.add_labels(tree)
        hidden = (
            ignore.build(self.settings.ignore, tree)
            if self.settings.hide_ignored
            else ignore.NOTHING
        )
        self._space = unseen.space(tree) if tree is not None else None
        self.panel.set_tree(tree, self.map.logical, hidden)
        self._show_basket()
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
                *(
                    tm.Extra(_VOLUME_KINDS.get(o.role, tm.VOLUME), o.name, o.size)
                    for o in sp.others
                ),
            ]
        self.map.set_view(hidden, extras)
        self._update_actions()

    def _change_settings(self, settings: Settings) -> None:
        if self.settings.keep_earlier_scans and not settings.keep_earlier_scans:
            freed = store.remove_history()
            self.home.refresh()  # there may be nothing to compare with now
            self.info.setText(f"Deleted the earlier scans kept ({fmt_size(freed)}).")
        self.settings = settings
        settings.save()
        self.act_hide_ignored.setChecked(settings.hide_ignored)
        self._apply_view()
        self._follow_update_setting()

    def _toggle_hide_ignored(self, checked: bool) -> None:
        self.settings.hide_ignored = checked
        self._change_settings(self.settings)

    def show_settings(self) -> None:
        """Open the Settings window."""
        dialog = PreferencesDialog(self.settings, self)
        dialog.accepted.connect(lambda: self._change_settings(dialog.result_settings()))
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
            "of nested blocks.<br><br>Created by Tom Varga, with contributions from Alexander Varga."
            "<br><a href='https://github.com/tom-varga/DiskMap'>github.com/tom-varga/DiskMap</a>"
            "<br><br>DiskMap never changes your files on its own: "
            "it asks before moving anything to the Trash, removing local snapshots or replacing "
            "copies with clones.<br><br>Free software under the MIT license. It uses Qt and "
            "PySide6 under the LGPL; the licenses are in the app's Resources/licenses folder.",
        )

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
        in_cloud = cloud.is_cloud(tree.real_root)
        if in_cloud:
            parts.append(
                f"{fmt_size(tree.root.logical_size)} in iCloud Drive, "
                f"{fmt_size(tree.root.size)} of it on this Mac"
            )
            unknown = [d for d in denied if d.error == ONLINE_ONLY]
            denied = [d for d in denied if d.error != ONLINE_ONLY]
            if unknown:
                parts.append(f"{fmt_count(len(unknown), 'folder')} online only, size unknown")
        self._unseen = None
        self._locked = access.locked(self._denied)
        if denied:
            parts.append(f"{fmt_count(len(denied), 'folder')} couldn't be read")
        copies, shared = tree.clones.counted_once()
        if copies:
            parts.append(f"{fmt_size(shared)} in clones counted once")
        if in_cloud:
            parts.append("Photos, backups and messages in iCloud aren't included")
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
            self._apply_view()  # the list and the basket count the same way
            if self._then is not None:
                self._compare_again()
            self._search_again()
