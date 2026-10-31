"""The main window: a bar showing where you are, the map, and a status bar."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..scan import access, store, volumes, walker
from ..scan.tree import Dir, Tree
from ..units import fmt_count, fmt_size
from .jobs import STATUS_ERROR, JobContext, JobRunner
from .map_view import MapView

log = logging.getLogger("diskmap.gui")


def _scan_job(ctx: JobContext, scanner: walker.Scanner) -> Tree:
    tree = scanner.run()
    if not tree.cancelled:
        store.save(tree)
    return tree


def _admin_job(ctx: JobContext, real: str, display: str) -> Tree:
    tree = access.admin_scan(real, display, walker.DEFAULT_THREADS)
    store.save(tree)
    return tree


def _load_job(ctx: JobContext, path: Path) -> Tree | None:
    try:
        return store.load(path)
    except (OSError, ValueError) as e:
        log.warning("couldn't load %s, scanning instead: %s", path, e)
        return None


class MainWindow(QMainWindow):
    """One scan's map, with the menus to scan again or scan something else."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DiskMap")
        self.resize(1400, 900)
        self.tree: Tree | None = None
        self.root_name = ""
        self._target: tuple[str, str] | None = None
        self._scanner: walker.Scanner | None = None

        self.map = MapView()
        self.map.topChanged.connect(self._show_location)
        self.crumb = QLabel()
        self.crumb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bar = QHBoxLayout()
        bar.setContentsMargins(10, 6, 10, 6)
        bar.addWidget(self.crumb, 1)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(bar)
        layout.addWidget(self.map, 1)
        self.setCentralWidget(central)

        self.info = QLabel()
        self.statusBar().addWidget(self.info, 1)
        self.fda_label = QLabel()
        self.fda_button = QPushButton("Open Full Disk Access Settings…")
        self.fda_button.clicked.connect(access.open_full_disk_access_settings)
        self.statusBar().addPermanentWidget(self.fda_label)
        self.statusBar().addPermanentWidget(self.fda_button)
        self.refresh_access()

        self.runner = JobRunner(self)
        self.runner.result.connect(self._on_result)
        self.runner.finished.connect(self._on_finished)
        self._progress = QTimer(self, interval=200)
        self._progress.timeout.connect(self._show_progress)
        self._build_menus()
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.applicationStateChanged.connect(self._on_app_state)

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        self.act_open = self._action(
            "Scan Folder…", QKeySequence.StandardKey.Open, self.choose_folder
        )
        self.act_startup = self._action(
            "Scan Startup Disk", "Ctrl+Shift+S", lambda: self.open_path("/")
        )
        self.act_rescan = self._action("Rescan", "Ctrl+R", self.rescan)
        self.act_admin = self._action("Rescan as Administrator…", "Ctrl+Shift+R", self.admin_scan)
        self.act_stop = self._action("Stop Scan", "Ctrl+.", self.stop_scan)
        for act in (self.act_open, self.act_startup, None, self.act_rescan, self.act_admin, self.act_stop):  # fmt: skip
            if act is None:
                file_menu.addSeparator()
            else:
                file_menu.addAction(act)
        view_menu = self.menuBar().addMenu("&View")
        self.act_logical = self._action("Show File Lengths Instead of Space Used", None, self._toggle_logical)  # fmt: skip
        self.act_logical.setCheckable(True)
        view_menu.addAction(self.act_logical)
        self._update_actions()

    def _action(
        self,
        text: str,
        shortcut: QKeySequence.StandardKey | str | None,
        slot: Callable[..., object],
    ) -> QAction:
        act = QAction(text, self)
        if shortcut is not None:
            act.setShortcut(QKeySequence(shortcut))
        act.triggered.connect(slot)
        return act

    def _update_actions(self) -> None:
        busy = self.runner.is_running()
        for act in (self.act_open, self.act_startup, self.act_rescan, self.act_admin):
            act.setEnabled(not busy)
        self.act_rescan.setEnabled(not busy and self._target is not None)
        self.act_admin.setEnabled(not busy and self._target is not None)
        self.act_stop.setEnabled(busy and self._scanner is not None)

    # Opening and scanning

    def open_path(self, path: str, rescan: bool = False) -> None:
        """Show ``path``: its saved scan if there is one (unless ``rescan``), otherwise scan it."""
        if self.runner.is_running():
            return
        real, display = volumes.scan_target(path)
        self._target = (real, display)
        self.root_name = volumes.display_name(real, display)
        self.setWindowTitle(f"DiskMap — {self.root_name}")
        saved = store.path_for(real)
        if not rescan and saved.exists():
            self.map.set_message(f"Opening the saved scan of {self.root_name}…")
            self.runner.start("load", f"load {saved}", _load_job, saved)
            self._update_actions()
        else:
            self._scan()

    def choose_folder(self) -> None:
        """Ask for a folder, then scan it."""
        folder = QFileDialog.getExistingDirectory(self, "Scan Folder", str(Path.home()))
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
        self.map.set_message("Waiting for an administrator's password…")
        self.runner.start("admin-scan", f"admin scan {real}", _admin_job, real, display)
        self._update_actions()

    def stop_scan(self) -> None:
        """Stop a scan in progress. The map keeps showing the previous scan."""
        if self._scanner is not None:
            self._scanner.cancel()

    def _scan(self) -> None:
        assert self._target is not None
        real, display = self._target
        self._scanner = walker.Scanner(real, display_root=display)
        self.map.set_message(f"Scanning {self.root_name}…")
        self.runner.start("scan", f"scan {real}", _scan_job, self._scanner)
        self._progress.start()
        self._update_actions()

    def _show_progress(self) -> None:
        if self._scanner is None:
            return
        p = self._scanner.progress()
        self.map.set_message(
            f"Scanning {self.root_name}…\n\n{fmt_count(p.files, 'file')} in "
            f"{fmt_count(p.dirs, 'folder')}, {fmt_size(p.bytes)}"
        )
        self.info.setText(p.current)

    def _on_result(self, job_id: str, payload: object) -> None:
        if job_id == "load" and payload is None:
            QTimer.singleShot(0, self._scan)  # the runner is still finishing this job
            return
        assert isinstance(payload, Tree)
        if payload.cancelled:
            return
        self.show_tree(payload)

    def _on_finished(self, job_id: str, status: int, elapsed_ms: int) -> None:
        self._progress.stop()
        self._scanner = None
        if status == STATUS_ERROR:
            err = self.runner.last_error
            if not isinstance(err, access.AdminScanCancelled):
                QMessageBox.warning(self, "DiskMap", f"The scan didn't finish:\n\n{err}")
        self.map.set_message("")
        if self.tree is None and job_id != "load":
            self.map.set_message("Nothing scanned yet. Choose File › Scan Folder…")
        self.show_summary()
        self._update_actions()

    def show_tree(self, tree: Tree) -> None:
        """Show a scan's result."""
        self.tree = tree
        self.map.root_label = self.root_name
        self.map.set_tree(tree)
        self.show_summary()

    # What's shown around the map

    def _show_location(self, d: Dir | None) -> None:
        if d is None:
            self.crumb.setText("")
            return
        names = [self.root_name, *d.parts()]
        size = d.logical_size if self.map.logical else d.size
        self.crumb.setText(f"{'  ›  '.join(names)}   ({fmt_size(size)})")

    def show_summary(self) -> None:
        """Describe the scan being shown in the status bar."""
        tree = self.tree
        if tree is None:
            self.info.setText("")
            return
        when = time.strftime("%-d %b %Y %H:%M", time.localtime(tree.scanned_at))
        parts = [
            f"Scanned {when} in {tree.elapsed:.0f} s",
            fmt_count(tree.root.count, "file"),
        ]
        vol = volumes.scanned_volume(tree.real_root)
        if vol is not None:
            parts.append(f"{fmt_size(max(0, vol.used - tree.root.size))} not seen")
        denied = sum(1 for d in tree.dirs() if d.error)
        if denied:
            parts.append(f"{fmt_count(denied, 'folder')} couldn't be read")
        self.info.setText("  ·  ".join(parts))

    def refresh_access(self) -> None:
        """Show whether the app has Full Disk Access."""
        fda = access.full_disk_access()
        self.fda_label.setText(
            {True: "Full Disk Access: on", False: "Full Disk Access: off", None: ""}[fda]
        )
        self.fda_button.setVisible(fda is False)

    def _on_app_state(self, state: Qt.ApplicationState) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            self.refresh_access()

    def _toggle_logical(self, checked: bool) -> None:
        self.map.logical = checked
        if self.tree is not None:
            self.map.set_tree(self.tree, self.map.top)
