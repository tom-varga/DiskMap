"""The list panel's Largest tab, and the largest-files finder behind it (milestone 11)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from diskmap import finder
from diskmap.gui.items import file_item
from diskmap.gui.list_panel import SIZE, _Row
from diskmap.gui.main_window import MainWindow
from diskmap.layout import ignore
from diskmap.layout import largest as lg
from diskmap.layout import treemap as tm
from diskmap.layout.largest import largest_files
from diskmap.scan import walker
from diskmap.scan.tree import Tree
from diskmap.settings import Settings
from helpers import write

YEAR = 365 * 24 * 3600


@pytest.fixture
def tree(sample: Path) -> Tree:
    write(sample / "old" / "archive.zip", 300_000)
    write(sample / "docs" / "report.pdf", 120_000)
    long_ago = time.time() - 3 * YEAR
    os.utime(sample / "old" / "archive.zip", (long_ago, long_ago))
    return walker.Scanner(str(sample)).run()


def names(found: lg.Largest) -> list[str]:
    return [f.name() for f in found.files]


def test_largest_first_with_counts(tree: Tree):
    found = largest_files(tree.root)
    assert names(found)[:3] == ["archive.zip", "big.bin", "report.pdf"]
    assert found.count == tree.root.count
    assert found.size == tree.root.size
    assert [f.size for f in found.files] == sorted((f.size for f in found.files), reverse=True)


def test_filters(tree: Tree):
    assert names(largest_files(tree.root, min_size=150_000)) == ["archive.zip", "big.bin"]
    old = largest_files(tree.root, modified_before=time.time() - 2 * YEAR)
    assert names(old) == ["archive.zip"] and old.count == 1
    docs = tree.find(tree.root.name + "/docs")
    assert names(largest_files(docs))[:2] == ["big.bin", "report.pdf"]  # only that folder down


def test_limit_keeps_the_largest_but_counts_all(tree: Tree):
    found = largest_files(tree.root, limit=2)
    assert names(found) == ["archive.zip", "big.bin"] and found.count == tree.root.count


def test_the_ignore_list_is_left_out(tree: Tree):
    hidden = ignore.build(["*.zip", tree.root.name + "/docs"], tree)
    left = set(names(largest_files(tree.root, ignore=hidden)))
    assert left == {"café.mov", "a.bin", "with space and\nnewline", "to-docs"}


def test_logical_sizes(tree: Tree):
    found = largest_files(tree.root, logical=True)
    assert found.files[0].size == 300_000  # its length, not the blocks it uses


@pytest.fixture
def window(qtbot, tree: Tree, sample: Path) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1100, 700)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    if not w.act_show_list.isChecked():
        w.act_show_list.trigger()
    w.panel.tabs.setCurrentWidget(w.panel.largest)
    w.panel.largest.min_size.setCurrentIndex(0)  # any size: the sample's files are small
    return w


def rows(w: MainWindow) -> list[str]:
    t = w.panel.largest.files
    return [t.topLevelItem(i).text(0) for i in range(t.topLevelItemCount())]


@pytest.mark.gui
def test_show_list_is_remembered(qtbot, window: MainWindow):
    assert window.panel.isVisible() and Settings.load().show_list
    assert window.panel.width() >= window.panel.minimumWidth()
    window.act_show_list.trigger()
    assert not window.panel.isVisible() and not Settings.load().show_list
    assert Settings.load().list_width > 0


@pytest.mark.gui
def test_rows_and_summary(window: MainWindow, sample: Path):
    assert rows(window)[:3] == ["archive.zip", "big.bin", "report.pdf"]
    count = window.tree.root.count
    assert window.panel.largest.summary.text().startswith(f"{count} files")
    assert window.panel.largest.summary.text().endswith(f"in {sample.name}.")
    window.panel.largest.min_size.setCurrentIndex(2)  # at least 10 MB
    assert rows(window) == [] and "No files" in window.panel.largest.summary.text()
    window.panel.largest.min_size.setCurrentIndex(0)
    window.panel.largest.files.sortByColumn(SIZE, Qt.SortOrder.AscendingOrder)
    assert rows(window)[-1] == "archive.zip"


@pytest.mark.gui
def test_choosing_a_row_selects_the_file_on_the_map(window: MainWindow, sample: Path):
    t = window.panel.largest.files
    t.setCurrentItem(t.topLevelItem(2))  # report.pdf
    assert window.map.selected.name == "report.pdf"
    assert window.act_trash.isEnabled() and window.act_quick_look.isEnabled()
    # Zooming to show it doesn't change what the list shows.
    assert window.panel.scope is window.tree.root and rows(window)[0] == "archive.zip"


@pytest.mark.gui
def test_the_list_follows_the_map(window: MainWindow, sample: Path):
    window.zoom_to(window.tree.find(str(sample / "docs")))
    assert rows(window)[:2] == ["big.bin", "report.pdf"]
    assert window.panel.largest.summary.text().endswith(f"in {sample / 'docs'}.")
    window.go_back()
    assert rows(window)[0] == "archive.zip"


@pytest.mark.gui
def test_trash_from_the_list(window: MainWindow, monkeypatch):
    trashed = []
    monkeypatch.setattr(finder, "trash", trashed.append)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    t = window.panel.largest.files
    t.setCurrentItem(t.topLevelItem(0))
    window.move_to_trash()
    assert trashed and trashed[0].endswith("archive.zip")
    assert "archive.zip" not in rows(window) and rows(window)[0] == "big.bin"


@pytest.mark.gui
def test_context_menu_and_space_in_the_list(qtbot, window: MainWindow, monkeypatch):
    menus = []
    monkeypatch.setattr(window, "_on_context", lambda item, pos: menus.append(item.name))
    t = window.panel.largest.files
    t.setFocus()
    row = t.topLevelItem(1)
    assert isinstance(row, _Row)
    window.panel._context(t.visualItemRect(row).center())
    assert menus == ["big.bin"] and window.map.selected.name == "big.bin"

    shown = []

    class Preview:
        path = None

        def is_open(self):
            return False

        def show(self, path):
            shown.append(path)

        def close(self):
            pass

    window.preview = Preview()
    window.map.leaveEvent(
        QEvent(QEvent.Type.Leave)
    )  # nothing under the mouse: Space previews the selection
    # A shortcut only fires in the active window, which offscreen windows aren't always yet.
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow, timeout=3000)
    t.setFocus()
    QTest.keyClick(t, Qt.Key.Key_Space)
    assert shown and shown[0].endswith("big.bin")


@pytest.mark.gui
def test_a_file_without_a_block_of_its_own_can_be_selected(window: MainWindow, sample: Path):
    docs = window.tree.find(str(sample / "docs"))
    index = docs.file_names().index("a-link.bin")  # a hard link: counted as 0 bytes, so no block
    assert window.map.box_for(docs, index) is None
    window.map.select_item(file_item(window.tree, docs, index))
    assert window.map.selected.name == "a-link.bin"
    assert window.act_quick_look.isEnabled() and window.act_reveal.isEnabled()
    window.map.resize(900, 650)  # a new layout keeps it selected
    window.map._invalidate()
    window.map.ensure_layout()
    assert window.map.selected.name == "a-link.bin"


@pytest.mark.gui
def test_columns_can_be_resized(window: MainWindow):
    from PySide6.QtWidgets import QHeaderView

    header = window.panel.largest.files.header()
    interactive = QHeaderView.ResizeMode.Interactive
    assert all(header.sectionResizeMode(c) == interactive for c in range(4))
    header.resizeSection(0, 300)
    assert header.sectionSize(0) == 300


@pytest.mark.gui
def test_rows_are_pointed_out_on_the_map(window: MainWindow, sample: Path):
    files = window.panel.largest.files
    big, report = files.topLevelItem(1), files.topLevelItem(2)
    assert isinstance(big, _Row) and isinstance(report, _Row)
    window.panel._entered(big, 0)
    assert window.map.spotlight == (big.ref.dir, big.ref.index)
    assert window.info.text().startswith(str(sample / "docs" / "deep" / "deeper" / "big.bin"))
    assert window.map.box_holding(*window.map.spotlight).name == "big.bin"
    window.panel.fileHovered.emit(None, -1)  # off the rows: no spotlight, nothing chosen
    assert window.map.spotlight is None
    files.setCurrentItem(report)  # chosen: stays in the spotlight
    window.panel._entered(big, 0)
    window.panel.fileHovered.emit(None, -1)
    assert window.map.spotlight == (report.ref.dir, report.ref.index)
    assert window.map.top is window.tree.root  # choosing doesn't zoom
    click_on = next(b for b in window.map.ensure_layout().walk() if b.name == "café.mov")
    window.map.select(click_on)  # something else selected on the map
    assert window.map.spotlight is None and not report.isSelected()


@pytest.mark.gui
def test_double_click_zooms_and_the_list_follows(window: MainWindow, sample: Path):
    files = window.panel.largest.files
    big = files.topLevelItem(1)
    window.panel._opened(big, 0)
    deeper = window.tree.find(str(sample / "docs" / "deep" / "deeper"))
    assert window.map.top is deeper
    assert rows(window) == ["big.bin"] and window.map.selected.name == "big.bin"
    window.go_back()
    assert rows(window)[0] == "archive.zip"


@pytest.mark.gui
def test_the_spotlight_finds_merged_files(window: MainWindow, sample: Path):
    docs = window.tree.find(str(sample / "docs"))
    link = docs.file_names().index("a-link.bin")  # 0 bytes: no block of its own
    holder = window.map.box_holding(docs, link)
    assert holder is not None and holder.dir is docs and holder.kind == tm.FOLDER
    outside = window.tree.find(str(sample / "media"))
    window.zoom_to(docs)
    assert window.map.box_holding(outside, 0) is None  # not in the folder shown


@pytest.mark.gui
def test_list_button_toggles_the_panel(window: MainWindow):
    button = window.list_button
    assert button.text() == "List" and button.isCheckable() and button.isChecked()
    assert window.act_show_list.text() == "Show List"  # the menu keeps its own wording
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert not window.panel.isVisible() and not button.isChecked()
    assert not window.act_show_list.isChecked()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert window.panel.isVisible() and button.isChecked()
    assert "⌘L" in button.toolTip()  # still there after toggling
    window.act_show_list.trigger()  # the menu and ⌘L move the button too
    assert not button.isChecked()
