"""Moving around the map, and the bar above it: the path, and fitting its buttons."""

from __future__ import annotations

import html

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import (
    QFont,
    QFontMetrics,
)

from ...layout import treemap as tm
from ...scan.tree import Dir
from ...units import fmt_count, fmt_size
from ..action_button import ActionButton
from ..items import (
    Item,
    file_item,
    folder_item,
)
from .base import CRUMB_ROOM, WindowBase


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


class Navigation(WindowBase):
    """The main window's moving around, and the bar above the map."""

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

    def _show_location(self, d: Dir | None) -> None:
        self._update_actions()
        if d is None:
            self.crumb.setText("")
            return
        chain = ancestors(d)
        self._render_crumb()
        self.setWindowTitle(f"DiskMap — {self.root_name if len(chain) == 1 else d.shown_name}")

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
        names = [self.root_name if i == 0 else c.shown_name for i, c in enumerate(chain)]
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
