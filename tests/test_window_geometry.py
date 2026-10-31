from __future__ import annotations

import pytest

from diskmap.gui.main_window import MainWindow
from diskmap.settings import Settings

pytestmark = pytest.mark.gui


def test_window_reopens_where_it_was(qtbot):
    first = MainWindow()
    qtbot.addWidget(first)
    first.show()
    first.setGeometry(123, 145, 1111, 777)
    first.close()
    assert Settings.load().window_geometry

    second = MainWindow()
    qtbot.addWidget(second)
    second.show()
    assert second.geometry() == first.geometry()


def test_first_run_uses_the_default_size(qtbot):
    w = MainWindow()
    qtbot.addWidget(w)
    assert (w.width(), w.height()) == (1400, 900)


def test_unreadable_geometry_is_ignored(qtbot):
    Settings(window_geometry="not base64 geometry").save()
    w = MainWindow()
    qtbot.addWidget(w)
    assert (w.width(), w.height()) == (1400, 900)


def test_changing_settings_keeps_the_geometry(qtbot):
    first = MainWindow()
    qtbot.addWidget(first)
    first.show()
    first.setGeometry(50, 60, 1000, 700)
    first.save_geometry()
    first.show_settings()
    first._dialog.accept()
    assert Settings.load().window_geometry == first.settings.window_geometry != ""
