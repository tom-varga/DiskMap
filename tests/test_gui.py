from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtGui import QColor

from diskmap.gui import colours
from diskmap.gui.main_window import MainWindow
from diskmap.gui.map_view import MapView
from diskmap.layout import treemap as tm
from diskmap.scan import store, walker
from helpers import write

pytestmark = pytest.mark.gui


@pytest.fixture
def window(qtbot) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    return w


def wait_idle(qtbot, w: MainWindow) -> None:
    qtbot.waitUntil(lambda: not w.runner.is_running() and w._scanner is None, timeout=10_000)


def test_map_draws_a_scan(qtbot, sample: Path):
    view = MapView()
    qtbot.addWidget(view)
    view.resize(800, 600)
    view.set_tree(walker.scan(str(sample)))
    image = view.render_pixmap().toImage()
    dpr = image.devicePixelRatio()

    def pixel(x: float, y: float) -> int:
        return image.pixelColor(int(x * dpr), int(y * dpr)).rgb()

    box = view.root_box
    assert box is not None and tm.count(box) > 5
    # The root's title strip is drawn in the root's folder color.
    assert pixel(400, 3) == colours.folder_fill(-1, 0).rgb()
    # A file tile is drawn in its pale tint, not the folder color.
    f = next(b for b in box.walk() if b.kind == tm.FILE and b.w > 30 and b.h > 30)
    inside = image.pixelColor(int((f.x + 10) * dpr), int((f.y + f.h / 2) * dpr))
    assert inside.rgb() != colours.folder_fill(f.group, f.depth - 1).rgb()
    assert inside.lightness() > 180


def test_message_replaces_the_map(qtbot, sample: Path):
    view = MapView()
    qtbot.addWidget(view)
    view.resize(400, 300)
    view.set_message("Scanning…")
    view.show()
    image = view.grab().toImage()
    assert image.pixelColor(5, 5).rgb() != QColor(colours.FREE).rgb()


def test_zooming_in_colors_subfolders_apart(qtbot, sample: Path):
    write(sample / "docs" / "second" / "x.bin", 50_000)
    tree = walker.scan(str(sample))
    view = MapView()
    qtbot.addWidget(view)
    view.resize(800, 600)
    view.set_tree(tree)
    docs = tree.find(str(sample / "docs"))
    whole = view.ensure_layout()
    inside_docs = {b.group for b in whole.walk() if b.kind == tm.FOLDER and b.depth >= 2}
    assert len(inside_docs) == 1  # at the top, docs' subfolders share docs' color
    with qtbot.waitSignal(view.topChanged):
        view.set_top(docs)
    zoomed = view.ensure_layout()
    assert zoomed.dir is docs
    groups = {b.name: b.group for b in zoomed.children if b.kind == tm.FOLDER}
    assert sorted(groups.values()) == [0, 1]  # deep and second: a color each
    assert groups["deep"] == 0  # the largest gets the first color


def test_first_open_scans_and_saves(qtbot, window: MainWindow, sample: Path):
    window.open_path(str(sample))
    wait_idle(qtbot, window)
    assert window.tree is not None
    assert window.tree.root.count == 7
    assert store.path_for(str(sample)).exists()
    assert window.crumb.text().startswith("<b>sample</b>")
    assert "Scanned" in window.info.text() and "7 files" in window.info.text()
    assert window.windowTitle() == "DiskMap — sample"


def test_reopening_uses_the_saved_scan(qtbot, window: MainWindow, sample: Path):
    window.open_path(str(sample))
    wait_idle(qtbot, window)
    first = window.tree
    (sample / "a.bin").unlink()
    window.open_path(str(sample))
    wait_idle(qtbot, window)
    assert window.tree is not first
    assert window.tree.root.count == first.root.count  # from the saved scan
    window.rescan()
    wait_idle(qtbot, window)
    assert window.tree.root.count == first.root.count - 1


def test_unreadable_saved_scan_falls_back_to_scanning(qtbot, window: MainWindow, sample: Path):
    path = store.path_for(str(sample))
    path.parent.mkdir(parents=True)
    path.write_bytes(b"junk")
    window.open_path(str(sample))
    # The scan starts just after the failed load ends, so the window is briefly idle in between.
    qtbot.waitUntil(lambda: window.tree is not None, timeout=10_000)
    wait_idle(qtbot, window)
    assert window.tree.root.count == 7


def test_stopping_a_scan_keeps_the_previous_map(
    qtbot, window: MainWindow, sample: Path, monkeypatch
):
    window.open_path(str(sample))
    wait_idle(qtbot, window)
    shown = window.tree
    started = walker.Scanner.run

    def cancel_then_run(self):
        self.cancel()
        return started(self)

    monkeypatch.setattr(walker.Scanner, "run", cancel_then_run)
    window.rescan()
    wait_idle(qtbot, window)
    assert window.tree is shown


def test_logical_toggle(qtbot, window: MainWindow, sample: Path):
    window.open_path(str(sample))
    wait_idle(qtbot, window)
    window.act_logical.trigger()
    assert window.map.ensure_layout().size == window.tree.root.logical_size


def test_about_names_the_authors(window: MainWindow, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    shown = []
    monkeypatch.setattr(QMessageBox, "about", staticmethod(lambda *a: shown.append(a[2])))
    window.act_about.trigger()
    assert "Created by Tom Varga" in shown[0] and "Alexander Varga" in shown[0]
    assert "https://github.com/tom-varga/DiskMap" in shown[0]


def test_full_disk_access_button(qtbot, window: MainWindow, monkeypatch):
    from diskmap.scan import access

    monkeypatch.setattr(access, "full_disk_access", lambda: False)
    window.refresh_access()
    assert window.fda_label.text() == "Full Disk Access: off"
    assert window.fda_button.isVisibleTo(window)
    monkeypatch.setattr(access, "full_disk_access", lambda: True)
    window.refresh_access()
    assert not window.fda_button.isVisibleTo(window)


def test_menu_bar_is_named_before_qt_starts(monkeypatch):
    from Foundation import NSBundle
    from PySide6 import QtWidgets

    from diskmap import gui

    info = NSBundle.mainBundle().infoDictionary()
    monkeypatch.setitem(info, "CFBundleName", "python")
    seen = []

    class Started(Exception):
        pass

    class FakeApplication:
        @staticmethod
        def instance():
            return None

        def __init__(self, argv):
            seen.append(info["CFBundleName"])
            raise Started

    monkeypatch.setattr(QtWidgets, "QApplication", FakeApplication)
    monkeypatch.setattr(gui, "_configure_logging", lambda: None)
    with pytest.raises(Started):
        gui.run_gui([])
    assert seen == ["DiskMap"]
