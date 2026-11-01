"""Finding duplicate files (milestone 14)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from diskmap import finder
from diskmap.gui.list_panel import _CopyRow
from diskmap.gui.main_window import MainWindow
from diskmap.layout.kinds import package_of
from diskmap.scan import duplicates, walker
from diskmap.scan.duplicates import DuplicateFinder
from diskmap.scan.tree import Tree

MB = 1_000_000


def put(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def blob(seed: int, size: int = 2 * MB) -> bytes:
    return bytes((seed + i) % 251 for i in range(256)) * (size // 256)


@pytest.fixture
def tree(sample: Path) -> Tree:
    put(sample / "a" / "song.mp3", blob(1))
    put(sample / "b" / "song copy.mp3", blob(1))
    put(sample / "c" / "song again.mp3", blob(1))
    put(sample / "a" / "other.mp3", blob(2))  # same length, different contents
    middle = bytearray(blob(1))
    middle[len(middle) // 2] ^= 0xFF  # same start and end, different middle
    put(sample / "b" / "almost.mp3", bytes(middle))
    put(sample / "a" / "small.txt", b"x" * 1000)
    put(sample / "b" / "small.txt", b"x" * 1000)  # too small to bother with
    os.link(sample / "a" / "song.mp3", sample / "a" / "song link.mp3")  # shares its space
    return walker.Scanner(str(sample)).run()


def find(tree: Tree, tmp_path: Path, **kwargs) -> duplicates.Duplicates:
    return DuplicateFinder(tree, tree.root, cache=tmp_path / "hashes.sqlite3", **kwargs).run()


def same_file(name: str) -> str:
    # song.mp3 and its hard link are one file: the scan counts whichever it meets first.
    return "song.mp3" if name == "song link.mp3" else name


def names(group: duplicates.Group) -> list[str]:
    return [same_file(c.name) for c in group.copies]


def test_finds_identical_files_only(tree: Tree, tmp_path: Path):
    found = find(tree, tmp_path)
    assert [names(g) for g in found.groups] == [["song.mp3", "song copy.mp3", "song again.mp3"]]
    group = found.groups[0]
    assert group.size == len(blob(1)) and group.extra == 2 * group.copies[0].alloc
    assert found.extra == group.extra
    # Read in full: the three copies and almost.mp3, which matched at both ends.
    assert found.candidates == 5 and found.hashed == 4


def test_remembered_hashes(tree: Tree, tmp_path: Path, sample: Path):
    assert find(tree, tmp_path).hashed == 4
    again = find(tree, tmp_path)
    assert again.hashed == 0 and len(again.groups) == 1  # nothing read twice
    put(sample / "c" / "song again.mp3", blob(3))  # changed since: read again
    os.utime(sample / "c" / "song again.mp3", (1, 1))
    changed = find(walker.Scanner(str(sample)).run(), tmp_path)
    assert names(changed.groups[0]) == ["song.mp3", "song copy.mp3"]


def test_unreadable_files_are_counted(tree: Tree, tmp_path: Path, sample: Path):
    locked = sample / "b" / "song copy.mp3"
    locked.chmod(0)
    try:
        found = find(tree, tmp_path)
    finally:
        locked.chmod(0o644)
    assert found.unreadable == 1
    assert names(found.groups[0]) == ["song.mp3", "song again.mp3"]


def test_stopping(tree: Tree, tmp_path: Path):
    f = DuplicateFinder(tree, tree.root, cache=tmp_path / "hashes.sqlite3")
    f.cancel()
    found = f.run()
    assert found.cancelled and not found.groups
    assert f.progress().stage


def test_clones_share_their_space(sample: Path, tmp_path: Path):
    put(sample / "x" / "big.bin", blob(5))
    made = subprocess.run(
        ["/bin/cp", "-c", str(sample / "x" / "big.bin"), str(sample / "x" / "clone.bin")]
    )
    if made.returncode != 0:
        pytest.skip("this volume can't make APFS clones")
    tree = walker.Scanner(str(sample)).run()
    assert find(tree, tmp_path).groups == []  # a clone frees nothing when removed


def test_packages(tree: Tree, sample: Path):
    put(sample / "Viewer.app" / "Contents" / "MacOS" / "viewer", b"x")
    put(sample / "Photos Library.photoslibrary" / "originals" / "0" / "a.heic", b"x")
    t = walker.Scanner(str(sample)).run()
    macos = t.find(str(sample / "Viewer.app" / "Contents" / "MacOS"))
    assert package_of(macos).name == "Viewer.app"
    assert package_of(
        t.find(str(sample / "Photos Library.photoslibrary" / "originals"))
    ).name.endswith(".photoslibrary")
    assert package_of(t.find(str(sample / "a"))) is None
    assert package_of(t.root) is None


@pytest.fixture
def window(qtbot, tree: Tree, sample: Path) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1500, 800)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    return w


def copies(w: MainWindow) -> list[_CopyRow]:
    t = w.panel.duplicates.groups
    return [
        t.topLevelItem(i).child(j)
        for i in range(t.topLevelItemCount())
        for j in range(t.topLevelItem(i).childCount())
    ]


@pytest.mark.gui
def test_finding_duplicates_in_the_window(qtbot, window: MainWindow, sample: Path, monkeypatch):
    assert window.act_find_duplicates.text() == f"Find Duplicates in “{sample.name}”…"
    window.find_duplicates()
    assert window.pages.currentWidget() is window.progress and window.progress.cancel.isVisible()
    window._show_progress()  # the progress page shows the stage
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert window.on_map and window.panel.isVisible()
    assert window.panel.tabs.currentWidget() is window.panel.duplicates
    assert window.info.text().startswith("Found 1 group of duplicates")
    rows = copies(window)
    assert [same_file(r.text(0)) for r in rows] == ["song.mp3", "song copy.mp3", "song again.mp3"]
    window.panel.duplicates.groups.setCurrentItem(rows[1])
    assert window.map.selected.name == "song copy.mp3"
    # Moving copies to the Trash leaves the group once only one is left.
    monkeypatch.setattr(finder, "trash", lambda path: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window.move_to_trash()
    assert [same_file(r.text(0)) for r in copies(window)] == ["song.mp3", "song again.mp3"]
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)  # the save after it
    window.panel.duplicates.groups.setCurrentItem(copies(window)[1])
    window.move_to_trash()
    assert copies(window) == []


@pytest.mark.gui
def test_nothing_inside_a_package_can_be_trashed(qtbot, window: MainWindow, sample: Path):
    put(sample / "Viewer.app" / "Contents" / "Resources" / "song.mp3", blob(1))
    window.open_path(str(sample), rescan=True)
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    window.find_duplicates()
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    inside = next(r for r in copies(window) if ".app/" in r.copy.path)
    assert inside.foreground(0).color().name() != "#000000"  # greyed
    window.panel.duplicates.groups.setCurrentItem(inside)
    assert not window.act_trash.isEnabled()
    assert window.act_trash.text() == "Can't Move to Trash: Inside Viewer.app"
    app = window.tree.find(str(sample / "Viewer.app"))
    window.map.select(window.map.box_for(app))
    assert window.act_trash.isEnabled()  # the whole app can still go


@pytest.mark.gui
def test_the_delete_key_trashes_the_chosen_copy(qtbot, window: MainWindow, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    trashed = []
    asked = []
    monkeypatch.setattr(finder, "trash", trashed.append)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes,
    )
    window.find_duplicates()
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    groups = window.panel.duplicates.groups
    QTest.keyClick(groups, Qt.Key.Key_Backspace)  # nothing chosen yet: nothing happens
    assert not trashed
    groups.setCurrentItem(copies(window)[1])
    QTest.keyClick(groups, Qt.Key.Key_Backspace)  # the Mac's delete key
    assert asked and trashed[0].endswith("song copy.mp3")  # asked first, as always
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    # The Largest list too, and fn-delete.
    window.panel.tabs.setCurrentWidget(window.panel.largest)
    window.panel.largest.min_size.setCurrentIndex(0)
    files = window.panel.largest.files
    files.setCurrentItem(files.topLevelItem(0))
    QTest.keyClick(files, Qt.Key.Key_Delete)
    assert len(trashed) == 2


@pytest.mark.gui
def test_the_delete_key_cant_reach_inside_a_package(
    qtbot, window: MainWindow, sample: Path, monkeypatch
):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    trashed = []
    monkeypatch.setattr(finder, "trash", trashed.append)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    put(sample / "Viewer.app" / "Contents" / "Resources" / "song.mp3", blob(1))
    window.open_path(str(sample), rescan=True)
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    window.find_duplicates()
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    groups = window.panel.duplicates.groups
    groups.setCurrentItem(next(r for r in copies(window) if ".app/" in r.copy.path))
    QTest.keyClick(groups, Qt.Key.Key_Backspace)
    assert trashed == []
