"""The space a scan couldn't see: the Not Scanned card and panel, and freeing snapshot space."""

from __future__ import annotations

import dataclasses
import time

from PySide6.QtWidgets import (
    QMessageBox,
)

from ...layout import treemap as tm
from ...scan import cloud, container, unseen, volumes
from ...units import fmt_count, fmt_size
from ..items import (
    Card,
    Item,
    describe,
    describe_unseen,
)
from ..jobs import JobContext
from ..unseen_dialog import UnseenDialog
from .base import WindowBase


def _thin_job(ctx: JobContext, mount_point: str) -> unseen.Thinned:
    return unseen.thin_snapshots(mount_point)


class Space(WindowBase):
    """The main window's Not Scanned card and panel, and freeing snapshot space."""

    def _in_cloud(self) -> bool:
        return self.tree is not None and cloud.is_cloud(self.tree.real_root)

    def _describe(self, item: Item) -> Card:
        """Make ``item``'s hover card: with its change when comparing, or why, for Not Scanned."""
        if item.kind == tm.SWAP:
            card = describe(item)
            usage = container.swap_usage()
            if usage is None or not usage.total:
                return card
            used = f"{fmt_size(usage.used)} of {fmt_size(usage.total)} in swap files"
            return dataclasses.replace(card, rows=[*card.rows, ("In use", used)])
        if item.kind != tm.UNSEEN or self.tree is None:
            card = describe(item)
            if self._in_cloud() and item.kind == tm.FOLDER:
                here = ("On this Mac", fmt_size(item.dir.size))
                card = dataclasses.replace(card, rows=[*card.rows[:1], here, *card.rows[1:]])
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
