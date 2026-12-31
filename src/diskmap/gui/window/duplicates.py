"""Finding duplicate files, and replacing copies with clones."""

from __future__ import annotations

import os

from PySide6.QtWidgets import (
    QMessageBox,
)

from ... import clonify
from ...layout.kinds import package_of
from ...scan import walker
from ...scan.duplicates import Copy, DuplicateFinder, Duplicates
from ...scan.tree import Dir, Tree
from ...units import fmt_count, fmt_size
from ..jobs import JobContext
from .base import WindowBase


def _duplicates_job(ctx: JobContext, finder: DuplicateFinder) -> Duplicates:
    ctx.on_cancel(finder.cancel)
    return finder.run()


def _clones_job(
    ctx: JobContext, keep: str, copies: list[str], folders: list[tuple[str, str]]
) -> tuple[list[clonify.Outcome], list[tuple[str, Tree]]]:
    outcomes = clonify.replace_copies(keep, copies, lambda: ctx.cancelled)
    # Scan the folders again, so the map knows the copies now share their space.
    fresh = []
    for shown, real in folders:
        scanner = walker.Scanner(real, display_root=shown)
        ctx.on_cancel(scanner.cancel)
        fresh.append((shown, scanner.run()))
    return outcomes, fresh


class DuplicatesParts(WindowBase):
    """The main window's duplicates, and replacing copies with clones."""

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
