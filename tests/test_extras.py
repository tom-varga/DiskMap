from __future__ import annotations

import dataclasses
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
from diskmap.scan import access, container, unseen, volumes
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
    others = (
        container.OtherVolume("Macintosh HD", "System", 100_000),
        container.OtherVolume("VM", "VM", 60_000),
        container.OtherVolume("Preboot", "Preboot", 40_000),
    )
    monkeypatch.setattr(
        unseen, "space", lambda tree: unseen.Space(free=400_000, unseen=300_000, others=others)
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
    assert kinds[tm.SWAP].name == "Swap" and kinds[tm.SWAP].size == 60_000
    assert kinds[tm.VOLUME].name == "Preboot"
    assert root.size == w.tree.root.size + 900_000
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
    monkeypatch.setattr(unseen, "explain", lambda tree, denied=None: report)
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
    monkeypatch.setattr(container, "_diskutil", lambda: {"Containers": []})
    sp = unseen.space(tree)
    assert sp is not None and sp.unseen == 9 * tree.root.size and sp.others == ()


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


def test_not_scanned_card_explains_why(qtbot, whole_volume, sample: Path, monkeypatch):
    report = unseen.Unseen(
        volume=fake_volume(1_000_000),
        found=700_000,
        unseen=300_000,
        denied=[("/private/var/db", errno.EPERM), ("/Library/Bluetooth", errno.EPERM)],
        snapshots=23,
        purgeable=50_000,
    )
    calls = []
    monkeypatch.setattr(unseen, "explain", lambda tree, denied=None: calls.append(denied) or report)
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    box = next(b for b in w.map.ensure_layout().children if b.kind == tm.UNSEEN)
    card = w.map.describe(items.item_for(box, w.tree))
    rows = dict(card.rows)
    assert rows["Volume"] == "sample uses 1.0 MB; the scan found 700.0 KB"  # the name shown
    assert rows["Unreadable"] == "2 folders, all blocked by macOS privacy protection"
    assert rows["Snapshots"] == "23 local Time Machine snapshots"
    assert rows["Purgeable"] == "about 50.0 KB"
    assert "changed and deleted files" in card.note and "Double-click" in card.note
    assert "Administrator" not in card.note  # nothing an administrator could open
    w.map.describe(items.item_for(box, w.tree))
    assert len(calls) == 1 and calls[0] is w._denied  # reused, without walking the tree again
    folder = next(b for b in w.map.ensure_layout().walk() if b.name == "docs")
    assert "Full Path" in dict(w.map.describe(items.item_for(folder, w.tree)).rows)


def test_not_scanned_card_wording():
    item = items.Item(tm.UNSEEN, None, -1, "Not Scanned", 300, "", "", 0)  # type: ignore[arg-type]
    locked = [("/a", errno.EACCES), ("/b", errno.EACCES)]
    u = unseen.Unseen(fake_volume(1000), 700, 300, locked, None, None)
    card = items.describe_unseen(item, u, "Fake HD")
    assert dict(card.rows)["Unreadable"] == "2 folders, all readable only by an administrator"
    assert "Scan Locked Folders as Administrator" in card.note
    assert "Snapshots" not in dict(card.rows) and "Purgeable" not in dict(card.rows)
    mixed = unseen.Unseen(fake_volume(1000), 700, 300, [*locked, ("/c", errno.EPERM)], 0, 0)
    assert dict(items.describe_unseen(item, mixed, "Fake HD").rows)["Unreadable"] == (
        "3 folders, 1 blocked by macOS privacy protection; 2 readable only by an administrator"
    )
    clear = unseen.Unseen(fake_volume(1000), 700, 300, [], None, None)
    card = items.describe_unseen(item, clear, "Fake HD")
    assert "Unreadable" not in dict(card.rows) and card.note.endswith("Double-click for more.")


# Freeing snapshot space


class FakeMac:
    """Stands in for tmutil, osascript and the volume's free space."""

    def __init__(self, monkeypatch, snapshots: int, user_allowed: bool = True) -> None:
        self.snapshots = snapshots
        self.user_allowed = user_allowed
        self.free = 1_000
        self.commands: list[list[str]] = []
        self.prompts: list[str] = []
        monkeypatch.setattr(unseen, "SETTLE_STEP", 0.01)
        monkeypatch.setattr(unseen.subprocess, "run", self.run)
        monkeypatch.setattr(unseen, "volume_for", self.volume)

    def volume(self, path: str) -> volumes.Volume:
        return volumes.Volume(path, "Fake HD", "apfs", "/dev/x", 9_000, self.free, 5_000, 0)

    def run(self, command, *args, **kwargs):
        self.commands.append(command)
        if command[1] == "listlocalsnapshots":
            lines = [f"com.apple.TimeMachine.{i}.local" for i in range(self.snapshots)]
            return subprocess.CompletedProcess(command, 0, "Snapshots:\n" + "\n".join(lines), "")
        if not self.user_allowed:
            return subprocess.CompletedProcess(command, 1, "", "requires root")
        self.thin()
        return subprocess.CompletedProcess(command, 0, "", "")

    def thin(self) -> None:
        self.snapshots, self.free = 0, self.free + 4_000

    def admin(self, command, prompt):
        self.prompts.append(prompt)
        self.commands.append(command)
        self.thin()
        return subprocess.CompletedProcess(command, 0, "", "")


def test_thinning_snapshots(monkeypatch):
    mac = FakeMac(monkeypatch, snapshots=23)
    done = unseen.thin_snapshots("/System/Volumes/Data")
    assert done == unseen.Thinned(before=23, after=0, freed=4_000)
    thin = mac.commands[1]
    assert thin == ["tmutil", "thinlocalsnapshots", "/System/Volumes/Data", "9000", "4"]


def test_thinning_asks_for_a_password_if_needed(monkeypatch):
    mac = FakeMac(monkeypatch, snapshots=3, user_allowed=False)
    done = unseen.thin_snapshots("/", as_admin=mac.admin)
    assert done.after == 0 and done.freed == 4_000
    assert mac.prompts == [unseen.THIN_PROMPT]


def test_thinning_failures(monkeypatch):
    FakeMac(monkeypatch, snapshots=3, user_allowed=False)

    def cancelled(command, prompt):
        return subprocess.CompletedProcess(command, 1, "", "User canceled. (-128)")

    with pytest.raises(access.AdminScanCancelled):
        unseen.thin_snapshots("/", as_admin=cancelled)

    def refused(command, prompt):
        return subprocess.CompletedProcess(command, 1, "", "Failed to thin snapshots")

    with pytest.raises(OSError, match="Failed to thin"):
        unseen.thin_snapshots("/", as_admin=refused)


def test_tests_cant_remove_real_snapshots():
    with pytest.raises(AssertionError, match="remove snapshots"):
        subprocess.run(["tmutil", "thinlocalsnapshots", "/", "1", "4"])


def test_free_snapshot_space_button(qtbot, whole_volume, sample: Path, monkeypatch):
    report = unseen.Unseen(fake_volume(1_000_000), 700_000, 300_000, [], 23, 50_000)
    dialog = UnseenDialog(report, "Fake HD")
    qtbot.addWidget(dialog)
    assert dialog.thin_button.parent() is not None and dialog.storage_button.parent() is not None
    assert not dialog.thin_button.autoDefault() and not dialog.thin_button.isDefault()
    with qtbot.waitSignal(dialog.thinRequested):
        dialog.thin_button.click()
    none = UnseenDialog(dataclasses.replace(report, snapshots=0), "Fake HD")
    qtbot.addWidget(none)
    assert none.thin_button.parent() is None  # nothing to free
    assert none.storage_button.parent() is not None


@pytest.mark.parametrize("answer", ["Yes", "Cancel"])
def test_freeing_snapshot_space_from_the_window(
    qtbot, whole_volume, sample: Path, monkeypatch, answer
):
    from PySide6.QtWidgets import QMessageBox

    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    monkeypatch.setattr(volumes, "scanned_volume", lambda real: fake_volume(1_000_000))
    asked, thinned = [], []
    button = getattr(QMessageBox.StandardButton, answer)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or button)

    def fake_thin(mount_point):
        thinned.append(mount_point)
        return unseen.Thinned(before=23, after=0, freed=5_000_000_000)

    monkeypatch.setattr(unseen, "thin_snapshots", fake_thin)
    monkeypatch.setattr(unseen, "space", lambda tree: unseen.Space(free=900_000, unseen=1_000))
    w.thin_snapshots()
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    assert "Remove the local Time Machine snapshots on sample?" in asked[0]
    if answer == "Cancel":
        assert thinned == []
        return
    assert thinned == ["/"]
    assert w.info.text() == "Removed 23 snapshots of 23. 5.0 GB more is free now."
    free = next(b for b in w.map.ensure_layout().children if b.kind == tm.FREE)
    assert free.size == 900_000  # the blocks beside the scan are worked out again
