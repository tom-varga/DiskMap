"""Keeping earlier scans of each root, for comparing later (milestone 9)."""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path

from click.testing import CliRunner

from diskmap.cli import main
from diskmap.scan import store, walker
from diskmap.settings import Settings
from helpers import write

DAY = 24 * 3600


def scan_at(sample: Path, when: float):
    tree = walker.Scanner(str(sample)).run()
    tree.scanned_at = when
    return tree


def test_a_new_scan_keeps_the_one_it_replaces(sample: Path):
    now = time.time()
    store.save(scan_at(sample, now - 3600))
    write(sample / "new.bin", 5_000)
    store.save(scan_at(sample, now))
    assert store.load(store.path_for(str(sample))).root.count == 8
    [earlier] = store.list_history(str(sample))
    assert earlier.count == 7 and earlier.scanned_at == now - 3600
    assert earlier.path.name == time.strftime("%Y%m%d-%H%M%S.dmscan", time.localtime(now - 3600))


def test_changes_to_the_same_scan_just_overwrite_it(sample: Path):
    tree = scan_at(sample, time.time())
    store.save(tree)
    tree.remove_file(tree.root, 0)  # as after Move to Trash
    store.save(tree)
    assert store.list_history(str(sample)) == []
    assert store.load(store.path_for(str(sample))).root.count == 6


def test_nothing_is_kept_when_turned_off_or_saved_elsewhere(sample: Path, tmp_path: Path):
    store.save(scan_at(sample, 1_000))
    store.save(scan_at(sample, 2_000), keep_earlier=False)
    store.save(scan_at(sample, 3_000), tmp_path / "elsewhere.dmscan")  # as the admin worker does
    assert store.list_history(str(sample)) == []


def test_history_keeps_recent_scans_and_one_a_month(sample: Path, monkeypatch):
    real = str(sample)
    folder = store.history_dir(real)
    folder.mkdir(parents=True)
    now = time.mktime((2026, 10, 31, 12, 0, 0, 0, 0, -1))
    template = scan_at(sample, 0)
    month_starts = {}
    # Two scans a week for 9 months: far more than are kept.
    for i in range(80):
        when = now - i * 3.5 * DAY
        store.save(dataclasses.replace(template, scanned_at=when), folder / f"{i}.dmscan")
        month = time.localtime(when)[:2]
        month_starts[month] = when  # ends up with each month's earliest
    (folder / "junk.dmscan").write_bytes(b"not a scan")
    gone = store.thin_history(real, now=now)
    kept = {s.scanned_at for s in store.list_history(real)}
    recent = {now - i * 3.5 * DAY for i in range(store.KEEP_RECENT)}
    monthly = {when for (y, m), when in month_starts.items() if (2026 * 12 + 10) - (y * 12 + m) < 6}
    assert kept == recent | monthly
    assert len(monthly) == store.KEEP_MONTHS
    assert folder / "junk.dmscan" in gone
    assert len(kept) + len(gone) == 81


def test_removing_history_and_its_size(sample: Path):
    store.save(scan_at(sample, 1_000))
    store.save(scan_at(sample, time.time()))
    size = store.history_size()
    assert size > 0
    assert store.remove_history(str(sample)) == size
    assert store.history_size() == 0 and store.path_for(str(sample)).exists()


def test_setting_round_trip(support_dir: Path):
    assert Settings.load().keep_earlier_scans
    Settings(keep_earlier_scans=False).save()
    assert not Settings.load().keep_earlier_scans


def test_history_command(sample: Path):
    runner = CliRunner()
    assert "No saved scans" in runner.invoke(main, ["history", str(sample)]).output
    store.save(scan_at(sample, time.time() - DAY))
    write(sample / "new.bin", 50_000)
    store.save(scan_at(sample, time.time()))
    lines = runner.invoke(main, ["history", str(sample)]).output.splitlines()
    assert len(lines) == 2
    assert (
        "8 files" in lines[0]
        and "7 files" in lines[1]
        and "(now " in lines[1]
        and "more)" in lines[1]
    )


def test_turning_it_off_deletes_the_earlier_scans(qtbot, sample: Path):
    from diskmap.gui.main_window import MainWindow
    from diskmap.gui.preferences import PreferencesDialog

    store.save(scan_at(sample, 1_000))
    store.save(scan_at(sample, time.time()))
    w = MainWindow()
    qtbot.addWidget(w)
    dialog = PreferencesDialog(w.settings, w)
    qtbot.addWidget(dialog)
    assert dialog.keep_earlier.isChecked() and "they use" in dialog.keep_earlier.text()
    dialog.keep_earlier.setChecked(False)
    w._change_settings(dialog.result_settings())
    assert store.list_history(str(sample)) == []
    assert w.info.text().startswith("Deleted the earlier scans kept")
    assert not Settings.load().keep_earlier_scans
