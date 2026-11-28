"""When the Mac switches between light and dark mode, cards and tiles change color too."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QWidget

from diskmap.gui import items
from diskmap.gui.home import HomePage
from diskmap.gui.hover_card import HoverCard, file_icon

pytestmark = pytest.mark.gui

LIGHT = ("#ececec", "#000000")
DARK = ("#1e1e1e", "#ffffff")


def use(colors: tuple[str, str]) -> None:
    """Switch the app's palette, the way macOS does when its appearance changes."""
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    palette = QPalette(app.palette())
    window, text = colors
    for role, color in ((QPalette.ColorRole.Window, window), (QPalette.ColorRole.WindowText, text)):
        palette.setColor(role, QColor(color))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(window).darker(110))
    app.setPalette(palette)
    app.processEvents()


@pytest.fixture
def light(qtbot) -> Iterator[None]:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = QPalette(app.palette())
    use(LIGHT)
    yield
    app.setPalette(before)


def corner(widget: QWidget) -> str:
    """Return the color just inside the widget's border."""
    return widget.grab().toImage().pixelColor(3, 3).name()


def test_the_hover_card_turns_dark(qtbot, light):
    host = QWidget()
    qtbot.addWidget(host)
    card = HoverCard(host)
    card.show_card(items.Card("a.bin", [("Size", "1 KB")]), file_icon(""), QPoint(0, 0))
    assert corner(card) == LIGHT[0]
    card.hide()
    use(DARK)
    card.show_card(items.Card("a.bin", [("Size", "1 KB")]), file_icon(""), QPoint(0, 0))
    assert corner(card) == DARK[0]
    assert card.title.palette().windowText().color().name() == DARK[1]


def test_the_home_banner_turns_dark(qtbot, light):
    page = HomePage()
    qtbot.addWidget(page)
    page.banner.resize(200, 40)
    banner = corner(page.banner)
    use(DARK)
    assert corner(page.banner) != banner
    assert QColor(corner(page.banner)).lightness() < 128
