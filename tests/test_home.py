from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QMessageBox

from diskmap.gui import home as home_mod
from diskmap.gui.home import HomePage
from diskmap.gui.main_window import MainWindow
from diskmap.scan import access, store, walker

pytestmark = pytest.mark.gui


@pytest.fixture
def window(qtbot) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1100, 750)
    w.show()
    w.go_home()
    return w


def wait_idle(qtbot, w: MainWindow) -> None:
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)


def recent_names(page: HomePage) -> list[str]:
    return [page.recents.topLevelItem(i).text(0) for i in range(page.recents.topLevelItemCount())]


def test_locations_list_the_startup_disk_and_home(qtbot):
    page = HomePage()
    qtbot.addWidget(page)
    paths = [t.path for t in page.tiles]
    assert "/" in paths
    assert os.path.expanduser("~") in paths
    startup = next(t for t in page.tiles if t.path == "/")
    assert startup.bar is not None and 0 < startup.bar.value() < 1000
    assert "free of" in startup.detail.text()


def test_clicking_a_location_asks_to_open_it(qtbot):
    page = HomePage()
    qtbot.addWidget(page)
    page.show()
    tile = next(t for t in page.tiles if t.path == "/")
    with qtbot.waitSignal(page.openRequested) as signal:
        QTest.mouseClick(tile, Qt.MouseButton.LeftButton)
    assert signal.args == ["/"]


def test_recents_open_rescan_and_remove(qtbot, window: MainWindow, sample: Path, monkeypatch):
    window.open_path(str(sample))
    wait_idle(qtbot, window)
    assert window.on_map
    window.act_home.trigger()
    assert window.pages.currentWidget() is window.home
    assert recent_names(window.home) == ["sample"]
    assert window.windowTitle() == "DiskMap"

    # Open: the saved scan, without scanning again.
    (sample / "a.bin").unlink()
    QTest.mouseClick(window.home.open_button, Qt.MouseButton.LeftButton)
    wait_idle(qtbot, window)
    assert window.on_map and window.tree.root.count == 7

    # Rescan: a fresh scan sees the change.
    window.go_home()
    QTest.mouseClick(window.home.rescan_button, Qt.MouseButton.LeftButton)
    wait_idle(qtbot, window)
    assert window.on_map and window.tree.root.count == 6

    # Remove: asks first, since the rescan kept the earlier scan, then forgets both.
    window.go_home()
    assert len(store.list_history(str(sample))) == 1
    answers = [QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: answers.pop(0))
    QTest.mouseClick(window.home.remove_button, Qt.MouseButton.LeftButton)
    assert recent_names(window.home) == ["sample"]  # cancelled
    QTest.mouseClick(window.home.remove_button, Qt.MouseButton.LeftButton)
    assert recent_names(window.home) == []
    assert not store.path_for(str(sample)).exists()
    assert store.list_history(str(sample)) == []
    assert sample.exists()
    assert not window.home.open_button.isEnabled()


def test_location_tile_shows_last_scan(qtbot, window: MainWindow, monkeypatch, sample: Path):
    window.open_path(str(sample))
    wait_idle(qtbot, window)
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(sample) if p == "~" else p)
    window.go_home()
    tile = next(t for t in window.home.tiles if t.path == str(sample))
    assert tile.last_scan.text().startswith("Scanned Today")


@pytest.fixture
def slow_scan(monkeypatch):
    """Make scans wait until stopped, so the progress page can be looked at."""
    started = threading.Event()
    run = walker.Scanner.run

    def wait_then_run(self):
        started.set()
        while not self._cancel.wait(0.01):
            pass
        return run(self)

    monkeypatch.setattr(walker.Scanner, "run", wait_then_run)
    return started


def test_progress_page_and_stop(qtbot, window: MainWindow, sample: Path, slow_scan):
    window.open_path(str(sample))
    assert window.pages.currentWidget() is window.progress
    assert window.progress.title.text() == "Scanning sample…"
    assert window.progress.cancel.isVisible()
    assert not window.act_home.isEnabled()
    slow_scan.wait(5)
    window._show_progress()
    assert "files in" in window.progress.counts.text()
    QTest.mouseClick(window.progress.cancel, Qt.MouseButton.LeftButton)
    assert not window.progress.cancel.isEnabled()
    wait_idle(qtbot, window)
    # Started from home, so stopping goes back home, and nothing was saved.
    assert window.pages.currentWidget() is window.home
    assert window.tree is None
    assert not store.path_for(str(sample)).exists()


def test_stopped_rescan_returns_to_the_map(qtbot, window: MainWindow, sample: Path, monkeypatch):
    window.open_path(str(sample))
    wait_idle(qtbot, window)
    shown = window.tree
    started = threading.Event()
    run = walker.Scanner.run

    def wait_then_run(self):
        started.set()
        while not self._cancel.wait(0.01):
            pass
        return run(self)

    monkeypatch.setattr(walker.Scanner, "run", wait_then_run)
    window.act_rescan.trigger()
    started.wait(5)
    window.stop_scan()
    wait_idle(qtbot, window)
    assert window.on_map and window.tree is shown


def test_whole_volume_scans_fill_a_bar(
    qtbot, window: MainWindow, sample: Path, monkeypatch, slow_scan
):
    class FakeVolume:
        used = 1_000_000
        name = "Fake"

    monkeypatch.setattr("diskmap.scan.volumes.scanned_volume", lambda real: FakeVolume())
    window.open_path(str(sample))
    assert window.progress.bar.maximum() == 1000
    window.stop_scan()
    wait_idle(qtbot, window)


def test_cancelled_admin_scan_returns_to_the_map(
    qtbot, window: MainWindow, sample: Path, monkeypatch
):
    window.open_path(str(sample))
    wait_idle(qtbot, window)

    def cancelled(self):
        raise access.AdminScanCancelled("cancelled")

    monkeypatch.setattr(access.AdminScan, "run", cancelled)
    window.act_admin.trigger()
    wait_idle(qtbot, window)
    assert window.on_map


@pytest.mark.parametrize(
    ("fda", "words", "button"),
    [(True, "Access: Full Disk Access.", False), (False, "Access: Standard.", True)],
)
def test_access_banner(qtbot, monkeypatch, fda, words, button):
    monkeypatch.setattr(access, "full_disk_access", lambda: fda)
    page = HomePage()
    qtbot.addWidget(page)
    assert words in page.banner_text.text()
    assert page.fda_button.isVisibleTo(page) is button


def test_when():
    import time

    now = time.time()
    assert home_mod.when(now).startswith("Today ")
    assert home_mod.when(now - 86400).startswith("Yesterday ")
    assert home_mod.when(0) == time.strftime("%-d %b %Y", time.localtime(0))


@pytest.mark.gui
def test_a_disk_name_is_not_read_as_html(qtbot):
    tile = home_mod.LocationTile("/Volumes/x", "<img src='/x.png'>", "", None, "")
    qtbot.addWidget(tile)
    assert any("&lt;img" in label.text() for label in tile.findChildren(QLabel))
