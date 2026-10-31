from __future__ import annotations

import errno
import subprocess
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from diskmap.gui import items
from diskmap.gui.main_window import MainWindow
from diskmap.gui.preferences import PreferencesDialog
from diskmap.gui.unseen_dialog import UnseenDialog, summary_html
from diskmap.layout import treemap as tm
from diskmap.scan import access, unseen, volumes
from diskmap.settings import Settings

pytestmark = pytest.mark.gui


@pytest.fixture
def window(qtbot, sample: Path) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    return w


def names_on_map(w: MainWindow) -> set[str]:
    return {b.name for b in w.map.ensure_layout().walk()}


def select(w: MainWindow, name: str) -> None:
    w.map.select(next(b for b in w.map.ensure_layout().walk() if b.name == name))


def fake_volume(used: int) -> volumes.Volume:
    return volumes.Volume("/", "Fake HD", "apfs", "/dev/x", 10 * used, used, used, 0)


# The ignore list


def test_ignore_this_folder(window: MainWindow, sample: Path):
    select(window, "docs")
    assert window.act_ignore_folder.isEnabled()
    window.act_ignore_folder.trigger()
    assert Settings.load().ignore == [str(sample / "docs")]
    assert "docs" not in names_on_map(window)
    ignored = [b for b in window.map.ensure_layout().walk() if b.kind == tm.IGNORED]
    assert len(ignored) == 1 and ignored[0].index == 1
    assert window.map.ensure_layout().size == window.tree.root.size

    window.act_hide_ignored.trigger()  # show them again, keeping the list
    assert "docs" in names_on_map(window)
    assert Settings.load().ignore == [str(sample / "docs")]
    assert not Settings.load().hide_ignored


def test_ignore_everything_named(window: MainWindow):
    select(window, "big.bin")
    assert window.act_ignore_name.text() == "Ignore Everything Named “big.bin”"
    window.act_ignore_name.trigger()
    assert Settings.load().ignore == ["big.bin"]
    assert "big.bin" not in names_on_map(window)
    tip = items.describe(
        items.item_for(
            next(b for b in window.map.ensure_layout().walk() if b.kind == tm.IGNORED), window.tree
        )
    )
    assert tip.title == "1 ignored item"


def test_the_scan_root_cant_be_ignored(window: MainWindow):
    window.map.select(window.map.ensure_layout())
    assert not window.act_ignore_folder.isEnabled()


def test_preferences_dialog(qtbot, window: MainWindow):
    window.show_settings()
    dialog = window._dialog
    assert isinstance(dialog, PreferencesDialog)
    dialog.field.setText("*.mov")
    QTest.keyClick(dialog.field, Qt.Key.Key_Return)
    dialog.field.setText("docs")
    dialog.add_button.click()
    dialog.field.setText("docs")
    dialog.add()  # no duplicates
    assert dialog.ignore_list() == ["*.mov", "docs"]
    dialog.entries.setCurrentRow(0)
    dialog.remove_button.click()
    assert dialog.ignore_list() == ["docs"]
    dialog.accept()
    assert Settings.load().ignore == ["docs"]
    assert "docs" not in names_on_map(window)


def test_cancelled_preferences_change_nothing(window: MainWindow):
    window.show_settings()
    dialog = window._dialog
    dialog.field.setText("docs")
    dialog.add()
    dialog.reject()
    assert Settings.load().ignore == []
    assert "docs" in names_on_map(window)


# Free space, not scanned, and the system volume


@pytest.fixture
def whole_volume(monkeypatch):
    monkeypatch.setattr(
        unseen, "space", lambda tree: unseen.Space(free=400_000, unseen=300_000, system=100_000)
    )


def test_extra_blocks_beside_a_whole_volume(qtbot, whole_volume, sample: Path):
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    root = w.map.ensure_layout()
    kinds = {b.kind: b for b in root.children}
    assert kinds[tm.FREE].name == "Free Space" and kinds[tm.FREE].size == 400_000
    assert kinds[tm.UNSEEN].name == "Not Scanned"
    assert kinds[tm.SYSTEM].name == "macOS System"
    assert root.size == w.tree.root.size + 800_000
    assert w.act_unseen.isEnabled()

    unseen_item = items.item_for(kinds[tm.UNSEEN], w.tree)
    assert unseen_item.is_extra and not unseen_item.is_single
    assert "couldn't see" in items.describe(unseen_item).note
    w.map.select(kinds[tm.UNSEEN])
    assert not w.act_reveal.isEnabled() and not w.act_trash.isEnabled()

    # Only beside the whole scan, not inside a folder.
    w.zoom_to(w.tree.find(str(sample / "docs")))
    assert not any(b.kind in tm.EXTRAS for b in w.map.ensure_layout().walk())


def test_double_click_not_scanned_explains(qtbot, whole_volume, sample: Path, monkeypatch):
    report = unseen.Unseen(
        volume=fake_volume(1_000_000),
        found=700_000,
        unseen=300_000,
        denied=[("/private/var/db", errno.EACCES), ("/Users/me/Library/Mail", errno.EPERM)],
        snapshots=3,
        purgeable=50_000,
    )
    monkeypatch.setattr(unseen, "explain", lambda tree: report)
    monkeypatch.setattr(access, "full_disk_access", lambda: False)
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    box = next(b for b in w.map.ensure_layout().children if b.kind == tm.UNSEEN)
    QTest.mouseDClick(
        w.map,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QPoint(int(box.x + box.w / 2), int(box.y + box.h / 2)),
    )
    dialog = w._dialog
    assert isinstance(dialog, UnseenDialog)
    assert dialog.folders.topLevelItemCount() == 2
    assert dialog.fda_button.parent() is not None  # offered, since access is off
    started = []
    monkeypatch.setattr(w, "admin_scan", lambda: started.append(True))
    dialog.adminRequested.disconnect()
    dialog.adminRequested.connect(w.admin_scan)
    dialog.admin_button.click()
    assert started == [True]


def test_summary_names_the_causes():
    report = unseen.Unseen(
        volume=fake_volume(1_000_000_000),
        found=700_000_000,
        unseen=300_000_000,
        denied=[("/a", errno.EPERM), ("/b", errno.EPERM), ("/c", errno.EACCES)],
        snapshots=24,
        purgeable=118_000_000,
    )
    text = summary_html(report, "Fake HD")
    assert "uses <b>1.0 GB</b>" in text and "<b>300.0 MB</b> wasn't seen" in text
    assert "3 folders DiskMap couldn't read" in text
    assert "2 blocked by macOS privacy protection; 1 readable only by" in text
    assert "24 local Time Machine snapshots" in text
    assert "About 118.0 MB of purgeable space" in text
    quiet = summary_html(unseen.Unseen(fake_volume(10), 10, 0, [], None, None), "Fake HD")
    assert "couldn't read" not in quiet and "snapshot" not in quiet and "purgeable" not in quiet


def test_space_for_folders_and_volumes(sample: Path, monkeypatch):
    from diskmap.scan import walker

    tree = walker.scan(str(sample))
    assert unseen.space(tree) is None  # a folder, not a whole volume
    assert unseen.explain(tree) is None
    monkeypatch.setattr(unseen, "scanned_volume", lambda real: fake_volume(10 * tree.root.size))
    sp = unseen.space(tree)
    assert sp is not None and sp.unseen == 9 * tree.root.size and sp.system == 0


def test_local_snapshot_count(monkeypatch):
    out = "Snapshots for disk /:\ncom.apple.TimeMachine.2026-10-30-095942.local\ncom.apple.TimeMachine.x.local\n"
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, out, "")
    )
    assert unseen.local_snapshots("/") == 2
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "no")
    )
    assert unseen.local_snapshots("/") is None


def test_purgeable_is_measured():
    vol = volumes.volume_for("/")
    value = unseen.purgeable(vol.mount_point, vol.available)
    assert value is None or value >= 0
