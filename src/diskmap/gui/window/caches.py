"""Cleaning caches: build folders, tools' caches and agents' worktrees, ticked in the list."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QMessageBox,
)

from ... import cleanup
from ...layout.caches import WORKTREE, Cache, within
from ...scan.tree import Dir, Tree
from ...units import fmt_count, fmt_size
from ..jobs import JobContext
from .base import WindowBase

TITLE = "Clean Up Caches"


def _plan_job(ctx: JobContext, tree: Tree, chosen: list[Cache]) -> cleanup.Plan:
    return cleanup.plan(tree, chosen)


def _clean_job(ctx: JobContext, tree: Tree, caches: list[Cache]) -> list[cleanup.Outcome]:
    return cleanup.clean(tree, caches, lambda: ctx.cancelled)


class CleaningCaches(WindowBase):
    """The main window's cleaning of caches.

    First a job checks what's ticked on the disk, then DiskMap asks, then another job moves it.
    """

    def show_caches(self) -> None:
        """View ▸ Caches to Clean Up: open the list at its Caches tab."""
        if not self.act_show_list.isChecked():
            self.act_show_list.trigger()
        self.panel.tabs.setCurrentWidget(self.panel.caches)

    def clean_caches(self, chosen: list[Cache]) -> None:
        """Move the ``chosen`` caches to the Trash, after checking them and asking."""
        if self.tree is None or self.runner.is_running() or not chosen:
            return
        self.info.setText(f"Checking {fmt_count(len(chosen), 'folder')}…")
        self.runner.start("clean-check", "check caches", _plan_job, self.tree, chosen)
        self._update_actions()

    def _ask_to_clean(self, plan: cleanup.Plan) -> None:
        """Ask about what the check found can go, then move it."""
        if self.tree is None or self.runner.is_running():
            return
        left = "\n".join(cleanup.list_left(plan.left))
        if not plan.ready:
            QMessageBox.information(self, TITLE, f"None of these can be cleaned:\n\n{left}")
            return
        text = (
            f"Move {fmt_count(len(plan.ready), 'folder')} to the Trash?\n\nEmptying the "
            f"Trash then frees about {fmt_size(plan.frees)}. The tools that made them make them again when needed, which can take a "
            "while. Stop any builds first. You can put them back from the Trash."
        )
        worktrees = sum(1 for c in plan.ready if c.rule is WORKTREE)
        if worktrees:
            text += (
                f"\n\n{fmt_count(worktrees, 'worktree')} will go. Everything in them is "
                "committed, and the commits stay in the repository, but files git ignores, such "
                "as .env, go too."
            )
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
        self.info.setText(f"Moving {fmt_count(len(plan.ready), 'folder')} to the Trash…")
        self.runner.start("clean", "clean caches", _clean_job, self.tree, plan.ready)
        self._update_actions()

    def _caches_cleaned(self, outcomes: list[cleanup.Outcome]) -> None:
        tree = self.tree
        if tree is None:
            return
        gone = [d for o in outcomes if o.reason is None and (d := tree.find(o.path)) is not None]
        freed = 0

        def change() -> None:
            nonlocal freed
            freed = cleanup.forget(tree, outcomes)

        self.map.select(None)
        self._change_keeping_place(tree, change, _left_showing(self.map.top, gone))
        self.info.setText(
            f"Moved {fmt_count(len(gone), 'folder')} to the Trash. Emptying the Trash frees "
            f"about {fmt_size(freed)}."
        )
        failed = [(o.path, o.reason) for o in outcomes if o.reason is not None]
        if failed:
            QMessageBox.warning(
                self,
                TITLE,
                f"{fmt_count(len(failed), 'folder')} couldn't be moved:\n\n"
                + "\n".join(cleanup.list_left(failed)),
            )


def _left_showing(top: Dir | None, gone: list[Dir]) -> Dir | None:
    """Return the nearest folder to ``top`` that's still there without the folders ``gone``."""
    while top is not None and any(within(top, d) for d in gone):
        top = top.parent
    return top
