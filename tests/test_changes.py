"""Comparing with an earlier scan (milestone 13)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from diskmap import finder
from diskmap.gui import items
from diskmap.gui.main_window import MainWindow
from diskmap.layout import changes
from diskmap.layout.changes import Comparison
from diskmap.scan import store, walker
from diskmap.scan.tree import Tree
from helpers import write

MB = 1_000_000


def scan(path: Path) -> Tree:
    return walker.Scanner(str(path)).run()


@pytest.fixture
def before(sample: Path) -> Tree:
    write(sample / "videos" / "trip.mov", 3 * MB)
    write(sample / "videos" / "grows.mov", 2 * MB)
    write(sample / "videos" / "shrinks.mov", 4 * MB)
    write(sample / "old" / "archive.zip", 5 * MB)
    write(sample / "docs" / "tiny.txt", 1000)
    return scan(sample)


def change_disk(sample: Path) -> None:
    write(sample / "videos" / "grows.mov", 6 * MB)
    write(sample / "videos" / "shrinks.mov", 1 * MB)
    (sample / "videos" / "trip.mov").unlink()
    write(sample / "videos" / "new.mov", 2 * MB)
    for f in (sample / "old").iterdir():
        f.unlink()
    (sample / "old").rmdir()
    write(sample / "fresh" / "a.bin", 3 * MB)
    write(sample / "docs" / "tiny.txt", 9000)  # a small change: only in its folder's total


def test_what_changed(sample: Path, before: Tree):
    change_disk(sample)
    after = scan(sample)
    c = Comparison(after, before).run()
    found = {(e.path.rsplit("/", 1)[-1], e.how) for e in c.entries}
    assert found == {
        ("grows.mov", changes.GREW),
        ("shrinks.mov", changes.SHRANK),
        ("trip.mov", changes.REMOVED),
        ("new.mov", changes.NEW),
        ("old", changes.REMOVED),
        ("fresh", changes.NEW),
    }
    assert [abs(e.change) for e in c.entries] == sorted(
        (abs(e.change) for e in c.entries), reverse=True
    )
    root_change = after.root.size - before.root.size
    assert c.change_in(after.root) == root_change
    videos = after.find(str(sample / "videos"))
    assert c.folder_status(videos) == ("", 0)  # 9 MB before and after, though its files changed
    grows = videos.file_names().index("grows.mov")
    how, change = c.file_status(videos, grows)
    assert how == changes.GREW and change > 3 * MB
    fresh = after.find(str(sample / "fresh"))
    assert c.folder_status(fresh) == (changes.NEW, fresh.size)
    assert c.file_status(fresh, 0)[0] == changes.NEW  # inside a new folder
    docs = after.find(str(sample / "docs"))
    assert c.small[docs] > 0  # tiny.txt grew a little
    assert c.file_status(docs, docs.file_names().index("tiny.txt")) == ("", 0)


def test_unchanged_and_moved(sample: Path, before: Tree):
    # A file moved from one subfolder to another changes neither the folder holding both, nor
    # its count, so every folder has to be looked into.
    (sample / "docs" / "deep" / "deeper" / "big.bin").rename(sample / "docs" / "deep" / "big.bin")
    c = Comparison(scan(sample), before).run()
    found = {(e.path.rsplit("/", 1)[-1], e.how) for e in c.entries}
    assert found == set()  # big.bin is 200 KB: below FILE_MIN, so only folder totals show it
    deep = c.now.find(str(sample / "docs" / "deep"))
    deeper = c.now.find(str(sample / "docs" / "deep" / "deeper"))
    assert c.folder_status(deeper)[0] == changes.SHRANK
    assert c.small[deep] > 0 and c.small[deeper] < 0
    media = c.now.find(str(sample / "media"))
    assert c.folder_status(media) == ("", 0) and c.file_status(media, 0) == ("", 0)


def test_unreadable_folders_cant_be_compared(sample: Path, before: Tree):
    locked = sample / "media"
    locked.chmod(0)
    try:
        after = scan(sample)
    finally:
        locked.chmod(0o755)
    c = Comparison(after, before).run()
    media = after.find(str(locked))
    assert media in c.not_comparable and c.folder_status(media) is None


def test_slices_and_the_entry_limit(sample: Path, before: Tree, monkeypatch):
    change_disk(sample)
    after = scan(sample)
    whole = Comparison(after, before).run()
    sliced = Comparison(after, before)
    steps = 0
    while not sliced.step(1):
        steps += 1
    assert steps > 3 and [e.path for e in sliced.entries] == [e.path for e in whole.entries]
    monkeypatch.setattr(changes, "MAX_ENTRIES", 2)
    top = Comparison(after, before).run()
    assert [e.path for e in top.entries] == [e.path for e in whole.entries[:2]]


@pytest.fixture
def window(qtbot, sample: Path, before: Tree) -> MainWindow:
    before.scanned_at = time.time() - 86_400
    store.save(before)  # the earlier scan; a rescan below keeps it in the history
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1500, 800)
    w.show()
    change_disk(sample)
    w.open_path(str(sample), rescan=True)
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    if not w.act_show_list.isChecked():
        w.act_show_list.trigger()
    w.panel.tabs.setCurrentWidget(w.panel.changes)
    return w


def compare(qtbot, w: MainWindow) -> None:
    [earlier] = store.list_history(str(w.tree.real_root))
    w.compare_with(str(earlier.path))
    qtbot.waitUntil(lambda: w.comparison is not None, timeout=10_000)


@pytest.mark.gui
def test_a_quick_comparison_stays_in_the_status_bar(qtbot, window: MainWindow, monkeypatch):
    """The comparison can be ready before the job that loaded the earlier scan has finished."""

    def at_once(step, done):
        while not step():
            pass
        done()

    monkeypatch.setattr(window._compare_work, "start", at_once)
    compare(qtbot, window)
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert window.info.text().startswith("Since ")


@pytest.mark.gui
def test_comparing_in_the_window(qtbot, window: MainWindow, sample: Path):
    combo = window.panel.changes.earlier
    assert combo.count() == 2 and combo.itemText(0) == "Don't compare"
    window._fill_compare_menu()
    assert len(window.compare_menu.actions()) == 1
    compare(qtbot, window)
    assert window.map.changes is window.comparison
    assert window.info.text().startswith("Since ")
    rows = window.panel.changes.changes
    names = {rows.topLevelItem(i).text(1) for i in range(rows.topLevelItemCount())}
    assert {"fresh/", "old/", "grows.mov", "trip.mov"} <= names
    summary = window.panel.changes.summary.text().replace("<b>", "").replace("</b>", "")
    assert summary.endswith(("more used in sample.", "less used in sample."))
    videos = window.tree.find(str(sample / "videos"))
    item = items.file_item(window.tree, videos, videos.file_names().index("grows.mov"))
    card = window._describe(item)
    change = dict(card.rows)["Change"]
    assert change.startswith("+") and "was 2.0 MB" in change
    window.stop_comparing()
    assert window.map.changes is None and window.comparison is None
    assert "Choose an earlier scan" in window.panel.changes.summary.text()


@pytest.mark.gui
def test_the_bar_above_the_map_stops_comparing(qtbot, window: MainWindow):
    bar = window.compare_bar
    assert not bar.isVisible()
    compare(qtbot, window)
    assert bar.isVisible()
    assert window._since in bar.text.text()
    bar.stop_button.click()
    assert not bar.isVisible()
    assert window.map.changes is None and window.comparison is None


@pytest.mark.gui
def test_the_bar_goes_away_if_the_earlier_scan_cant_be_loaded(
    qtbot, window: MainWindow, monkeypatch
):
    def broken(path):
        raise ValueError("damaged")

    monkeypatch.setattr("diskmap.gui.window.compare.store.load", broken)
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.warning", lambda *a: None)
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.critical", lambda *a: None)
    [earlier] = store.list_history(str(window.tree.real_root))
    window.compare_with(str(earlier.path))
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    qtbot.waitUntil(lambda: not window.compare_bar.isVisible(), timeout=5_000)
    assert window._compare_path is None


@pytest.mark.gui
def test_choosing_colors_stops_comparing(qtbot, window: MainWindow):
    """The change colors would hide the colors asked for, so the button seemed to do nothing."""
    window.act_colour_kind.trigger()
    button = window.act_colour_toggle
    assert button.isChecked()
    compare(qtbot, window)
    assert window.map.changes is not None
    assert not button.isChecked()  # the map isn't colored by kind now

    button.trigger()
    assert window.map.changes is None and not window.act_stop_comparing.isEnabled()
    qtbot.waitUntil(lambda: window.map.kinds is not None, timeout=10_000)
    assert button.isChecked() and window.act_colour_kind.isChecked()

    compare(qtbot, window)
    window.act_colour_folder.trigger()
    assert window.map.changes is None and window.map.kinds is None
    assert not button.isChecked()

    window.act_colour_kind.trigger()
    compare(qtbot, window)
    window.stop_comparing()
    assert button.isChecked()  # back to the colors from before


@pytest.mark.gui
def test_choosing_colors_while_the_earlier_scan_loads(qtbot, window: MainWindow):
    [earlier] = store.list_history(str(window.tree.real_root))
    window.compare_with(str(earlier.path))
    window.act_colour_toggle.trigger()
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    qtbot.wait(100)
    assert window._then is None and window.map.changes is None
    assert window.act_colour_toggle.isChecked()


@pytest.mark.gui
def test_comparison_follows_changes(qtbot, window: MainWindow, sample: Path, monkeypatch):
    compare(qtbot, window)
    first = window.comparison
    monkeypatch.setattr(finder, "trash", lambda path: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    fresh = window.tree.find(str(sample / "fresh"))
    window.map.select_item(items.folder_item(window.tree, fresh))
    window.move_to_trash()
    qtbot.waitUntil(lambda: window.comparison is not first, timeout=10_000)
    assert "fresh" not in {e.path.rsplit("/", 1)[-1] for e in window.comparison.entries}
    other = sample.parent / "other"
    write(other / "x.bin", 1000)
    # Nothing opens while the change is still being saved, which takes longer on a slow Mac.
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    window.open_path(str(other))  # another folder: comparing stops
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert window.comparison is None and window.map.changes is None


@pytest.mark.gui
def test_no_earlier_scans_yet(qtbot, sample: Path):
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    assert w.panel.changes.earlier.itemText(0) == "No earlier scans yet"
    assert not w.panel.changes.earlier.isEnabled()
    w._fill_compare_menu()
    assert not w.compare_menu.actions()[0].isEnabled()
