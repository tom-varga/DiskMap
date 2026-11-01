"""Replacing duplicate copies with APFS clones (only ever on the tests' own temporary files)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from diskmap import clonify
from diskmap.gui.main_window import MainWindow
from diskmap.scan import walker

MB = 1_000_000


def put(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def blob(seed: int, size: int = 3 * MB) -> bytes:
    return bytes((seed + i) % 251 for i in range(256)) * (size // 256)


@pytest.fixture(autouse=True)
def _apfs(tmp_path: Path) -> None:
    probe = put(tmp_path / "probe", b"x")
    if subprocess.run(["/bin/cp", "-c", str(probe), str(tmp_path / "probe2")]).returncode:
        pytest.skip("the test folder's volume can't make APFS clones")


def test_a_copy_becomes_a_clone_with_its_details(tmp_path: Path):
    keep = put(tmp_path / "a" / "keep.mov", blob(1))
    copy = put(tmp_path / "b" / "copy.mov", blob(1))
    copy.chmod(0o640)
    os.utime(copy, (1_600_000_000, 1_600_000_000))
    subprocess.run(["xattr", "-w", "com.example.tag", "red", str(copy)], check=True)
    born = os.stat(copy).st_birthtime
    [outcome] = clonify.replace_copies(str(keep), [str(copy)])
    assert outcome.replaced and outcome.freed >= len(blob(1))
    st = os.stat(copy)
    assert copy.read_bytes() == keep.read_bytes()
    assert oct(st.st_mode & 0o777) == "0o640" and st.st_mtime == 1_600_000_000
    assert abs(st.st_birthtime - born) < 1
    tags = subprocess.run(
        ["xattr", "-p", "com.example.tag", str(copy)], capture_output=True, text=True
    )
    assert tags.stdout.strip() == "red"
    assert sorted(p.name for p in copy.parent.iterdir()) == ["copy.mov"]  # no temporary left
    # A scan now sees one clone group, counted once.
    work = walker.Scanner(str(tmp_path)).run()
    copies, shared = work.clones.counted_once()
    copies -= 1  # the fixture's probe is a clone pair too
    assert copies == 1 and shared >= len(blob(1))


def test_copies_that_cant_be_replaced_are_left(tmp_path: Path):
    keep = put(tmp_path / "keep.bin", blob(1))
    changed = bytearray(blob(1))
    changed[MB] ^= 1
    differs = put(tmp_path / "differs.bin", bytes(changed))
    linked = put(tmp_path / "linked.bin", blob(1))
    os.link(linked, tmp_path / "linked again.bin")
    smaller = put(tmp_path / "smaller.bin", blob(1, 2 * MB))
    synced = put(tmp_path / "Library" / "Mobile Documents" / "x.bin", blob(1))
    outcomes = {
        Path(o.path).name: o
        for o in clonify.replace_copies(
            str(keep), [str(p) for p in (differs, linked, smaller, synced, keep)]
        )
    }
    assert not any(o.replaced for o in outcomes.values())
    assert "changed" in outcomes["differs.bin"].reason
    assert "hard links" in outcomes["linked.bin"].reason
    assert "changed since" in outcomes["smaller.bin"].reason
    assert "synced" in outcomes["x.bin"].reason
    assert "being kept" in outcomes["keep.bin"].reason
    assert differs.read_bytes() == bytes(changed)  # untouched


def test_a_failed_swap_leaves_the_copy_as_it_was(tmp_path: Path, monkeypatch):
    keep = put(tmp_path / "keep.bin", blob(1))
    copy = put(tmp_path / "copy.bin", blob(1))
    inode = os.stat(copy).st_ino
    monkeypatch.setattr(clonify, "_renamex_np", lambda *a: -1)
    [outcome] = clonify.replace_copies(str(keep), [str(copy)])
    assert not outcome.replaced
    assert os.stat(copy).st_ino == inode and copy.read_bytes() == blob(1)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["copy.bin", "keep.bin", "probe", "probe2"]


@pytest.fixture
def window(qtbot, sample: Path) -> MainWindow:
    put(sample / "a" / "song.mp3", blob(1))
    put(sample / "b" / "song copy.mp3", blob(1))
    put(sample / "Player.app" / "Contents" / "Resources" / "song.mp3", blob(1))
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1500, 800)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    w.find_duplicates()
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    return w


@pytest.mark.gui
def test_replacing_copies_in_the_window(qtbot, window: MainWindow, sample: Path, monkeypatch):
    asked = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes,
    )
    [copies] = [window.panel.duplicates.copies_of(window.panel.duplicates.groups.topLevelItem(0))]
    assert len(copies) == 3
    used = window.tree.root.size
    window.replace_with_clones(copies, None)  # as from the group's right-click menu
    # The copy inside the app can't be replaced, so it's the one kept.
    assert "clones of the one in" in asked[0] and "Player.app" in asked[0]
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert window.info.text().startswith("Replaced 2 copies with clones, freeing")
    assert window.tree.root.size < used - len(blob(1))  # the map counts the clones once
    assert window.panel.duplicates.groups.topLevelItemCount() == 0  # nothing left to gain
    for p in ("a/song.mp3", "b/song copy.mp3"):
        assert (sample / p).read_bytes() == blob(1)


@pytest.mark.gui
def test_cancelling_changes_nothing(qtbot, window: MainWindow, sample: Path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    copies = window.panel.duplicates.copies_of(window.panel.duplicates.groups.topLevelItem(0))
    inode = os.stat(sample / "a" / "song.mp3").st_ino
    window.replace_with_clones(copies, copies[0])
    assert not window.runner.is_running()
    assert os.stat(sample / "a" / "song.mp3").st_ino == inode
    assert window.panel.duplicates.groups.topLevelItemCount() == 1
