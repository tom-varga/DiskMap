"""What Changed on the home page: which scan to compare with, where it grew, and showing it."""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

import pytest
from click.testing import CliRunner

from diskmap import growth
from diskmap.cli import main
from diskmap.gui.home import growth_text
from diskmap.gui.main_window import MainWindow
from diskmap.layout.changes import Comparison
from diskmap.scan import access, store
from diskmap.scan.tree import Tree
from diskmap.scan.walker import Scanner
from helpers import write

MB = 1_000_000
DAY = 86_400


def scan(root: Path, at: float = 0) -> Tree:
    tree = Scanner(str(root)).run()
    if at:
        tree.scanned_at = at
    return tree


def grown(sample: Path) -> tuple[Tree, Tree]:
    """Two scans, a day apart: Movies/Trips grew 5 MB, and other folders a little."""
    write(sample / "Movies" / "Trips" / "a.mov", 1 * MB)
    write(sample / "Movies" / "b.mov", 1 * MB)
    then = scan(sample, time.time() - DAY)
    write(sample / "Movies" / "Trips" / "c.mov", 5 * MB)
    write(sample / "docs" / "d.bin", 1 * MB)
    return then, scan(sample)


def test_where_it_grew_and_shrank(sample: Path):
    then, now = grown(sample)
    change, where = growth.compare(now, then)
    assert change == now.root.size - then.root.size > 5 * MB
    assert where.path() == f"{sample}/Movies/Trips"
    change, where = growth.compare(then, now)
    assert change < -5 * MB and where.path() == f"{sample}/Movies/Trips"
    assert growth.compare(now, now) == (0, None)


def test_new_folders_and_libraries_count_whole(sample: Path):
    then = scan(sample)
    write(sample / "New" / "deep" / "x", 5 * MB)
    assert growth.compare(scan(sample), then)[1].path() == f"{sample}/New"
    shutil.rmtree(sample / "New")
    write(sample / "P.photoslibrary" / "originals" / "a", 100)
    then = scan(sample)
    write(sample / "P.photoslibrary" / "originals" / "b", 5 * MB)
    assert growth.compare(scan(sample), then)[1].name == "P.photoslibrary"


def test_spread_out_growth_names_no_folder(sample: Path):
    then = scan(sample)
    for name in ("one", "two", "three"):
        write(sample / name / "x", 2 * MB)
    change, where = growth.compare(scan(sample), then)
    assert change >= 6 * MB and where is None


def test_a_folder_read_for_the_first_time_didnt_grow(sample: Path):
    write(sample / "docs" / "locked" / "x", 5 * MB)
    now, then = scan(sample), scan(sample)
    locked = then.find(f"{sample}/docs/locked")
    fresh = type(locked)(locked.name, locked.parent)
    fresh.error = 13
    then.replace(locked, fresh)
    assert then.root.size < now.root.size - 4 * MB
    assert growth.compare(now, then) == (0, None)
    assert growth.compare(then, now) == (0, None)
    # The map says the same as the home page.
    for a, b in ((now, then), (then, now)):
        c = Comparison(a, b).run()
        assert c.change_in(a.root) == 0 and c.change_in(a.find(f"{sample}/docs")) == 0
        assert c.change_in(a.find(f"{sample}/docs/locked")) is None


def test_which_scan_to_compare_with(sample: Path):
    now = time.time()
    for ago in (9 * DAY, 2 * DAY, 3600, 60):
        store.save(scan(sample, now - ago))
    saved = store.read_header(store.path_for(str(sample)))
    assert growth.earlier_scan(saved).scanned_at == pytest.approx(now - 2 * DAY)
    for s in store.list_history(str(sample)):
        if saved.scanned_at - s.scanned_at > DAY:
            s.path.unlink()
    assert growth.earlier_scan(saved).scanned_at == pytest.approx(now - 3600)
    store.remove_history()
    assert growth.earlier_scan(saved) is None and growth.work_out(str(sample)) is None


def test_the_worker_and_when_its_answer_is_used(sample: Path):
    then, now = grown(sample)
    store.save(then)
    store.save(now)
    path = store.path_for(str(sample))
    assert growth.load(store.read_header(path)) is None
    subprocess.run(access.growth_command(str(sample)), check=True)
    g = growth.load(store.read_header(path))
    assert g.where_name == "Trips" and g.change > 5 * MB and g.is_noticeable
    # Out of date once the scan changes, or when the earlier scan is gone.
    docs = now.find(f"{sample}/docs")
    now.remove_file(docs, docs.file_names().index("d.bin"))
    store.save(now)
    assert growth.load(store.read_header(path)) is None
    growth.work_out(str(sample))
    assert growth.load(store.read_header(path)) is not None
    store.remove_history(str(sample))
    assert growth.load(store.read_header(path)) is None


def test_the_worker_without_a_scan(sample: Path):
    result = CliRunner().invoke(main, ["growth-worker", str(sample)])
    assert result.exit_code == 1 and "Error" in result.output


def test_in_words():
    def text(change: int, where: str = "", size: int = 10**12) -> str:
        now = time.time()
        return growth_text(
            growth.Growth("/r", "/", now, size, "/then", now - 60 * DAY, change, where, where),
            "A & B",
        )

    assert "<b>12.0 GB more</b> than" in text(12 * 10**9, "Movies")
    assert "mostly in “Movies”" in text(12 * 10**9, "Movies") and "A &amp; B" in text(1)
    assert "<b>2.0 GB less</b>" in text(-2 * 10**9) and "mostly" not in text(-2 * 10**9)
    assert "about the same" in text(5 * MB) and "about the same" in text(0, size=0)
    assert "more" in text(5 * MB, size=100 * MB)


@pytest.mark.gui
def test_on_the_home_page(qtbot, sample: Path):
    then, now = grown(sample)
    store.save(then)
    store.save(now)
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1500, 800)
    w.show()
    w.go_home()
    qtbot.waitUntil(lambda: bool(w.home.growth_lines), timeout=20_000)
    [line] = w.home.growth_lines
    assert "more" in line.text.text() and "Trips" in line.text.text()
    assert w.home.growth_box.isVisible()
    line.show_button.click()
    qtbot.waitUntil(lambda: w.comparison is not None, timeout=10_000)
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    assert w.map.top.path() == f"{sample}/Movies/Trips"
    assert w.panel.tabs.currentWidget() is w.panel.changes and w.panel.isVisible()
    assert w.info.text().startswith("Since ")
    assert w._growth_wanted is None

    store.remove_history()
    w.go_home()
    assert not w.home.growth_lines and not w.home.growth_box.isVisible()


@pytest.mark.gui
def test_worked_out_after_a_scan(qtbot, sample: Path):
    then, _ = grown(sample)
    store.save(then)
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    w.open_path(str(sample), rescan=True)
    qtbot.waitUntil(lambda: bool(w.home.growth_lines), timeout=20_000)
    assert w.tree is not None
    w.stop_work()


@pytest.mark.gui
def test_a_worker_that_fails_isnt_tried_again(qtbot, sample: Path, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        access, "growth_command", lambda root: calls.append(root) or ["/usr/bin/false"]
    )
    then, now = grown(sample)
    store.save(then)
    store.save(now)
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    w.go_home()
    qtbot.wait(300)
    w.go_home()
    qtbot.wait(300)
    assert calls == [str(sample)] and not w.home.growth_lines
