"""Scanning only the folders a first scan couldn't read, as root, and putting them in place."""

from __future__ import annotations

import dataclasses
import errno
import json
import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from click.testing import CliRunner
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from diskmap.cli import main
from diskmap.gui.main_window import MainWindow
from diskmap.gui.unseen_dialog import UnseenDialog
from diskmap.scan import access, store, volumes, walker
from diskmap.scan.unseen import Unseen
from helpers import write

pytestmark = pytest.mark.skipif(os.geteuid() == 0, reason="root reads every folder")


@pytest.fixture
def locked(sample: Path) -> Iterator[list[Path]]:
    """Two folders in ``sample`` that only their owner could open, once locked with mode 000."""
    folders = [sample / "private", sample / "docs" / "secret"]
    write(folders[0] / "diary.txt", 40_000)
    write(folders[0] / "inner" / "photo.jpg", 120_000)
    write(folders[1] / "keys.bin", 7_000)
    for f in folders:
        f.chmod(0)
    yield folders
    for f in folders:
        f.chmod(0o755)  # so pytest can remove them


def as_admin(locked: list[Path]):
    """Stand-in for osascript: unlock the folders, as root would read them, then run the worker."""

    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        for f in locked:
            f.chmod(0o755)
        return subprocess.run(command, capture_output=True, text=True)

    return run


def test_only_folders_an_administrator_could_read_are_locked(sample: Path, locked: list[Path]):
    tree = walker.Scanner(str(sample)).run()
    found = access.locked(tree.denied())
    assert sorted(d.path() for d in found) == sorted(str(f) for f in locked)
    assert all(d.error == errno.EACCES and not d.dirs and not d.names for d in found)
    tree.denied()[0].error = errno.EPERM  # privacy protection: root can't read it either
    assert len(access.locked(tree.denied())) == 1


def test_filling_in_matches_a_full_scan(sample: Path, locked: list[Path]):
    tree = walker.Scanner(str(sample)).run()
    old = access.locked(tree.denied())
    for f in locked:
        f.chmod(0o755)
    fresh = [walker.Scanner(tree.real_path(d), display_root=d.path()).run() for d in old]
    tree.fill_in(zip(old, fresh, strict=True))
    full = walker.Scanner(str(sample)).run()
    assert (tree.root.size, tree.root.logical_size, tree.root.count) == (
        full.root.size,
        full.root.logical_size,
        full.root.count,
    )
    assert not tree.denied()
    secret = tree.find(str(sample / "docs" / "secret"))
    assert secret is not None and secret.parent is tree.find(str(sample / "docs"))
    assert tree.find(str(sample / "docs")).size == full.find(str(sample / "docs")).size


def test_worker_scans_a_list_of_folders(sample: Path, tmp_path: Path):
    out, progress, listing = tmp_path / "out", tmp_path / "progress.json", tmp_path / "list.json"
    out.mkdir()
    folders = [[str(sample / "docs"), "/Shown/docs"], [str(sample / "media"), "/Shown/media"]]
    listing.write_text(json.dumps(folders))
    args = [
        "scan-worker",
        "--folders",
        str(listing),
        "--out",
        str(out),
        "--progress",
        str(progress),
    ]
    result = CliRunner().invoke(main, args)
    assert result.exit_code == 0, result.output
    docs, media = (store.load(out / f"{i}{store.SUFFIX}") for i in range(2))
    assert docs.root.name == "/Shown/docs" and media.root.name == "/Shown/media"
    assert json.loads(progress.read_text())["files"] == docs.root.count + media.root.count


def test_worker_needs_a_folder_to_scan(tmp_path: Path):
    result = CliRunner().invoke(main, ["scan-worker", "--out", str(tmp_path / "x")])
    assert result.exit_code != 0 and "--folders" in result.output


def test_admin_folder_scan(sample: Path, locked: list[Path], monkeypatch):
    monkeypatch.setattr(access, "run_as_admin", as_admin(locked))
    folders = [(str(f), f"/Shown/{f.name}") for f in locked]
    scan = access.AdminFolderScan(folders, 2)
    trees = scan.run()
    assert trees is not None and [t.root.name for t in trees] == ["/Shown/private", "/Shown/secret"]
    assert trees[0].root.count == 2 and trees[1].root.count == 1
    assert not os.path.exists(os.path.dirname(scan.progress_path))  # temporary folder removed


def test_stopped_admin_folder_scan_returns_nothing(sample: Path, locked: list[Path], monkeypatch):
    monkeypatch.setattr(access, "run_as_admin", as_admin(locked))
    scan = access.AdminFolderScan([(str(f), str(f)) for f in locked], 2)
    scan.cancel()  # Stop pressed while macOS asks for the password
    assert scan.run() is None


@pytest.fixture
def window(qtbot, sample: Path, locked: list[Path]) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    return w


@pytest.mark.gui
def test_locked_folders_button(qtbot, window: MainWindow, sample: Path, locked, monkeypatch):
    assert window.locked_button.isVisibleTo(window)
    assert window.act_admin_locked.text() == "Scan 2 Locked Folders as Administrator…"
    xs = [
        b.mapTo(window, b.rect().topLeft()).x()
        for b in (window.rescan_button, window.locked_button, window.admin_button)
    ]
    assert xs == sorted(xs)  # Rescan, then the locked folders, then the full admin rescan
    window.map.set_top(window.tree.find(str(sample / "docs")))  # zoomed in: stays there
    before = window.tree.root.count
    seen = []

    def slow_admin(command):
        seen.append(window.pages.currentWidget() is window.progress)
        time.sleep(0.2)  # the password prompt
        return as_admin(locked)(command)

    monkeypatch.setattr(access, "run_as_admin", slow_admin)
    QTest.mouseClick(window.locked_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert seen == [True]
    assert window.on_map and window.map.top.path() == str(sample / "docs")
    assert window.tree.root.count == before + 3
    assert not window.locked_button.isVisibleTo(window)
    assert not window.act_admin_locked.isEnabled()
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)  # the save
    assert store.load(store.path_for(str(sample))).root.count == before + 3


@pytest.mark.gui
def test_stopping_leaves_the_scan_as_it_was(qtbot, window: MainWindow, locked, monkeypatch):
    shown, count = window.tree, window.tree.root.count

    def wait_for_stop(command):
        stop = command[command.index("--stop") + 1]
        deadline = time.time() + 5
        while not os.path.exists(stop) and time.time() < deadline:
            time.sleep(0.02)
        return as_admin(locked)(command)

    monkeypatch.setattr(access, "run_as_admin", wait_for_stop)
    window.admin_scan_locked()
    QTest.mouseClick(window.progress.cancel, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert window.on_map and window.tree is shown and window.tree.root.count == count
    assert window.locked_button.isVisibleTo(window)


@pytest.mark.gui
def test_not_scanned_dialog_offers_the_locked_folders(qtbot):
    u = Unseen(
        volume=volumes.volume_for("/"),
        found=0,
        unseen=0,
        denied=[("/a", errno.EACCES), ("/b", errno.EACCES), ("/c", errno.EPERM)],
        snapshots=None,
        purgeable=None,
    )
    dialog = UnseenDialog(u, "Macintosh HD")
    qtbot.addWidget(dialog)
    assert dialog.locked_button.text() == "Scan 2 Locked Folders as Administrator…"
    assert dialog.locked_button.parent() is not None  # it's among the buttons
    with qtbot.waitSignal(dialog.lockedRequested):
        dialog.locked_button.click()
    blocked = UnseenDialog(dataclasses.replace(u, denied=[("/c", errno.EPERM)]), "Macintosh HD")
    qtbot.addWidget(blocked)
    assert blocked.locked_button.parent() is None
