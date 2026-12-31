"""Opening scans, scanning (as the user or root), loading, saving, and the jobs' results."""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import cast

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QMessageBox,
)

from ... import basket, cleanup, clonify
from ...scan import access, cloud, store, unseen, volumes, walker
from ...scan.duplicates import DuplicateFinder, Duplicates
from ...scan.tree import Dir, Tree
from ...units import fmt_count
from ..jobs import STATUS_ERROR, JobContext
from .base import WAITING_FOR_PASSWORD, WindowBase

log = logging.getLogger("diskmap.gui")

#: How long quitting waits for the running job to stop.
QUIT_WAIT_MS = 10_000


def _scan_job(ctx: JobContext, scanner: walker.Scanner, keep_earlier: bool) -> Tree:
    ctx.on_cancel(scanner.cancel)
    tree = scanner.run()
    if not tree.cancelled:
        store.save(tree, keep_earlier=keep_earlier)
    return tree


def _admin_job(ctx: JobContext, scan: access.AdminScan, keep_earlier: bool) -> Tree:
    ctx.on_cancel(scan.cancel)
    tree = scan.run()
    if not tree.cancelled:
        store.save(tree, keep_earlier=keep_earlier)
    return tree


def _admin_folders_job(ctx: JobContext, scan: access.AdminFolderScan) -> list[Tree] | None:
    ctx.on_cancel(scan.cancel)
    return scan.run()


def _load_job(ctx: JobContext, path: Path) -> Tree | None:
    try:
        return store.load(path)
    except (OSError, ValueError) as e:
        log.warning("couldn't load %s, scanning instead: %s", path, e)
        return None


def _folder_job(ctx: JobContext, real: str, display: str) -> Tree:
    # Only the reading happens here; the tree is changed on the GUI thread, which is the one
    # that reads it to draw the map.
    scanner = walker.Scanner(real, display_root=display)
    ctx.on_cancel(scanner.cancel)
    return scanner.run()


def _save_job(ctx: JobContext, tree: Tree) -> None:
    store.save(tree)


class Scanning(WindowBase):
    """The main window's scanning, loading and saving."""

    def open_path(self, path: str, rescan: bool = False) -> None:
        """Show ``path``: its saved scan if there is one (unless ``rescan``), otherwise scan it."""
        if self.runner.is_running():
            return
        real, display = volumes.scan_target(path)
        self._target = (real, display)
        self.root_name = volumes.display_name(real, display)
        self.setWindowTitle(f"DiskMap — {self.root_name}")
        self._return_to = self.pages.currentWidget()
        saved = store.path_for(real)
        if not rescan and saved.exists():
            self.progress.start(f"Opening the saved scan of {self.root_name}…", None, False)
            self._show_page(self.progress)
            self.runner.start("load", f"load {saved}", _load_job, saved)
            self._update_actions()
        else:
            self._scan()

    def choose_folder(self) -> None:
        """Ask for a folder, then scan it."""
        folder = QFileDialog.getExistingDirectory(self, "New Scan", str(Path.home()))
        if folder:
            self.open_path(folder)

    def rescan(self) -> None:
        """Scan the current folder again."""
        if self._target is not None and not self.runner.is_running():
            self._scan()

    def admin_scan(self) -> None:
        """Scan the current folder again as root, after the macOS password prompt."""
        if self._target is None or self.runner.is_running():
            return
        real, display = self._target
        self._return_to = self.pages.currentWidget()
        scan = access.AdminScan(real, display, walker.DEFAULT_THREADS)
        self._scanner = scan
        vol = volumes.scanned_volume(real)
        self.progress.start(
            f"Scanning {self.root_name} as an administrator…",
            vol.used if vol else None,
            True,
            note=WAITING_FOR_PASSWORD,
        )
        self._show_page(self.progress)
        self.runner.start(
            "admin-scan", f"admin scan {real}", _admin_job, scan, self.settings.keep_earlier_scans
        )
        self._progress.start()
        self._update_actions()

    def admin_scan_locked(self) -> None:
        """Read only the folders this scan couldn't, as root, and put them into the map.

        Quicker than a full admin rescan, and the map keeps its place. The rest of the scan stays
        as it was.
        """
        tree = self.tree
        if tree is None or not self._locked or self.runner.is_running():
            return
        self._filling = list(self._locked)
        folders = [(tree.real_path(d), d.path()) for d in self._filling]
        scan = access.AdminFolderScan(folders, walker.DEFAULT_THREADS)
        self._scanner = scan
        self._return_to = self.pages.currentWidget()
        self.progress.start(
            f"Scanning {fmt_count(len(folders), 'locked folder')} as an administrator…",
            None,
            True,
            note=WAITING_FOR_PASSWORD,
        )
        self._show_page(self.progress)
        self.runner.start("admin-locked", "admin scan of locked folders", _admin_folders_job, scan)
        self._progress.start()
        self._update_actions()

    def stop_scan(self) -> None:
        """Stop a scan in progress. The map keeps showing the previous scan."""
        if self._scanner is not None:
            self._scanner.cancel()
            self.progress.stopping()

    def stop_work(self) -> bool:
        """Stop the running job, if any, because the app is quitting; wait for it to end.

        Nothing is shown or saved for a job stopped here, but one that's saving a scan, or
        replacing a copy with a clone, finishes that first.

        Returns:
            False if it's still running after ``QUIT_WAIT_MS``: an admin scan at its password prompt,
            say.
        """
        self.hide()
        self.home.stop_growth()
        self.runner.cancel()
        return self.runner.wait_for_done(QUIT_WAIT_MS)

    def _scan(self) -> None:
        assert self._target is not None
        real, display = self._target
        self._scanner = walker.Scanner(real, display_root=display)
        if self.pages.currentWidget() is not self.progress:
            self._return_to = self.pages.currentWidget()
        vol = volumes.scanned_volume(real)
        self.progress.start(f"Scanning {self.root_name}…", vol.used if vol else None, True)
        self._show_page(self.progress)
        self.runner.start(
            "scan", f"scan {real}", _scan_job, self._scanner, self.settings.keep_earlier_scans
        )
        self._progress.start()
        self._update_actions()

    def _show_progress(self) -> None:
        if self._scanner is None:
            return
        if isinstance(self._scanner, DuplicateFinder):
            f = self._scanner.progress()
            self.progress.show_stage(f.stage, f.done, f.total, f.current, f.by_bytes)
            return
        p = self._scanner.progress()
        if p is None:
            return  # an admin scan still waiting for the password
        self.progress.show_counts(p.files, p.dirs, p.bytes, p.current)
        if self.progress.note.text() == WAITING_FOR_PASSWORD:
            self.progress.set_note("")

    def _on_result(self, job_id: str, payload: object) -> None:
        if job_id == "load" and payload is None:
            self._load_failed = True
            QTimer.singleShot(0, self._scan)  # the runner is still finishing this job
            return
        if job_id == "rescan-folder":
            assert isinstance(payload, Tree)
            self._replace_folder(payload)
            return
        if job_id == "save":
            return
        if job_id == "clones":
            outcomes, fresh = cast(tuple[list[clonify.Outcome], list[tuple[str, Tree]]], payload)
            self._clones_done(outcomes, fresh)
            return
        if job_id == "clean-check":
            assert isinstance(payload, cleanup.Plan)
            self._clean_plan = payload  # asked about once the runner is free: see _on_finished
            return
        if job_id == "clean":
            self._caches_cleaned(cast(list[cleanup.Outcome], payload))
            return
        if job_id == "basket-check":
            assert isinstance(payload, basket.Plan)
            self._basket_plan = payload  # likewise
            return
        if job_id == "basket":
            self._basket_moved(cast(list[cleanup.Outcome], payload))
            return
        if job_id == "duplicates":
            assert isinstance(payload, Duplicates)
            self._duplicates_found(payload)
            return
        if job_id == "compare-load":
            assert isinstance(payload, Tree)
            if self._compare_path is not None:  # not stopped while it loaded
                self._then = payload
                self._compare_again()
            return
        if job_id == "thin":
            assert isinstance(payload, unseen.Thinned)
            self._snapshots_thinned(payload)
            return
        if job_id == "admin-locked":
            if payload is not None:
                assert isinstance(payload, list)
                self._fill_in(payload)
            return
        assert isinstance(payload, Tree)
        if payload.cancelled:
            return
        self.show_tree(payload)

    def _on_finished(self, job_id: str, status: int, elapsed_ms: int) -> None:
        self._progress.stop()
        self._scanner = None
        self._rescanning = None
        self._filling = None
        if status == STATUS_ERROR:
            err = self.runner.last_error
            if not isinstance(err, access.AdminScanCancelled):
                QMessageBox.warning(self, "DiskMap", f"That didn't finish:\n\n{err}")
        if self.pages.currentWidget() is self.progress and not self._load_failed:
            # Stopped or failed: go back to where the scan was started from.
            back = self._return_to if self._return_to is not self.progress else None
            if back is self.map_page and self.tree is not None:
                self._show_page(self.map_page)
            else:
                self.go_home()
        self._load_failed = False
        self._update_actions()
        if self._unsaved and job_id != "save":
            self._save()
        # After a save, freeing snapshot space or finding duplicates, the status bar still says
        # what happened; just keep the summary up to date.
        # The same goes for loading a scan to compare with: the comparison may be ready already.
        comparing = job_id == "compare-load" and status != STATUS_ERROR
        if job_id == "compare-load" and self._then is None and self._compare_path is not None:
            self.stop_comparing()  # it couldn't be read, so there's nothing to compare with
        keep = comparing or job_id in ("save", "thin", "duplicates", "clones", "clean", "basket")
        self.show_summary(show=not keep)
        plan, self._clean_plan = self._clean_plan, None
        if plan is not None:
            self._ask_to_clean(plan)
        moving, self._basket_plan = self._basket_plan, None
        if moving is not None:
            self._ask_to_move(moving)
        if job_id in ("scan", "admin-scan"):
            self.home.check_growth()
        wanted, self._growth_wanted = self._growth_wanted, None
        if wanted is not None and job_id == "load":
            self._show_growth(wanted)

    def show_tree(self, tree: Tree) -> None:
        """Show a scan's result."""
        if self._then is not None and self._then.real_root != tree.real_root:
            self.stop_comparing()  # another disk or folder: the earlier scan isn't of it
        self.tree = tree
        self._history = []
        self._history_pos = -1
        self.map.root_label = self.root_name
        self.panel.root_label = self.root_name
        self._choose_sizes(cloud.is_cloud(tree.real_root))
        self.map.set_tree(tree)
        self._apply_view()
        self._search_again()
        self._show_page(self.map_page)
        self.show_summary()

    def _choose_sizes(self, in_cloud: bool) -> None:
        """Show iCloud Drive by file length: what's only online uses no space on the disk.

        Opening anything else goes back to the sizes shown before.
        """
        if in_cloud and self._sizes_before is None:
            self._sizes_before = self.map.logical
            self.map.logical = True
        elif not in_cloud and self._sizes_before is not None:
            self.map.logical, self._sizes_before = self._sizes_before, None
        self.act_logical.setChecked(self.map.logical)

    def _save(self) -> None:
        """Save the tree after a change, in the background."""
        if self.tree is None:
            return
        if self.runner.is_running():
            self._unsaved = True
            return
        self._unsaved = False
        self.runner.start("save", "save scan", _save_job, self.tree)
        self._update_actions()

    def rescan_folder(self) -> None:
        """Scan the selected folder (or the one holding the selected file) again."""
        item = self.map.selected
        if item is None or self.tree is None or self.runner.is_running():
            return
        d = item.dir
        self._rescanning = d
        self.info.setText(f"Rescanning {d.path()}…")
        self.runner.start(
            "rescan-folder", f"rescan {d.path()}", _folder_job, self.tree.real_path(d), d.path()
        )
        self._update_actions()

    def _replace_folder(self, fresh: Tree) -> None:
        old, tree = self._rescanning, self.tree
        if old is None or tree is None or fresh.cancelled:
            return

        def change() -> None:
            tree.replace(old, fresh.root, fresh.clones)
            tree.mounts = sorted({*tree.mounts, *fresh.mounts})

        self._change_keeping_place(tree, change, fresh.root)

    def _fill_in(self, fresh: list[Tree]) -> None:
        old, tree = self._filling, self.tree
        if old is None or tree is None or len(old) != len(fresh):
            return
        self._change_keeping_place(tree, lambda: tree.fill_in(zip(old, fresh, strict=True)))
        self._show_page(self.map_page)

    def _change_keeping_place(
        self, tree: Tree, change: Callable[[], None], fallback: Dir | None = None
    ) -> None:
        """Make ``change`` to ``tree``'s folders, then show the same place in the map."""
        # Changed folders are new objects: find the ones shown and in the history again by path.
        top_path = self.map.top.path() if self.map.top is not None else ""
        history = [d.path() for d in self._history]
        change()
        self._history = [d for p in history if (d := tree.find(p)) is not None]
        self._history_pos = min(self._history_pos, len(self._history) - 1)
        self.map.top = tree.find(top_path) or fallback or tree.root
        self.map.refresh()
        self._apply_view()
        self._search_again()
        self._unsaved = True
