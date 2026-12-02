"""Seeing small files beside big folders: opening a block of small items, and the This Folder tab."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from diskmap import finder
from diskmap.gui import items
from diskmap.gui.list_panel import _EntryRow
from diskmap.gui.main_window import MainWindow
from diskmap.layout import treemap as tm
from diskmap.scan import walker
from diskmap.scan.tree import Tree
from helpers import write

MB = 1_000_000


@pytest.fixture
def tree(sample: Path) -> Tree:
    write(sample / "huge" / "a.bin", 200 * MB)
    write(sample / "huge" / "b.bin", 150 * MB)
    for i in range(6):
        write(sample / f"note{i}.md", 2000 + i * 100)
    return walker.Scanner(str(sample)).run()


def test_layout_of_just_the_small_items(tree: Tree):
    root = tm.layout(tree.root, 0, 0, 600, 400)
    small = next(b for b in root.children if b.kind == tm.SMALL)
    merged = small.index
    only = tm.layout(tree.root, 0, 0, 600, 400, small_only=merged)
    assert only.size == small.size
    names = {b.name for b in only.walk() if b.kind == tm.FILE}
    assert {f"note{i}.md" for i in range(6)} <= names
    assert "huge" not in {b.name for b in only.children}  # the big folder is left out


@pytest.fixture
def window(qtbot, tree: Tree, sample: Path) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 450)  # the notes, under 6 px² each, merge into a block of small items
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    # After a resize the map keeps its old layout for 60 ms: wait for the one at this size.
    qtbot.waitUntil(lambda: round(w.map.ensure_layout().w) == w.map.width(), timeout=2_000)
    return w


@pytest.mark.gui
def test_opening_the_small_items(qtbot, window: MainWindow, sample: Path):
    small = next(b for b in window.map.ensure_layout().children if b.kind == tm.SMALL)
    assert window.act_small.isEnabled()
    window._on_activated(items.item_for(small, window.tree))  # a double-click on the block
    assert window.map.small_only == small.index
    assert window.map.top is window.tree.root
    assert f"<b>{small.index} small items</b>" in window.crumb.text()
    files = {b.name for b in window.map.ensure_layout().walk() if b.kind == tm.FILE}
    assert "note0.md" in files
    assert window.act_back.isEnabled()
    window.go_back()  # back to all of the folder
    assert window.map.small_only == 0 and "small items" not in window.crumb.text()
    window.show_small_items()  # Go ▸ Show Small Items does the same, however small the block
    assert window.map.small_only == small.index
    window._on_crumb(str(len(window.tree.root.parts())))  # the folder's link in the path
    assert window.map.small_only == 0
    window.show_small_items()
    window.zoom_to(window.tree.find(str(sample / "huge")))  # going elsewhere closes it too
    assert window.map.small_only == 0


def rows(w: MainWindow) -> list[str]:
    t = w.panel.folder.entries
    return [t.topLevelItem(i).text(0) for i in range(t.topLevelItemCount())]


@pytest.mark.gui
def test_this_folder_tab(qtbot, window: MainWindow, sample: Path, monkeypatch):
    if not window.act_show_list.isChecked():
        window.act_show_list.trigger()
    window.panel.tabs.setCurrentWidget(window.panel.folder)
    names = rows(window)
    assert names[0] == "huge/" and "note0.md" in names and "a.bin" in names
    assert window.panel.folder.summary.text().startswith(
        f"{len(window.tree.root.dirs)} folders and {len(window.tree.root.file_names())} files"
    )
    # A small file has no block: pointing at it lights up the block it's merged into.
    t = window.panel.folder.entries
    note = next(
        t.topLevelItem(i)
        for i in range(t.topLevelItemCount())
        if t.topLevelItem(i).text(0) == "note0.md"
    )
    assert isinstance(note, _EntryRow)
    t.itemEntered.emit(note, 0)
    spot = window.map.box_holding(*window.map.spotlight)
    assert spot is not None and spot.kind == tm.SMALL
    # Choosing it, then the delete key, moves it to the Trash (after asking).
    trashed = []
    monkeypatch.setattr(finder, "trash", trashed.append)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    t.setCurrentItem(note)
    assert window.map.selected.name == "note0.md"
    QTest.keyClick(t, Qt.Key.Key_Backspace)
    assert trashed and trashed[0].endswith("note0.md")
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert "note0.md" not in rows(window)
    # Double-clicking a folder opens it, and the tab follows.
    huge = next(
        t.topLevelItem(i)
        for i in range(t.topLevelItemCount())
        if t.topLevelItem(i).text(0) == "huge/"
    )
    t.itemDoubleClicked.emit(huge, 0)
    assert window.map.top.name == "huge" and rows(window) == ["a.bin", "b.bin"]


@pytest.mark.gui
def test_this_folder_leaves_out_ignored_items(qtbot, window: MainWindow):
    if not window.act_show_list.isChecked():
        window.act_show_list.trigger()
    window.panel.tabs.setCurrentWidget(window.panel.folder)
    window.settings.add_ignore("*.md")
    window._change_settings(window.settings)
    assert not any(n.endswith(".md") for n in rows(window))
