from __future__ import annotations

import re

import pytest
from PySide6.QtWidgets import QMessageBox

from diskmap.gui import help_viewer
from diskmap.gui.main_window import MainWindow

pytestmark = pytest.mark.gui


@pytest.fixture
def window(qtbot) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    return w


def anchor_names(browser) -> set[str]:
    names: set[str] = set()
    block = browser.document().begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            names.update(it.fragment().charFormat().anchorNames())
            it += 1
        block = block.next()
    return names


def test_help_shows_the_user_guide(qtbot, window: MainWindow):
    window.act_help.trigger()
    dialog = window._help
    assert dialog is not None and dialog.isVisible()
    assert dialog.windowTitle() == "DiskMap Help"
    assert "DiskMap never changes your files" in dialog.browser.toPlainText()


def test_every_contents_link_has_a_heading(qtbot, window: MainWindow):
    window.show_help()
    browser = window._help.browser
    guide = help_viewer.find_user_guide().read_text()
    contents = guide.split("## Contents", 1)[1].split("\n## ", 1)[0]
    links = re.findall(r"\]\(#([^)]+)\)", contents)
    assert len(links) >= 10
    assert set(links) <= anchor_names(browser)
    window._help.resize(700, 400)
    bar = browser.verticalScrollBar()
    browser.scrollToAnchor(links[-1])
    assert bar.value() > 0


def test_about(window: MainWindow, monkeypatch):
    shown = []
    monkeypatch.setattr(
        QMessageBox, "about", staticmethod(lambda parent, title, text: shown.append(text))
    )
    window.act_about.trigger()
    assert "DiskMap" in shown[0] and "never changes your files" in shown[0]
