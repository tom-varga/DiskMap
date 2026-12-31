"""Acting on the selected item: its menu, Quick Look, Copy Path, Move to Trash, ignoring."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint
from PySide6.QtGui import (
    QGuiApplication,
)
from PySide6.QtWidgets import (
    QMenu,
    QMessageBox,
)

from ... import finder
from ...layout.kinds import package_of
from ...scan import cloud
from ...scan.tree import Dir
from ...units import fmt_size
from ..items import (
    Item,
    title,
)
from .base import WindowBase
from .navigation import ancestors


def _package_holding(item: Item | None) -> Dir | None:
    """Return the app or library ``item`` is inside, if any: nothing in one may be trashed.

    Removing one file from inside could break the app or damage the library. The package itself
    (the whole app or library) can still be trashed.
    """
    if item is None or not item.is_single or (item.is_folder and item.dir.parent is None):
        return None
    return package_of(item.dir.parent if item.is_folder and item.dir.parent else item.dir)


class ItemActions(WindowBase):
    """The main window's actions on the selected item."""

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
        shared = (
            "It's in iCloud Drive, so it will go from your other devices too. "
            if cloud.holds(item.real_path)
            else ""
        )
        answer = QMessageBox.question(
            self,
            "Move to Trash",
            f"Move the {what} “{title(item)}” ({fmt_size(item.size)}) to the Trash?\n\n"
            f"{item.real_path}\n\n{shared}You can put it back from the Trash.",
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
