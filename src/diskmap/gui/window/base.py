"""What the parts of the main window share: its state, for the type checker, and a few constants.

:class:`~diskmap.gui.main_window.MainWindow` is put together from the classes in this package, one
per job (scanning, moving around, search, comparing, duplicates and so on), each a subclass of
:class:`WindowBase`. ``MainWindow.__init__`` makes the state; the declarations here only tell the
type checker about it, and about the methods one part calls on another.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QMainWindow

if TYPE_CHECKING:
    from collections.abc import Callable

    from PySide6.QtCore import QPoint, QTimer
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import (
        QDialog,
        QHBoxLayout,
        QLabel,
        QMenu,
        QPushButton,
        QSplitter,
        QStackedWidget,
        QWidget,
    )

    from ... import basket, cleanup, clonify, growth
    from ...layout.changes import Comparison
    from ...layout.kinds import KindIndex
    from ...scan import access, unseen, walker
    from ...scan.duplicates import Copy, DuplicateFinder, Duplicates
    from ...scan.tree import Dir, Tree
    from ...settings import Settings
    from ..action_button import ActionButton
    from ..compare_bar import CompareBar
    from ..elided_label import ElidedLabel
    from ..find import Finder, SearchField
    from ..home import HomePage
    from ..items import Item
    from ..jobs import JobRunner
    from ..list_panel import ListPanel
    from ..map_view import MapView
    from ..progress import ProgressPage
    from ..quick_look import QuickLook
    from ..slices import Sliced

#: Room the bar keeps for the path above the map before its buttons take their short labels.
CRUMB_ROOM = 300
#: The list panel's width the first time it's shown, at most.
LIST_WIDTH = 520
WAITING_FOR_PASSWORD = "Waiting for an administrator's password…"
LOCKED_TEXT = "Scan Locked Folders as Administrator…"


class WindowBase(QMainWindow):
    """The main window's state and shared methods, as the type checker sees them."""

    if TYPE_CHECKING:
        tree: Tree | None
        root_name: str
        _sizes_before: bool | None
        _target: tuple[str, str] | None
        _scanner: (
            walker.Scanner | access.AdminScan | access.AdminFolderScan | DuplicateFinder | None
        )
        _summary: str
        _history: list[Dir]
        _history_pos: int
        _unsaved: bool
        _rescanning: Dir | None
        _locked: list[Dir]
        _denied: list[Dir]
        _unseen: tuple[float, unseen.Unseen | None] | None
        _filling: list[Dir] | None
        preview: QuickLook
        _return_to: QWidget | None
        _clean_plan: cleanup.Plan | None
        _baskets: dict[str, basket.Basket]
        _basket_plan: basket.Plan | None
        _basket_moving: list[basket.Held]
        _growth_wanted: growth.Growth | None
        _load_failed: bool
        settings: Settings
        _space: unseen.Space | None
        _dialog: QDialog | None
        _help: QDialog | None
        map: MapView
        home_button: ActionButton
        back_button: ActionButton
        forward_button: ActionButton
        crumb: QLabel
        bar: QWidget
        _bar_layout: QHBoxLayout
        rescan_button: ActionButton
        admin_button: ActionButton
        locked_button: ActionButton
        search: SearchField
        kind_button: ActionButton
        list_button: ActionButton
        finder: Finder
        _search_status: str
        _hit_pos: int
        map_page: QWidget
        panel: ListPanel
        comparison: Comparison | None
        _then: Tree | None
        _compare_path: str | None
        _since: str
        _compare_key: tuple[int, int, int] | None
        _compare_work: Sliced
        _compare_status: str
        kinds: KindIndex | None
        _kinds_work: Sliced
        _kinds_key: tuple[int, int, int] | None
        _list_choice: tuple[Dir, int] | None
        split: QSplitter
        home: HomePage
        progress: ProgressPage
        pages: QStackedWidget
        info: ElidedLabel
        fda_label: QLabel
        fda_button: QPushButton
        basket_button: QPushButton
        runner: JobRunner
        _progress: QTimer
        compare_menu: QMenu
        item_actions: list[QAction | None]
        act_open: QAction
        act_startup: QAction
        act_rescan: QAction
        act_admin: QAction
        act_admin_locked: QAction
        act_stop: QAction
        act_stop_comparing: QAction
        compare_bar: CompareBar
        act_home: QAction
        act_back: QAction
        act_forward: QAction
        act_up: QAction
        act_into: QAction
        act_top: QAction
        act_small: QAction
        act_find: QAction
        act_find_next: QAction
        act_find_previous: QAction
        act_quick_look: QAction
        act_open_item: QAction
        act_reveal: QAction
        act_copy_path: QAction
        act_rescan_folder: QAction
        act_ignore_folder: QAction
        act_ignore_name: QAction
        act_trash: QAction
        act_basket_item: QAction
        act_basket: QAction
        act_find_duplicates: QAction
        act_logical: QAction
        act_updates: QAction
        act_hide_ignored: QAction
        act_unseen: QAction
        act_settings: QAction
        act_colour_folder: QAction
        act_colour_kind: QAction
        act_colour_toggle: QAction
        act_show_list: QAction
        act_caches: QAction
        act_help: QAction
        act_about: QAction

        # Methods one part calls on another, each defined in one part or in MainWindow, where its
        # docstring is.

        def _apply_view(self) -> None: ...

        def _ask_to_clean(self, plan: cleanup.Plan) -> None: ...

        def _ask_to_move(self, plan: basket.Plan) -> None: ...

        def _basket_moved(self, outcomes: list[cleanup.Outcome]) -> None: ...

        def _caches_cleaned(self, outcomes: list[cleanup.Outcome]) -> None: ...

        def _change_keeping_place(
            self, tree: Tree, change: Callable[[], None], fallback: Dir | None = None
        ) -> None: ...

        def _change_settings(self, settings: Settings) -> None: ...

        def _change_text(self, item: Item) -> str | None: ...

        def _clones_done(
            self, outcomes: list[clonify.Outcome], fresh: list[tuple[str, Tree]]
        ) -> None: ...

        def _compare_again(self) -> None: ...

        def _duplicates_found(self, found: Duplicates) -> None: ...

        def _item(self, d: Dir, index: int) -> Item: ...

        def _on_context(self, item: Item, pos: QPoint) -> None: ...

        def _save(self) -> None: ...

        def _search_again(self) -> None: ...

        def _set_search_status(self, text: str) -> None: ...

        def _show_basket(self) -> None: ...

        def _show_growth(self, wanted: growth.Growth) -> None: ...

        def _show_item(self, item: Item | None) -> None: ...

        def _show_page(self, page: QWidget) -> None: ...

        def _snapshots_thinned(self, done: unseen.Thinned) -> None: ...

        def _update_actions(self) -> None: ...

        def _zoom_target(self, item: Item) -> Dir | None: ...

        def admin_scan(self) -> None: ...

        def admin_scan_locked(self) -> None: ...

        def go_home(self) -> None: ...

        def open_path(self, path: str, rescan: bool = False) -> None: ...

        @property
        def on_map(self) -> bool: ...

        def replace_with_clones(self, copies: list[Copy], keep: Copy | None) -> None: ...

        def reveal(self, d: Dir, index: int = -1) -> None: ...

        def show_summary(self, show: bool = True) -> None: ...

        def show_unseen(self) -> None: ...

        def stop_comparing(self) -> None: ...

        def zoom_to(self, d: Dir, record: bool = True) -> None: ...
