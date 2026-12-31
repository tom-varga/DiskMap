"""The cleanup basket: collecting items while looking around, then moving them to the Trash."""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox

from ... import basket, cleanup
from ...basket import Basket, Held
from ...scan.tree import Tree
from ...units import fmt_count, fmt_size
from ..items import Item, title
from ..jobs import JobContext
from .base import WindowBase
from .caches import left_showing

TITLE = "Move Basket to Trash"
#: Items named in the question before "and … more".
NAMED = 10


def _plan_job(ctx: JobContext, tree: Tree, items: list[Held]) -> basket.Plan:
    return basket.plan(tree, items)


def _move_job(ctx: JobContext, tree: Tree, items: list[Held]) -> list[cleanup.Outcome]:
    return basket.move(tree, items, lambda: ctx.cancelled)


class Baskets(WindowBase):
    """The main window's cleanup basket: one for each disk or folder, until DiskMap quits.

    Moving it goes like cleaning caches: a job checks the items on the disk, then DiskMap asks,
    then another job moves them.
    """

    def _basket(self) -> Basket:
        root = self.tree.real_root if self.tree is not None else ""
        return self._baskets.setdefault(root, Basket())

    def toggle_basket(self) -> None:
        """Item ▸ Add to Basket, or Take Out of Basket if the selected item is in it."""
        item = self.map.selected
        if item is None or not self.act_basket_item.isEnabled():
            return
        held = self._basket()
        if item.path in held:
            held.take_out(item.path)
            text = f"Took {title(item)} out of the basket."
        else:
            held.add(item.path, item.is_folder)
            text = f"Added {title(item)} to the basket. Nothing is moved until you say so."
        self._show_basket()
        self.info.setText(text)

    def take_out(self, path: str | None) -> None:
        """Take ``path`` out of the basket (None: everything)."""
        if self.runner.is_running():
            return
        if path is None:
            self._basket().clear()
        else:
            self._basket().take_out(path)
        self._show_basket()

    def show_basket(self) -> None:
        """View ▸ Cleanup Basket: open the list at its Basket tab."""
        if not self.act_show_list.isChecked():
            self.act_show_list.trigger()
        self.panel.tabs.setCurrentWidget(self.panel.basket)

    def _show_basket(self) -> None:
        """Show the basket as it is now, in its tab, the status bar and the Item menu."""
        held = self._basket().held(self.tree) if self.tree is not None else []
        self.panel.set_basket(held, self.map.logical)
        size = fmt_size(sum(i.size(self.map.logical) for i in held))
        self.basket_button.setText(f"Basket: {fmt_count(len(held), 'item')}, {size}")
        self.basket_button.setVisible(bool(held))
        self._update_actions()

    def _update_basket_action(self, item: Item | None, allowed: bool) -> None:
        """Name the Item menu's command after what it would do to ``item``."""
        path = item.path if item is not None and item.is_single else ""
        held = self._basket()
        holder = held.holder(path) if path else None
        if holder is not None:
            name = holder.rpartition("/")[2]
            self.act_basket_item.setText(f"In the Basket With “{name}”")
        else:
            self.act_basket_item.setText("Take Out of Basket" if path in held else "Add to Basket")
        self.act_basket_item.setEnabled(allowed and holder is None)

    def move_basket(self) -> None:
        """Move everything in the basket to the Trash, after checking it and asking."""
        if self.tree is None or self.runner.is_running():
            return
        held = self._basket().held(self.tree)
        if not held:
            return
        self.info.setText(f"Checking {fmt_count(len(held), 'item')}…")
        self.runner.start("basket-check", "check basket", _plan_job, self.tree, held)
        self._update_actions()

    def _ask_to_move(self, plan: basket.Plan) -> None:
        """Ask about what the check found can go, then move it."""
        if self.tree is None or self.runner.is_running():
            return
        left = "\n".join(cleanup.list_left(plan.left, noun="item"))
        if not plan.ready:
            QMessageBox.information(self, TITLE, f"None of these can be moved:\n\n{left}")
            return
        largest = sorted(plan.ready, key=lambda i: i.size(self.map.logical), reverse=True)
        names = [f"• {i.name} ({fmt_size(i.size(self.map.logical))})" for i in largest[:NAMED]]
        if len(largest) > NAMED:
            names.append(f"• … and {fmt_count(len(largest) - NAMED, 'more item')}")
        text = (
            f"Move {fmt_count(len(plan.ready), 'item')} to the Trash?\n\n"
            + "\n".join(names)
            + "\n\n"
            f"Emptying the Trash then frees about {fmt_size(plan.frees)}. "
        )
        if plan.in_cloud:
            text += "Items in iCloud Drive will go from your other devices too. "
        text += "You can put them back from the Trash."
        if left:
            text += f"\n\nLeft as they are:\n{left}"
        answer = QMessageBox.question(
            self,
            TITLE,
            text,
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Yes,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.show_summary()
            return
        self.info.setText(f"Moving {fmt_count(len(plan.ready), 'item')} to the Trash…")
        self._basket_moving = plan.ready
        self.runner.start("basket", "move basket", _move_job, self.tree, plan.ready)
        self._update_actions()

    def _basket_moved(self, outcomes: list[cleanup.Outcome]) -> None:
        tree = self.tree
        if tree is None:
            return
        done = {o.path for o in outcomes if o.reason is None}
        gone = [i for i in self._basket_moving if i.path in done]
        self._basket_moving = []
        freed = 0

        def change() -> None:
            nonlocal freed
            freed = basket.forget(tree, gone)

        folders = [i.dir for i in gone if i.is_folder]
        self.map.select(None)
        self._change_keeping_place(tree, change, left_showing(self.map.top, folders))
        self.info.setText(
            f"Moved {fmt_count(len(gone), 'item')} to the Trash. Emptying the Trash frees "
            f"about {fmt_size(freed)}."
        )
        failed = [(o.path, o.reason) for o in outcomes if o.reason is not None]
        if failed:
            QMessageBox.warning(
                self,
                TITLE,
                f"{fmt_count(len(failed), 'item')} couldn't be moved:\n\n"
                + "\n".join(cleanup.list_left(failed, noun="item")),
            )
