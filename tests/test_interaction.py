from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from diskmap import finder
from diskmap.gui import items
from diskmap.gui.main_window import MainWindow
from diskmap.layout import treemap as tm
from diskmap.scan import store, walker

pytestmark = pytest.mark.gui


@pytest.fixture
def window(qtbot, sample: Path) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1000, 700)
    w.show()
    qtbot.waitExposed(w)
    w.open_path(str(sample))
    wait_idle(qtbot, w)
    # Let the relayout that follows the window's first resize happen before hovering.
    qtbot.waitUntil(lambda: not w.map._relayout.isActive(), timeout=2000)
    return w


def wait_idle(qtbot, w: MainWindow) -> None:
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)


def box_named(w: MainWindow, name: str) -> tm.Box:
    root = w.map.ensure_layout()
    assert root is not None
    return next(b for b in root.walk() if b.name == name)


def centre(b: tm.Box) -> QPoint:
    return QPoint(int(b.x + b.w / 2), int(b.y + b.h / 2))


def title_strip(b: tm.Box) -> QPoint:
    return QPoint(int(b.x + 10), int(b.y + 7))


def move(widget, pos: QPoint) -> None:
    # QTest.mouseMove doesn't reach widgets on the offscreen platform; send the real event.
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(pos),
        QPointF(widget.mapToGlobal(pos)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(widget, event)


def click(w: MainWindow, name: str) -> tm.Box:
    b = box_named(w, name)
    QTest.mouseClick(w.map, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre(b))
    return b


def test_hover_shows_the_path(qtbot, window: MainWindow, sample: Path):
    b = box_named(window, "big.bin")
    with qtbot.waitSignal(window.map.hoverChanged) as signal:
        move(window.map, centre(b))
    item = signal.args[0]
    assert item.name == "big.bin"
    assert item.real_path == str(sample / "docs" / "deep" / "deeper" / "big.bin")
    assert window.info.text().startswith(str(sample / "docs" / "deep" / "deeper" / "big.bin"))


def test_tooltip_text(window: MainWindow, sample: Path):
    tree = window.tree
    file_item = items.item_for(box_named(window, "big.bin"), tree)
    card = items.describe(file_item)
    labels = [k for k, _ in card.rows]
    assert card.title == "big.bin" and "Modified" in labels and "Full Path" in labels
    assert "Contains" not in labels
    folder_item = items.item_for(box_named(window, "docs"), tree)
    assert ("Contains", "3 files") in items.describe(folder_item).rows


def test_hover_outline_leaves_the_map_drawing_alone(window: MainWindow):
    pixmap = window.map._pixmap
    move(window.map, centre(box_named(window, "big.bin")))
    move(window.map, centre(box_named(window, "notes.txt")))
    window.map.repaint()
    assert window.map._pixmap is pixmap is not None


def test_double_click_a_title_strip_zooms_into_that_folder(window: MainWindow, sample: Path):
    b = box_named(window, "deep")
    QTest.mouseDClick(
        window.map, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, title_strip(b)
    )
    assert window.map.top is window.tree.find(str(sample / "docs" / "deep"))


def test_click_selects_and_escape_clears(qtbot, window: MainWindow):
    click(window, "big.bin")
    assert window.map.selected.name == "big.bin"
    assert window.act_trash.isEnabled() and window.act_quick_look.isEnabled()
    QTest.keyClick(window.map, Qt.Key.Key_Escape)
    assert window.map.selected is None
    assert not window.act_trash.isEnabled()


def test_double_click_zooms_and_navigation(qtbot, window: MainWindow, sample: Path):
    tree = window.tree
    docs = tree.find(str(sample / "docs"))
    b = box_named(window, "docs")
    QTest.mouseDClick(
        window.map, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, title_strip(b)
    )
    assert window.map.top is docs
    assert "<b>docs</b>" in window.crumb.text()
    assert window.windowTitle() == "DiskMap — docs"

    deep = tree.find(str(sample / "docs" / "deep"))
    window.zoom_to(deep)
    window.go_back()
    assert window.map.top is docs
    window.go_forward()
    assert window.map.top is deep
    window.go_up()
    assert window.map.top is docs
    window.go_top()
    assert window.map.top is tree.root
    assert not window.act_up.isEnabled()

    window.zoom_to(deep)
    window.crumb.linkActivated.emit("0")  # the root's link in the breadcrumb
    assert window.map.top is tree.root


def test_double_click_a_file_zooms_into_its_folder(window: MainWindow, sample: Path):
    b = box_named(window, "notes.txt")
    QTest.mouseDClick(
        window.map, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre(b)
    )
    assert window.map.top is window.tree.find(str(sample / "docs"))


def test_selection_survives_zooming_out(window: MainWindow, sample: Path):
    window.zoom_to(window.tree.find(str(sample / "docs")))
    click(window, "notes.txt")
    window.go_up()
    assert window.map.selected is not None and window.map.selected.name == "notes.txt"


def test_context_menu(window: MainWindow):
    click(window, "big.bin")
    texts = [a.text() for a in window.item_menu(window.map.selected).actions() if a.text()]
    assert texts[0] == "Zoom In"
    assert {"Quick Look", "Show in Finder", "Copy Path", "Move to Trash…"} <= set(texts)

    root = items.item_for(window.map.ensure_layout(), window.tree)
    window.map.select(window.map.ensure_layout())
    texts = [a.text() for a in window.item_menu(root).actions() if a.text()]
    assert "Move to Trash…" not in texts
    assert "Zoom In" not in texts


def test_copy_path_and_reveal(window: MainWindow, sample: Path, monkeypatch):
    revealed = []
    monkeypatch.setattr(finder, "reveal", revealed.append)
    click(window, "café.mov" if (sample / "media" / "café.mov").exists() else "notes.txt")
    window.act_copy_path.trigger()
    assert QGuiApplication.clipboard().text() == window.map.selected.real_path
    window.act_reveal.trigger()
    assert revealed == [window.map.selected.real_path]


@pytest.fixture
def answer(monkeypatch):
    def set_answer(button):
        monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: button))

    return set_answer


@pytest.fixture
def trashed(monkeypatch) -> list[str]:
    """Record trashing instead of filling the real Trash; the file is deleted instead."""
    paths: list[str] = []

    def fake_trash(path: str) -> str:
        paths.append(path)
        if os.path.isdir(path):
            import shutil

            shutil.rmtree(path)
        else:
            os.unlink(path)
        return path

    monkeypatch.setattr(finder, "trash", fake_trash)
    return paths


def test_move_file_to_trash(qtbot, window: MainWindow, sample: Path, answer, trashed):
    before = window.tree.root.count
    big = sample / "docs" / "deep" / "deeper" / "big.bin"
    size = os.lstat(big).st_blocks * 512
    click(window, "big.bin")
    answer(QMessageBox.StandardButton.Yes)
    window.act_trash.trigger()
    assert trashed == [str(big)]
    assert window.tree.root.count == before - 1
    assert "big.bin" not in {b.name for b in window.map.ensure_layout().walk()}
    assert window.map.selected is None
    assert window.info.text().startswith("Moved big.bin to the Trash")
    wait_idle(qtbot, window)
    saved = store.load(store.path_for(str(sample)))
    assert saved.root.count == before - 1
    assert saved.root.size == window.tree.root.size
    assert window.tree.root.size == walker.scan(str(sample)).root.size
    assert size > 0


def test_cancelled_trash_changes_nothing(window: MainWindow, answer, trashed):
    before = window.tree.root.count
    click(window, "big.bin")
    answer(QMessageBox.StandardButton.Cancel)
    window.act_trash.trigger()
    assert trashed == []
    assert window.tree.root.count == before


def test_trash_the_folder_being_shown(qtbot, window: MainWindow, sample: Path, answer, trashed):
    tree = window.tree
    deep = tree.find(str(sample / "docs" / "deep"))
    window.zoom_to(deep)
    window.map.select(window.map.ensure_layout())  # the folder itself
    answer(QMessageBox.StandardButton.Yes)
    window.act_trash.trigger()
    assert trashed == [str(sample / "docs" / "deep")]
    assert window.map.top is tree.find(str(sample / "docs"))
    assert tree.find(str(sample / "docs" / "deep")) is None
    window.go_back()  # history no longer holds the trashed folder
    assert window.map.top is not deep
    wait_idle(qtbot, window)


def test_trash_failure_is_reported(window: MainWindow, answer, monkeypatch):
    def fail(path: str) -> str:
        raise OSError("nope")

    warnings = []
    monkeypatch.setattr(finder, "trash", fail)
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a: warnings.append(a[2])))
    before = window.tree.root.count
    click(window, "big.bin")
    answer(QMessageBox.StandardButton.Yes)
    window.act_trash.trigger()
    assert warnings == ["nope"]
    assert window.tree.root.count == before


def test_rescan_this_folder(qtbot, window: MainWindow, sample: Path):
    tree = window.tree
    window.zoom_to(tree.find(str(sample / "docs" / "deep")))
    (sample / "docs" / "deep" / "new.bin").write_bytes(b"x" * 400_000)
    click(window, "big.bin")
    window.act_rescan_folder.trigger()
    wait_idle(qtbot, window)
    deeper = tree.find(str(sample / "docs" / "deep" / "deeper"))
    assert window.map.top is tree.find(str(sample / "docs" / "deep"))
    assert deeper is not None
    # Rescanning "deeper" (big.bin's folder) doesn't see new.bin one level up...
    assert "new.bin" not in {b.name for b in window.map.ensure_layout().walk()}
    window.map.select(window.map.ensure_layout())
    window.act_rescan_folder.trigger()
    wait_idle(qtbot, window)
    # ...rescanning "deep" does, and the map keeps showing it.
    assert "new.bin" in {b.name for b in window.map.ensure_layout().walk()}
    assert window.map.top.path() == str(sample / "docs" / "deep")
    assert store.load(store.path_for(str(sample))).root.count == tree.root.count


# The hover card


def test_hover_card_appears_quickly(qtbot, window: MainWindow, sample: Path):
    from diskmap.gui.hover_card import DELAY_MS

    card = window.map.card
    assert not card.isVisible()
    move(window.map, centre(box_named(window, "big.bin")))
    qtbot.waitUntil(card.isVisible, timeout=DELAY_MS + 400)
    assert card.title.text() == "big.bin"
    values = [v for v in card._values if v.isVisible()]
    path = str(sample / "docs" / "deep" / "deeper" / "big.bin")
    # Full Path on one line, shortened in the middle only if it's wider than the screen allows
    # (the offscreen screen is narrow; on a Mac's screen this path fits whole).
    widest = card._widest_value()
    expected = values[-1].fontMetrics().elidedText(path, Qt.TextElideMode.ElideMiddle, widest)
    assert values[-1].text() == expected
    assert not values[-1].wordWrap()
    assert card.width() >= values[-1].sizeHint().width()


def test_hover_card_follows_without_delay(qtbot, window: MainWindow):
    card = window.map.card
    move(window.map, centre(box_named(window, "big.bin")))
    qtbot.waitUntil(card.isVisible, timeout=1000)
    move(window.map, centre(box_named(window, "notes.txt")))
    assert card.title.text() == "notes.txt"  # updated at once, not after a delay


def test_hover_card_goes_away(qtbot, window: MainWindow):
    card = window.map.card
    b = box_named(window, "big.bin")
    move(window.map, centre(b))
    qtbot.waitUntil(card.isVisible, timeout=1000)
    QTest.mouseClick(
        window.map, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, centre(b)
    )
    assert not card.isVisible()
    move(window.map, centre(box_named(window, "notes.txt")))
    qtbot.waitUntil(card.isVisible, timeout=1000)
    window.map.leaveEvent(QEvent(QEvent.Type.Leave))
    assert not card.isVisible()


def test_hover_card_fits_a_long_note(qtbot):
    from PySide6.QtWidgets import QWidget

    from diskmap.gui.hover_card import HoverCard, swatch

    host = QWidget()
    qtbot.addWidget(host)
    card = HoverCard(host)
    plain = items.Card("a.bin", [("Size", "1 KB"), ("Full Path", "/a.bin")])
    card.show_card(plain, swatch(tm.FREE), QPoint(0, 0))  # first a card without a note
    short = card.height()
    note = "\n".join(["A sentence long enough to wrap on a narrow card, then some more."] * 6)
    rows = [("Size", "1 GB"), ("Volume", "Macintosh HD uses 861.0 GB; the scan found 772.2 GB")]
    card.show_card(items.Card("Not Scanned", rows, note), swatch(tm.UNSEEN), QPoint(0, 0))
    label = card.note
    assert label.height() >= label.heightForWidth(label.width())  # every line shows
    assert label.geometry().bottom() < card.height()
    assert label.width() > 360  # as wide as the card's lines
    card.show_card(plain, swatch(tm.FREE), QPoint(0, 0))
    assert not label.isVisible() and card.height() == short  # and back again


def test_hover_card_icons(window: MainWindow):
    from diskmap.gui import colours
    from diskmap.gui.hover_card import file_icon, folder_icon, icon_for, swatch

    root = window.map.ensure_layout()
    docs = next(b for b in root.walk() if b.name == "docs")
    icon = icon_for(docs, items.item_for(docs, window.tree))
    assert icon is folder_icon(docs.group)
    middle = icon.toImage().pixelColor(icon.width() // 2, icon.height() * 2 // 3)
    assert middle.rgb() == colours.folder_fill(docs.group, 1).rgb()
    big = next(b for b in root.walk() if b.name == "big.bin")
    assert not icon_for(big, items.item_for(big, window.tree)).isNull()
    assert file_icon("/x/a.bin") is file_icon("/y/b.BIN")  # looked up once per extension
    assert not swatch(tm.FREE).isNull()


class FakeQuickLook:
    """Stands in for the Quick Look panel, which the offscreen tests can't show."""

    def __init__(self) -> None:
        self.shown: list[str] = []
        self.path: str | None = None

    def is_open(self) -> bool:
        return self.path is not None

    def show(self, path: str) -> None:
        self.shown.append(path)
        self.path = path

    def close(self) -> None:
        self.path = None


def test_space_previews_the_file_under_the_mouse(qtbot, window: MainWindow, sample: Path):
    window.preview = preview = FakeQuickLook()
    notes = str(sample / "docs" / "notes.txt")
    click(window, "big.bin")  # selected, but the mouse moves on
    move(window.map, centre(box_named(window, "notes.txt")))
    QTest.keyClick(window.map, Qt.Key.Key_Space)
    assert preview.shown == [notes] and preview.is_open()
    assert window.map.selected.name == "notes.txt"  # what's previewed is selected, as in Finder
    QTest.keyClick(window.map, Qt.Key.Key_Space)  # again: closes it
    assert not preview.is_open() and preview.shown == [notes]
    QTest.keyClick(window.map, Qt.Key.Key_Space)
    assert preview.shown == [notes, notes]


def test_space_on_another_file_moves_the_preview(qtbot, window: MainWindow, sample: Path):
    window.preview = preview = FakeQuickLook()
    move(window.map, centre(box_named(window, "notes.txt")))
    QTest.keyClick(window.map, Qt.Key.Key_Space)
    move(window.map, centre(box_named(window, "big.bin")))
    QTest.keyClick(window.map, Qt.Key.Key_Space)
    big = str(sample / "docs" / "deep" / "deeper" / "big.bin")
    assert preview.is_open() and preview.path == big
    assert window.map.selected.name == "big.bin"


def test_space_with_nothing_under_the_mouse_previews_the_selection(
    window: MainWindow, sample: Path
):
    window.preview = preview = FakeQuickLook()
    click(window, "big.bin")
    window.map.leaveEvent(QEvent(QEvent.Type.Leave))
    window.quick_look()
    assert preview.shown == [str(sample / "docs" / "deep" / "deeper" / "big.bin")]
    window.quick_look()  # nothing under the mouse: Space closes it
    assert not preview.is_open()


def test_quick_look_hands_the_panel_the_file():
    from diskmap.gui.quick_look import _classes

    panel_class, source_class = _classes()  # loads macOS's QuickLookUI without showing anything
    assert panel_class.__name__ == "QLPreviewPanel"
    source = source_class.alloc().init()
    source.path = "/tmp/a file.mov"
    assert source.numberOfPreviewItemsInPreviewPanel_(None) == 1
    assert source.previewPanel_previewItemAtIndex_(None, 0).path() == "/tmp/a file.mov"
