"""Coloring and totalling by kind of file (milestone 12)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from diskmap import finder
from diskmap.gui import colours
from diskmap.gui.main_window import MainWindow
from diskmap.layout import kinds
from diskmap.layout import treemap as tm
from diskmap.layout.kinds import KindHighlight, KindIndex, extension_kind, folder_kind
from diskmap.scan import walker
from diskmap.scan.tree import Tree
from diskmap.settings import Settings
from helpers import write


def test_extensions():
    assert extension_kind("Holiday.MOV") == kinds.VIDEO
    assert extension_kind("IMG_0001.HEIC") == kinds.PHOTOS
    assert extension_kind("song.flac") == kinds.AUDIO
    assert extension_kind("tax.pdf") == kinds.DOCUMENTS
    assert extension_kind("backup.tar.gz") == kinds.ARCHIVES
    assert extension_kind("Docker.raw") == kinds.ARCHIVES  # a disk image, not a camera's raw
    assert extension_kind("Installer.pkg") == kinds.APPS
    assert extension_kind("libfoo.dylib") == kinds.DEVELOPER
    assert extension_kind("README") == kinds.OTHER
    assert extension_kind(".hidden") == kinds.OTHER
    assert extension_kind("data.weird") == kinds.OTHER


def test_special_folders_and_packages():
    assert folder_kind("Photos Library.photoslibrary") == kinds.PHOTOS
    assert folder_kind("Xcode.app") == kinds.APPS
    assert folder_kind("Caches") == kinds.CACHES
    assert folder_kind("node_modules") == kinds.DEVELOPER
    assert folder_kind("Movie.fcpbundle") == kinds.VIDEO
    assert folder_kind("Documents") is None
    assert folder_kind(".app") is None  # a name that's only a suffix isn't a package


@pytest.fixture
def tree(sample: Path) -> Tree:
    write(sample / "Viewer.app" / "Contents" / "intro.mov", 40_000)  # apps: inside an .app
    write(sample / "Viewer.app" / "Contents" / "Caches" / "clip.mp4", 30_000)  # outermost wins
    write(sample / "Library" / "Caches" / "thumbs" / "a.jpg", 20_000)
    write(sample / "Pictures" / "b.heic", 50_000)
    write(sample / "Pictures" / "c.heic", 60_000)
    write(sample / "Pictures" / "notes.txt", 4_000)
    return walker.Scanner(str(sample)).run()


def find(tree: Tree, rel: str):
    d = tree.find(tree.root.name + "/" + rel)
    assert d is not None
    return d


def test_totals_add_up_and_follow_the_rules(tree: Tree):
    ix = KindIndex(tree).run()
    root = ix.totals(tree.root)
    assert root.total == tree.root.size
    app = ix.totals(find(tree, "Viewer.app"))
    assert app.sizes[kinds.APPS] == app.total == find(tree, "Viewer.app").size
    assert ix.totals(find(tree, "Library")).sizes[kinds.CACHES] > 0
    pictures = ix.totals(find(tree, "Pictures"))
    assert pictures.most() == kinds.PHOTOS
    assert pictures.sizes[kinds.DOCUMENTS] > 0
    caches = find(tree, "Viewer.app/Contents/Caches")
    assert ix.file_kind(caches, "clip.mp4") == kinds.APPS
    assert ix.folder_context(caches) == kinds.APPS
    assert ix.folder_context(find(tree, "Pictures")) is None
    assert ix.file_kind(find(tree, "Pictures"), "b.heic") == kinds.PHOTOS


def test_slices_give_the_same_totals_and_lengths_work(tree: Tree):
    whole = KindIndex(tree).run()
    sliced = KindIndex(tree)
    steps = 0
    while not sliced.step(1):
        steps += 1
    assert steps > 5 and sliced.totals(tree.root) == whole.totals(tree.root)
    logical = KindIndex(tree, logical=True).run()
    assert logical.totals(tree.root).total == tree.root.logical_size


def test_kind_highlight(tree: Tree):
    ix = KindIndex(tree).run()
    root = tm.layout(tree.root, 0, 0, 900, 600)
    photos = KindHighlight(ix, kinds.PHOTOS)
    assert photos.outlined is False
    pictures = next(b for b in root.walk() if b.kind == tm.FOLDER and b.name == "Pictures")
    lit = {b.name for b in pictures.children if photos.lit(b, pictures.children)}
    assert lit == {"b.heic", "c.heic"}
    app = next(b for b in root.walk() if b.kind == tm.FOLDER and b.name == "Viewer.app")
    assert KindHighlight(ix, kinds.APPS).lit(app, root.children)  # a package is lit whole
    assert not photos.lit(app, root.children) and photos.holds(pictures.dir)
    # A block of small items is lit only for kinds its blocks with their own place don't show.
    small = tm.Box(0, 0, 3, 3, tm.SMALL, 2, 4096, pictures.dir, "", 1)
    shown = [b for b in pictures.children if b.name != "notes.txt"]
    assert KindHighlight(ix, kinds.DOCUMENTS).lit(small, [*shown, small])
    assert not photos.lit(small, [*shown, small])


@pytest.fixture
def window(qtbot, tree: Tree, sample: Path) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1500, 700)  # wide enough for the bar's full labels
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    return w


@pytest.mark.gui
def test_colour_by_kind_is_remembered_and_drawn(qtbot, window: MainWindow):
    assert window.act_colour_folder.isChecked() and window.map.kinds is None
    assert window.kinds is None  # not worked out until something needs it
    window.act_colour_kind.trigger()
    window._kinds_work.finish()
    assert window.map.kinds is window.kinds and window.kinds.done
    assert Settings.load().colour_by == "kind"
    image = window.map.render_pixmap().toImage()
    dpr = image.devicePixelRatio()
    heic = next(b for b in window.map.ensure_layout().walk() if b.name == "c.heic")
    pixel = image.pixelColor(int((heic.x + heic.w / 2) * dpr), int((heic.y + heic.h * 0.8) * dpr))
    shade = colours.kind_shade(kinds.PHOTOS)
    assert abs(pixel.hueF() - shade.hueF()) < 0.05  # drawn in the photos color
    window.act_colour_folder.trigger()
    assert window.map.kinds is None and Settings.load().colour_by == "folder"


@pytest.mark.gui
def test_kinds_tab_and_lighting_up_a_kind(qtbot, window: MainWindow):
    if not window.act_show_list.isChecked():
        window.act_show_list.trigger()
    window.panel.tabs.setCurrentWidget(window.panel.kinds)
    assert "Working out" in window.panel.kinds.summary.text()
    window._kinds_work.finish()
    table = window.panel.kinds.kinds
    names = [table.topLevelItem(i).text(0) for i in range(table.topLevelItemCount())]
    assert names[0] == "Other"  # big.bin is the largest thing in the sample
    assert "Apps" in names and "Caches" in names
    photos_row = table.topLevelItem(names.index("Photos and Images"))
    photos_row.setSelected(True)
    highlight = window.map.matches
    assert isinstance(highlight, KindHighlight) and highlight.kind == kinds.PHOTOS
    assert window.info.text().startswith("Photos and Images: ")
    window.search.setText("notes")  # a search takes over the highlighting
    window.finder.finish_now()
    assert window.panel.kinds.chosen() is None and window.map.matches.count == 2
    window.search.setText("")
    window.panel.tabs.setCurrentWidget(window.panel.kinds)  # the search showed its own tab
    photos_row = next(
        table.topLevelItem(i)
        for i in range(table.topLevelItemCount())
        if table.topLevelItem(i).text(0) == "Photos and Images"
    )
    photos_row.setSelected(True)
    table.clearSelection()  # choosing no kind turns it off
    assert window.map.matches is None


@pytest.mark.gui
def test_kinds_follow_changes_to_the_scan(qtbot, window: MainWindow, sample: Path, monkeypatch):
    window.act_colour_kind.trigger()
    window._kinds_work.finish()
    before = window.kinds
    monkeypatch.setattr(finder, "trash", lambda path: None)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    pictures = window.tree.find(str(sample / "Pictures"))
    window.map.select(window.map.box_for(pictures, pictures.file_names().index("c.heic")))
    window.move_to_trash()
    assert window.map.kinds is before  # the old colors stay until the new totals are ready
    window._kinds_work.finish()
    assert window.kinds is not before
    assert window.kinds.totals(window.tree.root).total == window.tree.root.size
    window.act_colour_folder.trigger()


@pytest.mark.gui
def test_colour_by_kind_button(qtbot, window: MainWindow):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    button = window.kind_button
    assert button.text() == "Color by Kind" and button.isCheckable() and not button.isChecked()
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    window._kinds_work.finish()
    assert button.isChecked() and window.act_colour_kind.isChecked()
    assert window.map.kinds is not None and Settings.load().colour_by == "kind"
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)  # again: back to folders
    assert not button.isChecked() and window.act_colour_folder.isChecked()
    assert window.map.kinds is None and Settings.load().colour_by == "folder"
    window.act_colour_kind.trigger()  # the menu moves the button too
    assert button.isChecked()
    assert "instead of by folder" in button.toolTip()
    window.act_colour_folder.trigger()
