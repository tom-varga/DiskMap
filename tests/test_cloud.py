"""iCloud Drive: its tile, the files that are only online, and the sizes its map shows."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from diskmap.gui.home import HomePage
from diskmap.gui.items import describe, file_item, status_text, title
from diskmap.gui.main_window import MainWindow
from diskmap.layout import treemap as tm
from diskmap.scan import bulk, cloud, fallback, store, volumes
from diskmap.scan.walker import scan
from helpers import write


@pytest.fixture
def drive() -> Path:
    """A stand-in for the iCloud Drive folder, with an app's folder and the user's own."""
    root = Path(cloud.FOLDER)
    write(root / "com~apple~CloudDocs" / "plan.txt", 300_000)
    write(root / "com~apple~CloudDocs" / "film.mov", 700_000)
    write(root / "X1~com~example~Notes" / "note.txt", 50_000)
    return root


@pytest.fixture
def film_online(monkeypatch) -> None:
    """Make film.mov look online-only: macOS doesn't let a program set that flag itself."""
    real = bulk.list_dir

    def list_dir(path, buf, dev=0):
        out = real(path, buf, dev)
        if "film.mov" in out.names:
            out.online.append("film.mov")
            out.sizes[out.names.index("film.mov")] = 0
        return out

    monkeypatch.setattr(bulk, "list_dir", list_dir)


def test_readers_agree_with_lstat_with_flags_set(tmp_path: Path):
    for i, name in enumerate(("plain", "hidden", "nodump")):
        write(tmp_path / name, 5000 * (i + 1))
    os.chflags(tmp_path / "hidden", 0x8000)
    os.chflags(tmp_path / "nodump", 0x1)
    os.link(tmp_path / "hidden", tmp_path / "second")
    a = bulk.list_dir(str(tmp_path), bulk.new_buffer())
    b = fallback.list_dir(str(tmp_path))
    assert a.online == b.online == []
    for i, name in enumerate(a.names):
        st = os.lstat(tmp_path / name)
        assert (a.sizes[i], a.logical[i], a.mtimes[i]) == (
            st.st_blocks * 512,
            st.st_size,
            int(st.st_mtime),
        )
    assert {f for _, f in a.links} == {os.lstat(tmp_path / "hidden").st_ino}


def test_online_files_are_kept_with_the_scan(drive: Path, film_online):
    tree = store.loads(store.dumps(scan(str(drive))))
    docs = tree.find(str(drive / "com~apple~CloudDocs"))
    assert docs.online == {"film.mov"}
    assert docs.logical_size == 1_000_000 and docs.size < 400_000


def test_scans_from_before_still_open(drive: Path, film_online, monkeypatch):
    header = store._header

    def without(tree):
        return {k: v for k, v in header(tree).items() if k != "online"}

    monkeypatch.setattr(store, "_header", without)
    tree = store.loads(store.dumps(scan(str(drive))))
    assert tree.root.count == 3 and not any(d.online for d in tree.dirs())


def test_quota():
    assert cloud.parse_quota("1497169054571 bytes of quota remaining in personal account\n") == (
        1497169054571
    )
    assert cloud.parse_quota("") is None and cloud.parse_quota("not signed in") is None


def test_names(drive: Path):
    assert volumes.display_name(str(drive), str(drive)) == "iCloud Drive"
    assert cloud.holds(str(drive / "a")) and not cloud.holds(str(drive))
    tree = scan(str(drive))
    cloud.add_labels(tree)
    own = next(d for d in tree.root.dirs if d.name == cloud.OWN_FILES)
    assert own.shown_name == "Your files"
    assert own.path().endswith("/com~apple~CloudDocs")  # paths keep the real name


@pytest.mark.gui
def test_the_tile(qtbot, drive: Path):
    page = HomePage()
    qtbot.addWidget(page)
    tile = next(t for t in page.tiles if t.path == cloud.FOLDER)
    qtbot.waitUntil(lambda: tile.detail.text() == "5.0 GB free in your iCloud plan", timeout=5000)
    page.refresh()  # it's remembered
    tile = next(t for t in page.tiles if t.path == cloud.FOLDER)
    assert tile.detail.text() == "5.0 GB free in your iCloud plan"


@pytest.mark.gui
def test_no_tile_without_icloud(qtbot):
    page = HomePage()
    qtbot.addWidget(page)
    assert cloud.FOLDER not in [t.path for t in page.tiles]


@pytest.mark.gui
def test_the_map(qtbot, drive: Path, sample: Path, film_online, monkeypatch):
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1100, 750)
    w.show()

    def open_it(path: Path) -> None:
        w.open_path(str(path))
        qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)

    open_it(drive)
    assert w.map.logical and w.act_logical.isChecked()
    root = w.map.ensure_layout()
    assert (root.name, root.size) == ("iCloud Drive", 1_050_000)
    own = next(b for b in root.children if b.name == "Your files")
    film = next(b for b in own.children if b.name == "film.mov")
    assert film.kind == tm.FILE and film.size == 700_000

    item = file_item(w.tree, own.dir, film.index, logical=True)
    assert item.online and "online only" in describe(item).text() + status_text(item)
    folder = w._item(own.dir, -1)
    assert title(folder) == "Your files" and folder.name == cloud.OWN_FILES
    assert "On this Mac" in w._describe(folder).text()
    assert "1.1 MB in iCloud Drive" in w._summary and "aren't included" in w._summary

    # The online file is drawn paler than the one beside it.
    image = w.map.render_pixmap().toImage()
    plan = next(b for b in own.children if b.name == "plan.txt")
    scale = image.devicePixelRatio()

    def shade(b: tm.Box) -> float:
        return image.pixelColor(
            round((b.x + b.w * 0.75) * scale), round((b.y + b.h * 0.8) * scale)
        ).lightnessF()

    assert shade(film) > shade(plan)

    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a[2])))
    w.map.select_item(item)
    w.move_to_trash()
    assert "other devices" in asked[0]

    # Anything else goes back to the sizes it showed before.
    open_it(sample)
    assert not w.map.logical and not w.act_logical.isChecked()
