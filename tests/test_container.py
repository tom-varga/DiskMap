"""The disk's other volumes on the map, and what makes up the Not Scanned block."""

from __future__ import annotations

import errno
import os
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint

from diskmap.gui import items
from diskmap.gui.main_window import MainWindow
from diskmap.gui.unseen_dialog import UnseenDialog, summary_html
from diskmap.layout import treemap as tm
from diskmap.scan import container, unseen, volumes

LISTING = {
    "Containers": [
        {"Volumes": [{"DeviceIdentifier": "disk1s1", "Roles": ["xART"], "CapacityInUse": 6}]},
        {
            "Volumes": [
                {"DeviceIdentifier": "disk3s1", "Name": "Macintosh HD", "Roles": ["System"],
                 "CapacityInUse": 13_800},
                {"DeviceIdentifier": "disk3s2", "Name": "Preboot", "Roles": ["Preboot"],
                 "CapacityInUse": 9_600},
                {"DeviceIdentifier": "disk3s5", "Name": "Data", "Roles": ["Data"],
                 "CapacityInUse": 860_000},
                {"DeviceIdentifier": "disk3s6", "Name": "VM", "Roles": ["VM"],
                 "CapacityInUse": 11_800},
                {"DeviceIdentifier": "disk3s7", "Name": "Projects", "Roles": [],
                 "CapacityInUse": 500},
            ]
        },
    ]
}  # fmt: skip


def test_other_volumes_in_the_same_container():
    others = container.other_volumes("/dev/disk3s5", LISTING)
    assert others is not None
    assert [(o.name, o.role, o.size) for o in others] == [
        ("macOS System", "System", 13_800),
        ("Swap", "VM", 11_800),
        ("Preboot", "Preboot", 9_600),
        ("Projects", "", 500),  # a volume without a role keeps its own name
    ]
    assert container.other_volumes("/dev/disk9s1", LISTING) == []  # not APFS, or not listed


def test_other_volumes_on_this_mac():
    # The startup disk's Data volume always shares its container with the macOS system.
    data = volumes.volume_for("/System/Volumes/Data")
    container.forget()
    others = container.other_volumes(data.source)
    assert others is None or any(o.role == "System" for o in others)


def test_swap_usage():
    usage = container.swap_usage("total = 11264.00M  used = 9736.88M  free = 1527.12M  (encrypted)")
    assert usage == container.Swap(11264 * 1024 * 1024, round(9736.88 * 1024 * 1024))
    assert container.swap_usage("nonsense") is None


def lsof_record(pid: int, command: str, files: list[tuple[str, int, str, int, str]]) -> str:
    lines = [f"p{pid}", f"c{command}"]
    for fd, dev, inode, size, name in files:
        lines += [f"f{fd}", "tREG", f"D{hex(dev)}", f"i{inode}", f"s{size}", f"n{name}"]
    return "\n".join(lines)


def test_deleted_files_still_open(tmp_path: Path):
    dev = os.stat(tmp_path).st_dev
    output = "\n".join(
        [
            lsof_record(10, "AdobeAcrobat", [("5", dev, "1", 3_000, "/tmp/a"), ("6", dev, "2", 4_000, "/tmp/b")]),
            # The same file held by two processes is counted once.
            lsof_record(11, "Google Chrome Helper (GPU)", [("7", dev, "3", 500, "/c"), ("8", dev, "1", 3_000, "/tmp/a")]),
            lsof_record(12, "Google Chrome", [("txt", dev, "4", 200, "/d")]),
            lsof_record(13, "other disk", [("3", dev + 1, "9", 99_999, "/Volumes/x/e")]),
        ]
    )  # fmt: skip
    found = unseen.open_deleted(str(tmp_path), output)
    assert found == (
        unseen.OpenDeleted("AdobeAcrobat", 2, 7_000),
        unseen.OpenDeleted("Google Chrome", 2, 700),
    )
    assert unseen.open_deleted(str(tmp_path), "") == ()


def test_deleted_files_still_open_on_this_mac():
    found = unseen.open_deleted("/System/Volumes/Data")
    assert found is None or all(o.size >= 0 and o.files > 0 for o in found)


def test_snapshot_times():
    names = [
        "com.apple.TimeMachine.2026-11-30-111214.local",
        "com.apple.TimeMachine.2026-11-29-090000.local",
        "com.apple.something-else",
    ]
    times = unseen.snapshot_times(names)
    assert len(times) == 2 and times[0] < times[1]
    assert time.localtime(times[1])[:6] == (2026, 11, 30, 11, 12, 14)


def test_protected_folders_are_grouped():
    denied = [
        ("/System/Library/AssetsV2/com_apple_MobileAsset_UAF_FM_Visual", errno.EPERM),
        ("/private/var/db/Spotlight-V100", errno.EPERM),
        ("/private/var/folders/jv/x/0/com.apple.dmd", errno.EPERM),
        ("/private/var/db/lockdown", errno.EPERM),
        ("/Library/Caches/com.apple.aned", errno.EPERM),
        ("/Users/me/Library/VoiceTrigger/SAT", errno.EPERM),
        ("/private/var/db/AppleIntelligencePlatform", errno.EPERM),
    ]
    groups = unseen.group_denied(denied)
    assert [(name, len(folders)) for name, folders in groups] == [
        ("Apple Intelligence models", 2),
        ("Spotlight's index", 1),
        ("Apps' private temporary files and caches", 1),
        ("System caches", 1),
        ("macOS's own databases and settings", 1),
        ("Other folders", 1),
    ]


def fake_volume(used: int) -> volumes.Volume:
    return volumes.Volume("/", "Fake HD", "apfs", "/dev/x", 10 * used, used, used, 0)


def breakdown() -> unseen.Unseen:
    return unseen.Unseen(
        volume=fake_volume(10_000_000_000),
        found=7_000_000_000,
        unseen=3_000_000_000,
        denied=[
            ("/private/var/db/Spotlight-V100", errno.EPERM),
            ("/private/var/db/lockdown", errno.EPERM),
        ],
        snapshots=1,
        purgeable=None,
        open_deleted=(
            unseen.OpenDeleted("AdobeAcrobat", 98, 2_000_000_000),
            unseen.OpenDeleted("Google Chrome", 48, 100_000_000),
            unseen.OpenDeleted("Mail", 1, 1_000),
        ),
        snapshot_times=(time.time() - 60,),
    )


def test_the_card_breaks_not_scanned_down():
    u = breakdown()
    item = items.Item(tm.UNSEEN, None, -1, "Not Scanned", u.unseen, "", "", 0)  # type: ignore[arg-type]
    card = items.describe_unseen(item, u, "Fake HD")
    rows = dict(card.rows)
    assert rows["Deleted, open"] == (
        "2.1 GB in 147 files, held by AdobeAcrobat, Google Chrome and others"
    )
    assert rows["Unmeasured"] == "about 900.0 MB"
    assert rows["Such as"] == "Spotlight's index, macOS's own databases and settings"
    assert rows["Snapshots"].startswith("1 local Time Machine snapshot, taken today at ")
    assert "until those apps quit" in card.note


def test_the_window_lists_apps_and_groups(qtbot):
    u = breakdown()
    text = summary_html(u, "Fake HD")
    assert "2.1 GB in 147 deleted files that apps still have open" in text
    assert "AdobeAcrobat (2.0 GB), Google Chrome (100.0 MB), Mail (1.0 KB)" in text
    assert "About 900.0 MB that no app can measure" in text
    dialog = UnseenDialog(u, "Fake HD")
    qtbot.addWidget(dialog)
    groups = [dialog.folders.topLevelItem(i) for i in range(dialog.folders.topLevelItemCount())]
    assert [g.text(0) for g in groups] == [
        "Spotlight's index (1)",
        "macOS's own databases and settings (1)",
    ]
    assert groups[0].child(0).text(0) == "/private/var/db/Spotlight-V100"


@pytest.mark.gui
def test_swap_card_says_how_much_is_in_use(qtbot, sample: Path, monkeypatch):
    others = (container.OtherVolume("VM", "VM", 600_000),)
    monkeypatch.setattr(
        unseen, "space", lambda tree: unseen.Space(free=400_000, unseen=0, others=others)
    )
    monkeypatch.setattr(container, "swap_usage", lambda: container.Swap(500_000, 300_000))
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    box = next(b for b in w.map.ensure_layout().children if b.kind == tm.SWAP)
    card = w._describe(items.item_for(box, w.tree))
    assert card.title == "Swap"
    assert ("In use", "300.0 KB of 500.0 KB in swap files") in card.rows
    assert "restarting clears it" in card.note
    w.map.select(box)
    assert not w.act_reveal.isEnabled()
    found = w.map.item_at(QPoint(int(box.x + 2), int(box.y + 2)))
    assert found is not None and found[0] is box
