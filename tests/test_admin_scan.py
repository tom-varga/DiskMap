from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from diskmap.gui.main_window import WAITING_FOR_PASSWORD, MainWindow
from diskmap.scan import access, store
from helpers import write


def as_user(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Stand-in for osascript: run the worker without the password prompt or root."""
    return subprocess.run(command, capture_output=True, text=True)


def test_admin_scan_reports_progress_and_cleans_up(sample: Path, monkeypatch):
    monkeypatch.setattr(access, "run_as_admin", as_user)
    scan = access.AdminScan(str(sample), "/Shown", 2)
    assert scan.progress() is None  # nothing until the worker starts
    tree = scan.run()
    assert tree.root.name == "/Shown" and tree.root.count == 7
    assert not os.path.exists(os.path.dirname(scan.out))  # temporary folder removed


def test_progress_file_is_read(sample: Path, tmp_path: Path):
    scan = access.AdminScan(str(sample), str(sample), 2)
    Path(scan.progress_path).write_text('{"files": 5, "dirs": 2, "bytes": 99, "current": "/x"}')
    p = scan.progress()
    assert (p.files, p.dirs, p.bytes, p.current) == (5, 2, 99, "/x")
    Path(scan.progress_path).write_text("{half writ")
    assert scan.progress() is None


def test_stop_request_cancels_the_worker(sample: Path, monkeypatch):
    monkeypatch.setattr(access, "run_as_admin", as_user)
    scan = access.AdminScan(str(sample), str(sample), 2)
    scan.cancel()
    assert scan.run().cancelled


def test_worker_writes_progress(sample: Path, tmp_path: Path):
    from click.testing import CliRunner

    from diskmap.cli import main

    out, progress = tmp_path / "out.dmscan", tmp_path / "progress.json"
    args = ["scan-worker", str(sample), "--display-root", str(sample), "--out", str(out)]
    result = CliRunner().invoke(main, [*args, "--progress", str(progress)])
    assert result.exit_code == 0, result.output
    assert '"files": 7' in progress.read_text()
    assert progress.stat().st_mode & 0o777 == 0o600


def test_worker_never_writes_through_a_link(sample: Path, tmp_path: Path):
    from click.testing import CliRunner

    from diskmap.cli import main

    victim = tmp_path / "victim"
    victim.write_text("precious")
    for name in ("out.dmscan", "progress.json"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / name).symlink_to(victim)
        args = ["scan-worker", str(sample), "--display-root", "/", "--out", str(folder / "out.dmscan")]  # fmt: skip
        result = CliRunner().invoke(main, [*args, "--progress", str(folder / "progress.json")])
        assert isinstance(result.exception, FileExistsError)
    assert victim.read_text() == "precious"


def test_root_creates_files_as_the_user(monkeypatch):
    calls = []
    monkeypatch.setattr(access, "is_root", lambda: True)
    monkeypatch.setattr(os, "getgroups", lambda: list(range(17)))  # more than setgroups accepts
    monkeypatch.setattr(os, "getegid", lambda: 0)
    for name in ("setegid", "seteuid"):
        monkeypatch.setattr(os, name, lambda v, name=name: calls.append((name, v)))

    def setgroups(groups: list[int]) -> None:
        if len(groups) > 16:
            raise ValueError("too many groups")
        calls.append(("setgroups", groups))

    monkeypatch.setattr(os, "setgroups", setgroups)
    with access.acting_as((501, 20)):
        assert calls == [("setgroups", [20]), ("setegid", 20), ("seteuid", 501)]
        calls.clear()
    assert calls == [("seteuid", 0), ("setegid", 0)]


def test_worker_as_root_needs_an_owner(sample: Path, tmp_path: Path, monkeypatch):
    from click.testing import CliRunner

    from diskmap.cli import main

    monkeypatch.setattr(access, "is_root", lambda: True)
    out = tmp_path / "out.dmscan"
    args = ["scan-worker", str(sample), "--display-root", "/", "--out", str(out)]
    assert CliRunner().invoke(main, args).exit_code == 2 and not out.exists()


@pytest.fixture
def window(qtbot, sample: Path) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1500, 700)  # wide enough for the bar's full labels
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    return w


@pytest.mark.gui
def test_rescan_buttons_above_the_map(qtbot, window: MainWindow, sample: Path):
    assert window.rescan_button.defaultAction() is window.act_rescan
    assert window.admin_button.text() == "Rescan as Administrator"  # Qt drops the "…" on buttons
    assert window.rescan_button.isVisibleTo(window) and window.admin_button.isEnabled()
    write(sample / "new.bin", 100_000)
    QTest.mouseClick(window.rescan_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert window.tree.root.count == 8
    window.go_home()
    assert not window.act_admin.isEnabled()  # only for the map on show


@pytest.mark.gui
def test_admin_rescan_shows_progress(qtbot, window: MainWindow, sample: Path, monkeypatch):
    seen = []

    def slow_admin(command):
        seen.append(window.progress.note.text())
        time.sleep(0.3)  # the password prompt
        return as_user(command)

    monkeypatch.setattr(access, "run_as_admin", slow_admin)
    write(sample / "new.bin", 100_000)
    QTest.mouseClick(window.admin_button, Qt.MouseButton.LeftButton)
    assert window.pages.currentWidget() is window.progress
    assert window.progress.cancel.isVisible()
    qtbot.waitUntil(lambda: bool(seen), timeout=5000)
    assert seen == [WAITING_FOR_PASSWORD]
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert window.on_map and window.tree.root.count == 8
    assert store.load(store.path_for(str(sample))).root.count == 8


@pytest.mark.gui
def test_stopping_an_admin_rescan(qtbot, window: MainWindow, sample: Path, monkeypatch):
    shown = window.tree

    def wait_for_stop(command):
        stop = command[command.index("--stop") + 1]
        deadline = time.time() + 5
        while not os.path.exists(stop) and time.time() < deadline:
            time.sleep(0.02)
        return as_user(command)

    monkeypatch.setattr(access, "run_as_admin", wait_for_stop)
    window.admin_scan()
    QTest.mouseClick(window.progress.cancel, Qt.MouseButton.LeftButton)
    assert window.progress.note.text() == "Stopping…"
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert window.on_map and window.tree is shown
