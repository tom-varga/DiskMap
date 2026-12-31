"""Comparing the scan shown with an earlier one."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtWidgets import (
    QMessageBox,
)

from ...growth import Growth
from ...layout import changes
from ...layout.changes import Comparison
from ...scan import store
from ...scan.tree import Tree
from ...units import fmt_size
from ..items import (
    Item,
)
from ..jobs import JobContext
from .base import WindowBase
from .kinds import _tree_key


def _earlier_job(ctx: JobContext, path: Path) -> Tree:
    return store.load(path)


def _when(t: float) -> str:
    return time.strftime("%-d %b %Y %H:%M", time.localtime(t))


class Comparing(WindowBase):
    """The main window's comparing with an earlier scan."""

    def _earlier_scans(self) -> list[store.Saved]:
        return store.list_history(self.tree.real_root) if self.tree is not None else []

    def _update_earlier(self) -> None:
        scans = [
            (f"{_when(s.scanned_at)}  ·  {fmt_size(s.size)}", str(s.path))
            for s in self._earlier_scans()
        ]
        self.panel.set_earlier(scans, self._compare_path)
        comparing = self._then is not None or self._compare_path is not None
        self.act_stop_comparing.setEnabled(comparing)
        self.compare_bar.setVisible(comparing)
        # The map isn't colored by kind while comparing, so a click on the button turns it on.
        self.act_colour_toggle.setChecked(self.settings.colour_by == "kind" and not comparing)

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
        self.compare_bar.text.setText(f"Loading the scan of {self._since}…")
        self.panel.changes.summary.setText(f"Loading the scan of {self._since}…")
        self.runner.start("compare-load", f"load {path}", _earlier_job, Path(path))
        self._update_earlier()
        self._update_actions()

    def show_growth(self, wanted: Growth) -> None:
        """Open the scan a line under What Changed is about, showing what changed on the map."""
        if not self.runner.is_running():
            self._growth_wanted = wanted  # shown once the scan has loaded: see _on_finished
            self.open_path(wanted.display_root)

    def _show_growth(self, wanted: Growth) -> None:
        tree = self.tree
        if tree is None or (tree.real_root, tree.scanned_at) != (
            wanted.real_root,
            wanted.scanned_at,
        ):
            return  # the saved scan couldn't be read, so it's being made again
        where = tree.find(wanted.where) if wanted.where else None
        if where is not None:
            self.zoom_to(where)
        if not self.act_show_list.isChecked():
            self.act_show_list.trigger()
        self.panel.tabs.setCurrentWidget(self.panel.changes)
        self.compare_with(wanted.then_path)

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
            self._compare_status = f"{text}  ·  red grew, blue shrank, orange is new"
            self.compare_bar.text.setText(f"Showing what changed.  {text}")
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
        sign = "+" if change > 0 else "−"
        was = fmt_size(item.size - change)
        return f"{sign}{fmt_size(abs(change))} since {self._since} (was {was})"
