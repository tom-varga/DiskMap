"""The list panel beside the map: showing it, and what its rows do to the map."""

from __future__ import annotations

from PySide6.QtCore import QPoint

from ...scan.tree import Dir
from ..items import (
    status_text,
)
from .base import LIST_WIDTH, WindowBase


class Listing(WindowBase):
    """The main window's list panel."""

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
