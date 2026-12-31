"""The cleanup basket: what it holds, checking before moving, and moving it from the window."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from diskmap import basket, finder
from diskmap.basket import Basket
from diskmap.gui.main_window import MainWindow
from diskmap.scan import cloud
from diskmap.scan.tree import Tree
from diskmap.scan.walker import Scanner
from helpers import write


@pytest.fixture
def trashed(monkeypatch) -> list[str]:
    """Stand in for the Trash: delete the test's own file or folder and note its path."""
    gone: list[str] = []

    def trash(path: str) -> str:
        gone.append(path)
        shutil.rmtree(path) if os.path.isdir(path) else os.unlink(path)
        return ""

    monkeypatch.setattr(finder, "trash", trash)
    return gone


def scan(root: Path) -> Tree:
    return Scanner(str(root)).run()


def test_nothing_is_in_it_twice():
    b = Basket()
    assert b.add("/x/a/one", False) and b.add("/x/ab", False)
    assert not b.add("/x/a/one", False)
    assert b.add("/x/a", True)  # takes the place of what's inside it, and only that
    assert len(b) == 2 and "/x/a/one" not in b and "/x/ab" in b
    assert b.holder("/x/a/one") == "/x/a" and not b.add("/x/a/one", False)
    assert b.holder("/x/ab") is None
    b.take_out("/x/a")
    assert len(b) == 1
    b.clear()
    assert not len(b)


def test_it_follows_the_tree(sample: Path):
    tree = scan(sample)
    b = Basket()
    b.add(f"{sample}/docs", True)
    b.add(f"{sample}/a.bin", False)
    b.add(f"{sample}/no such", False)
    assert [i.name for i in b.held(tree)] == ["docs", "a.bin"] and len(b) == 2
    tree.remove_dir(tree.find(f"{sample}/docs"))
    assert [i.name for i in b.held(tree)] == ["a.bin"]
    b.add(str(sample), True)
    assert [i.name for i in b.held(tree)] == []  # never the scan's own folder


def test_whats_changed_since_the_scan_stays(sample: Path, trashed: list[str], monkeypatch):
    for name in ("same", "grown", "touched", "gone", "now-a-folder"):
        write(sample / "f" / name, 1000)
    for name in ("folder", "now-a-link"):
        write(sample / name / "x", 1000)
    tree = scan(sample)
    b = Basket()
    for f in ("same", "grown", "touched", "gone", "now-a-folder"):
        b.add(f"{sample}/f/{f}", False)
    b.add(f"{sample}/folder", True)
    b.add(f"{sample}/now-a-link", True)
    write(sample / "f" / "grown", 2000)
    os.utime(sample / "f" / "touched", (1, 1))
    (sample / "f" / "gone").unlink()
    (sample / "f" / "now-a-folder").unlink()
    (sample / "f" / "now-a-folder").mkdir()
    shutil.move(sample / "now-a-link", sample / "elsewhere")
    (sample / "now-a-link").symlink_to(sample / "elsewhere")

    plan = basket.plan(tree, b.held(tree))
    assert [i.name for i in plan.ready] == ["same", "folder"] and not trashed
    assert {Path(p).name: why for p, why in plan.left} == {
        "grown": "it has changed since the scan",
        "touched": "it has changed since the scan",
        "gone": "it's gone already",
        "now-a-folder": "it's a folder now",
        "now-a-link": "it isn't a folder any more",
    }
    # Checked again when moving, whatever was planned.
    held = b.held(tree)
    outcomes = basket.move(tree, held)
    assert trashed == [f"{sample}/f/same", f"{sample}/folder"]
    done = {o.path for o in outcomes if o.reason is None}
    freed = basket.forget(tree, [i for i in held if i.path in done])
    assert freed == plan.frees > 0
    assert "same" not in tree.find(f"{sample}/f").file_names()
    assert tree.find(f"{sample}/folder") is None
    assert len(b.held(tree)) == 5


def test_several_files_of_one_folder(sample: Path, trashed: list[str]):
    for i in range(6):
        write(sample / "many" / f"{i}", 1000 * (i + 1))
    tree = scan(sample)
    b = Basket()
    for i in (0, 2, 5):
        b.add(f"{sample}/many/{i}", False)
    held = b.held(tree)
    basket.move(tree, held)
    basket.forget(tree, held)
    left = tree.find(f"{sample}/many")
    assert sorted(left.file_names()) == ["1", "3", "4"]
    assert dict(zip(left.file_names(), left.logical, strict=True)) == {
        "1": 2000, "3": 4000, "4": 5000,
    }  # fmt: skip
    assert tree.root.size == scan(sample).root.size


def test_a_hard_link_can_go(sample: Path):
    tree = scan(sample)
    b = Basket()
    b.add(f"{sample}/a.bin", False)
    b.add(f"{sample}/docs/a-link.bin", False)
    assert len(basket.plan(tree, b.held(tree)).ready) == 2


def test_clones_of_what_stays_free_nothing(tmp_path: Path):
    root = tmp_path / "c"
    write(root / "one", 1_000_000)
    subprocess.run(["/bin/cp", "-c", root / "one", root / "two"], check=True)
    tree = scan(root)
    b = Basket()
    b.add(f"{root}/one", False)
    assert basket.plan(tree, b.held(tree)).frees == 0
    b.add(f"{root}/two", False)
    assert basket.plan(tree, b.held(tree)).frees >= 1_000_000


def test_icloud_drive_is_noticed(tmp_path: Path):
    write(Path(cloud.FOLDER) / "app" / "f", 10)
    tree = scan(tmp_path)
    b = Basket()
    b.add(f"{cloud.FOLDER}/app/f", False)
    assert basket.plan(tree, b.held(tree)).in_cloud


@pytest.fixture
def window(qtbot, sample: Path) -> MainWindow:
    write(sample / "Trip.photoslibrary" / "originals" / "p.jpg", 5000)
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1500, 800)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    return w


def select(w: MainWindow, sample: Path, name: str) -> None:
    """Select a file or folder of the sample on the map."""
    d = w.tree.find(f"{sample}/{name}")
    if d is not None:
        w.map.select_item(w._item(d, -1))
        return
    folder, _, base = f"{sample}/{name}".rpartition("/")
    d = w.tree.find(folder)
    w.map.select_item(w._item(d, d.file_names().index(base)))


@pytest.mark.gui
def test_collecting_and_moving(qtbot, window, sample: Path, trashed, monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes,
    )
    assert not window.basket_button.isVisible()
    for name in ("docs/notes.txt", "media", "a.bin"):
        select(window, sample, name)
        assert window.act_basket_item.text() == "Add to Basket"
        window.act_basket_item.trigger()
        assert "to the basket" in window.info.text()
    assert not trashed and window.act_basket_item.text() == "Take Out of Basket"
    select(window, sample, "media/café.mov")
    assert window.act_basket_item.text() == "In the Basket With “media”"
    assert not window.act_basket_item.isEnabled()
    window.zoom_to(window.tree.find(f"{sample}/media"))  # a folder that's about to go

    window.basket_button.click()
    tab = window.panel.basket
    assert window.panel.tabs.currentWidget() is tab and tab.items.topLevelItemCount() == 3
    assert "Basket (3)" in [window.panel.tabs.tabText(i) for i in range(window.panel.tabs.count())]
    assert "3 Items" in tab.move_button.text()
    tab.move_button.click()
    qtbot.waitUntil(lambda: window.info.text().startswith("Moved 3 items"), timeout=10_000)
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert sorted(trashed) == [f"{sample}/a.bin", f"{sample}/docs/notes.txt", f"{sample}/media"]
    assert len(asked) == 1 and "media" in asked[0] and "put them back" in asked[0]
    assert "other devices" not in asked[0]
    assert window.map.top is window.tree.root
    assert tab.items.topLevelItemCount() == 0 and not window.basket_button.isVisible()
    assert window.tree.find(f"{sample}/media") is None


@pytest.mark.gui
def test_cancelling_moves_nothing(qtbot, window, sample: Path, trashed):
    select(window, sample, "a.bin")
    window.act_basket_item.trigger()
    window.move_basket()  # the question is answered with nothing: see conftest
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    qtbot.wait(50)
    assert not trashed and window.panel.basket.items.topLevelItemCount() == 1


@pytest.mark.gui
def test_what_fails_stays_in_the_basket(qtbot, window, sample: Path, monkeypatch):
    def refuse(path: str) -> str:
        raise OSError("no permission")

    said: list[str] = []
    monkeypatch.setattr(finder, "trash", refuse)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: said.append(a[2]))
    select(window, sample, "a.bin")
    window.act_basket_item.trigger()
    window.move_basket()
    qtbot.waitUntil(lambda: bool(said), timeout=10_000)
    assert "no permission" in said[0] and (sample / "a.bin").exists()
    assert window.panel.basket.items.topLevelItemCount() == 1


@pytest.mark.gui
def test_taking_out(qtbot, window, sample: Path, trashed):
    for name in ("a.bin", "docs", "media"):
        select(window, sample, name)
        window.act_basket_item.trigger()
    window.act_basket_item.trigger()  # media again
    tab = window.panel.basket
    window.act_basket.trigger()
    assert tab.items.topLevelItemCount() == 2 and not tab.take_out.isEnabled()
    tab.items.setCurrentItem(tab.items.topLevelItem(0))
    assert tab.take_out.isEnabled()
    qtbot.keyClick(tab.items, Qt.Key.Key_Backspace)  # out of the basket, not to the Trash
    assert tab.items.topLevelItemCount() == 1
    tab.take_all.click()
    assert tab.items.topLevelItemCount() == 0 and not trashed
    assert not tab.move_button.isEnabled()


@pytest.mark.gui
def test_what_cant_be_added(window, sample: Path):
    select(window, sample, "Trip.photoslibrary/originals/p.jpg")
    assert not window.act_basket_item.isEnabled()  # inside a library
    select(window, sample, "Trip.photoslibrary")
    assert window.act_basket_item.isEnabled()
    window.map.select_item(window._item(window.tree.root, -1))
    assert not window.act_basket_item.isEnabled()
    window.toggle_basket()
    assert not len(window._basket())


@pytest.mark.gui
def test_each_scan_has_its_own(qtbot, window, sample: Path):
    select(window, sample, "a.bin")
    window.act_basket_item.trigger()
    window.open_path(str(sample / "docs"))
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert not window.basket_button.isVisible()
    window.open_path(str(sample), rescan=True)
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert window.basket_button.isVisible()


@pytest.mark.gui
def test_the_list_follows_file_lengths(window, sample: Path):
    window.act_show_list.trigger()
    tab = window.panel.folder
    window.panel.tabs.setCurrentWidget(tab)
    sizes = [tab.entries.topLevelItem(i).size for i in range(tab.entries.topLevelItemCount())]
    window.act_logical.trigger()
    lengths = [tab.entries.topLevelItem(i).size for i in range(tab.entries.topLevelItemCount())]
    assert sizes != lengths and window.panel.logical
