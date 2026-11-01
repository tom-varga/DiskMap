"""Search: finding names in a scan, and showing them on the map (milestone 10)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest

from diskmap.gui.main_window import MainWindow
from diskmap.layout import search
from diskmap.layout import treemap as tm
from diskmap.layout.search import Search
from diskmap.scan import walker
from diskmap.scan.tree import Tree
from helpers import write


def found(tree: Tree, query: str) -> set[str]:
    m = Search(tree, query).run()
    names = {h.name() for h in m.hits}
    assert len(m.hits) == m.count
    return names


@pytest.fixture
def tree(sample: Path) -> Tree:
    write(sample / "docs" / "Invoice 2024.PDF", 30_000)
    write(sample / "docs" / "invoice-old.pdf", 20_000)
    write(sample / "media" / "a+b (1).txt", 100)
    write(sample / "Invoices" / "march.txt", 40_000)
    write(sample / "Invoices" / "april.txt", 40_000)
    return walker.Scanner(str(sample)).run()


def test_part_of_a_name_ignoring_case(tree: Tree):
    assert found(tree, "invoice") == {"Invoice 2024.PDF", "invoice-old.pdf", "Invoices"}
    assert found(tree, "  NOTES ") == set()  # the field trims; Search takes the query as given
    assert found(tree, "NOTES") == {"notes.txt"}
    assert found(tree, "a+b (") == {"a+b (1).txt"}  # no regular expressions
    assert found(tree, "newline") == {"with space and\nnewline"}


def test_wildcards_match_whole_names(tree: Tree):
    assert found(tree, "*.pdf") == {"Invoice 2024.PDF", "invoice-old.pdf"}
    assert found(tree, "*.bin") == {"a.bin", "a-link.bin", "big.bin"}
    assert found(tree, "?.bin") == {"a.bin"}
    assert found(tree, "big") == {"big.bin"}
    assert found(tree, "big*") == {"big.bin"}
    assert found(tree, "ig*") == set()


def test_a_matching_folder_counts_once_with_everything_in_it(tree: Tree):
    m = Search(tree, "invoices").run()
    invoices = tree.find(tree.root.name + "/Invoices")
    assert m.count == 1 and m.dirs == {invoices} and not m.files
    assert m.size == invoices.size
    assert m.inside_match(invoices) and not m.inside_match(tree.root)
    assert m.holding == {invoices, tree.root}


def test_counts_sizes_and_order(tree: Tree):
    m = Search(tree, "invoice").run()
    assert m.count == 3
    assert m.folders == 2  # docs, and the root holding Invoices
    assert [h.name() for h in m.hits] == ["Invoices", "Invoice 2024.PDF", "invoice-old.pdf"]
    assert m.hits[0].is_folder and m.hits[0].folder is tree.root
    docs = tree.find(tree.root.name + "/docs")
    assert m.hits[1].folder is docs and not m.hits[1].is_folder
    assert m.size == sum(h.size for h in m.hits)


def test_only_the_largest_are_kept_for_stepping(tree: Tree, monkeypatch):
    monkeypatch.setattr(search, "MAX_HITS", 2)
    m = Search(tree, "*").run()
    assert m.count > 2 and [h.size for h in m.hits] == sorted(
        (h.size for h in m.hits), reverse=True
    )
    assert len(m.hits) == 2 and m.hits[0].size == max(c.size for c in tree.root.dirs)


def test_slices_find_the_same(tree: Tree):
    s = Search(tree, "*.bin")
    steps = 0
    while not s.step(1):
        steps += 1
    assert steps > 3 and {h.name() for h in s.matches.hits} == {"a.bin", "a-link.bin", "big.bin"}


def test_which_blocks_light_up(tree: Tree):
    root = tm.layout(tree.root, 0, 0, 800, 600)
    m = Search(tree, "*.pdf").run()
    docs = next(b for b in root.walk() if b.kind == tm.FOLDER and b.name == "docs")
    lit = [b.name for b in docs.children if m.lit(b, docs.children)]
    assert sorted(lit) == ["Invoice 2024.PDF", "invoice-old.pdf"]
    assert not m.lit(docs, root.children)  # it holds matches: its contents are lit instead
    # Too small to show its contents: the folder itself lights up.
    tiny = tm.Box(0, 0, 3, 3, tm.FOLDER, 1, docs.size, docs.dir, "docs")
    assert m.lit(tiny, [tiny])
    # Merged into a block of small items: that block lights up.
    small = tm.Box(0, 0, 3, 3, tm.SMALL, 2, 5_000, docs.dir, "", 2)
    shown = [b for b in docs.children if b.name not in ("Invoice 2024.PDF", "invoice-old.pdf")]
    assert m.lit(small, [*shown, small])
    assert not m.lit(small, [*docs.children, small])  # both have their own blocks


@pytest.fixture
def window(qtbot, tree: Tree, sample: Path) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    return w


def type_search(window: MainWindow, text: str) -> None:
    window.search.setText(text)
    window.finder.finish_now()


@pytest.mark.gui
def test_search_field_dims_the_rest_of_the_map(qtbot, window: MainWindow):
    assert window.act_find.shortcut() == QKeySequence(QKeySequence.StandardKey.Find)
    type_search(window, "*.pdf")
    m = window.map.matches
    assert m is not None and m.count == 2
    assert window.info.text().startswith(
        f"2 matches for “*.pdf” in {window.root_name} (1 folder"
    )  # in the folder shown, which is the whole scan here
    overlay = window.map.render_overlay().toImage()
    dpr = overlay.devicePixelRatio()
    root = window.map.ensure_layout()
    pdf = next(b for b in root.walk() if b.name == "invoice-old.pdf")
    other = next(b for b in root.walk() if b.name == "big.bin")

    def alpha(b: tm.Box) -> int:
        return overlay.pixelColor(int((b.x + b.w / 2) * dpr), int((b.y + b.h / 2) * dpr)).alpha()

    assert alpha(pdf) == 0 and alpha(other) > 0
    QTest.keyClick(window.search, Qt.Key.Key_Escape)
    assert window.search.text() == "" and window.map.matches is None
    assert "matches" not in window.info.text()


@pytest.mark.gui
def test_typing_searches_after_a_pause(qtbot, window: MainWindow):
    window.search.setText("notes")
    assert window.finder.busy and window.map.matches is None
    qtbot.waitUntil(lambda: window.map.matches is not None, timeout=3000)
    assert window.map.matches.count == 1
    window.search.setText("")  # cleared at once
    assert window.map.matches is None and not window.finder.busy


@pytest.mark.gui
def test_return_lists_the_matches_without_zooming(qtbot, window: MainWindow, sample: Path):
    window.zoom_to(window.tree.find(str(sample / "docs")))
    window.search.setText("*.pdf")
    QTest.keyClick(window.search, Qt.Key.Key_Return)  # before the typing pause is even over
    assert window.panel.isVisible() and window.panel.tabs.currentWidget() is window.panel.searching
    rows = window.panel.searching.matches
    assert rows.currentItem().text(0) == "Invoice 2024.PDF" and rows.hasFocus()
    assert window.map.selected.name == "Invoice 2024.PDF"
    assert window.map.top.name == "docs"  # the map didn't move
    QTest.keyClick(rows, Qt.Key.Key_Down)  # the arrow keys move through them
    assert window.map.selected.name == "invoice-old.pdf"


def test_find_next_shows_each_match_largest_first(qtbot, window: MainWindow, sample: Path):
    type_search(window, "invoice")
    window.act_find_next.trigger()
    assert window.map.selected.name == "Invoices"
    assert window.info.text().startswith(f"Match 1 of 3: {sample / 'Invoices'}")
    window.act_find_next.trigger()
    assert window.map.selected.name == "Invoice 2024.PDF"
    window.act_find_previous.trigger()
    window.act_find_previous.trigger()  # wraps round to the last
    assert window.map.selected.name == "invoice-old.pdf"
    assert window.map.top.name in ("docs", window.tree.root.name)


@pytest.mark.gui
def test_a_small_match_is_zoomed_to(qtbot, window: MainWindow, sample: Path):
    type_search(window, "big.bin")
    window.find_next()
    box = window.map.box_for(window.map.matches.hits[0].dir, window.map.matches.hits[0].index)
    assert box is not None and box.kind == tm.FILE and box.name == "big.bin"
    assert box.w >= 40 and box.h >= 24  # big enough to see
    assert window.map.selected.name == "big.bin"
    window.go_back()  # the zoom is in the history, like any other
    assert window.map.top is window.tree.root


@pytest.mark.gui
def test_search_follows_changes_to_the_scan(qtbot, window: MainWindow, sample: Path, monkeypatch):
    from diskmap import finder

    monkeypatch.setattr(finder, "trash", lambda path: None)
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    type_search(window, "*.pdf")
    window.find_next()
    assert window.map.selected.name == "Invoice 2024.PDF"
    window.move_to_trash()
    window.finder.finish_now()
    assert window.map.matches.count == 1


def test_searching_a_folder_with_or_without_its_folders(tree: Tree):
    docs = tree.find(tree.root.name + "/docs")
    inside = Search(tree, "*.pdf", top=docs).run()
    assert {h.name() for h in inside.hits} == {"Invoice 2024.PDF", "invoice-old.pdf"}
    direct = Search(tree, "*.bin", top=docs, inside=False).run()
    assert {h.name() for h in direct.hits} == {"a-link.bin"}  # not big.bin, deeper down
    folders = Search(tree, "deep", top=docs, inside=False).run()
    assert [h.name() for h in folders.hits] == ["deep"]  # folders directly in it count


@pytest.mark.gui
def test_search_results_as_a_list(qtbot, window: MainWindow, sample: Path):
    if not window.act_show_list.isChecked():
        window.act_show_list.trigger()
    tab = window.panel.searching
    type_search(window, "*.pdf")
    assert window.panel.tabs.currentWidget() is tab  # the results come to the front
    names = [tab.matches.topLevelItem(i).text(0) for i in range(tab.matches.topLevelItemCount())]
    assert names == ["Invoice 2024.PDF", "invoice-old.pdf"]
    assert "2 matches" in tab.summary.text() and f"in {window.root_name}" in tab.summary.text()
    tab.matches.setCurrentItem(tab.matches.topLevelItem(1))
    assert window.map.selected.name == "invoice-old.pdf"
    # Only directly in the folder shown: *.bin in the scan's top folder is just a.bin.
    window.go_top()
    tab.look_in.setCurrentIndex(2)
    type_search(window, "*.bin")
    names = [tab.matches.topLevelItem(i).text(0) for i in range(tab.matches.topLevelItemCount())]
    assert names == ["a.bin"]
    assert f"directly in {sample.name}" in tab.summary.text()
    # In the folder shown (and below): from docs, big.bin too, and the folder stays as typed
    # even when Find Next zooms in.
    window.zoom_to(window.tree.find(str(sample / "docs")))
    tab.look_in.setCurrentIndex(1)
    window.finder.finish_now()
    assert {h.name() for h in window.map.matches.hits} == {"big.bin", "a-link.bin"}
    window.find_next()
    assert window.finder.scope_path == str(sample / "docs")
    tab.look_in.setCurrentIndex(0)
    window.finder.finish_now()
    assert "a.bin" in {h.name() for h in window.map.matches.hits}
    window.search.setText("")
    assert tab.matches.topLevelItemCount() == 0 and "Type in the search field" in tab.summary.text()


@pytest.mark.gui
def test_look_in_is_remembered(qtbot, window: MainWindow):
    from diskmap.settings import Settings

    look_in = window.panel.searching.look_in
    assert look_in.currentData() == "below" and window.finder.mode == "below"  # the default
    look_in.setCurrentIndex(look_in.findData("here"))
    assert Settings.load().search_scope == "here" and window.finder.mode == "here"
    again = MainWindow()
    qtbot.addWidget(again)
    assert again.panel.searching.look_in.currentData() == "here"
    assert again.finder.mode == "here"
