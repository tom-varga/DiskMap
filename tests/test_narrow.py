"""The window can be made narrow: the bar shortens its labels and the path, and the status line
and home page fit (offscreen, on the 1600 x 1000 test screen)."""

from __future__ import annotations

from pathlib import Path

import pytest

from diskmap.gui.elided_label import ElidedLabel
from diskmap.gui.home import HomePage
from diskmap.gui.main_window import MainWindow
from helpers import write

pytestmark = pytest.mark.gui


@pytest.fixture
def window(qtbot, sample: Path) -> MainWindow:
    deep = sample / "one" / "two" / "three" / "four" / "five" / "six"
    write(deep / "far.bin", 100_000)
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1500, 800)
    w.show()
    w.open_path(str(sample))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    w.zoom_to(w.tree.find(str(deep)))
    return w


def settle(qtbot, w: MainWindow, width: int) -> None:
    w.resize(width, 700)
    qtbot.waitUntil(lambda: w.bar.width() <= width, timeout=2000)


def test_the_window_can_be_narrow(qtbot, window: MainWindow):
    assert window.minimumSizeHint().width() < 950
    settle(qtbot, window, window.minimumSizeHint().width())
    assert window.width() < 950
    assert window.admin_button.text() == "Admin Rescan" and window.kind_button.text() == "By Kind"

    # Once the bar is laid out again for the short labels, every button has the room it needs.
    def fits(b) -> bool:
        return b.width() >= b.sizeHint().width() or b.minimumWidth() == b.maximumWidth()

    qtbot.waitUntil(lambda: all(fits(b) for b in window._bar_buttons()), timeout=2000)


def test_wide_windows_get_the_full_labels(qtbot, window: MainWindow):
    settle(qtbot, window, 1500)
    assert window.admin_button.text() == "Rescan as Administrator"
    assert window.kind_button.text() == "Color by Kind"


def test_the_path_leaves_out_middle_folders(qtbot, window: MainWindow, sample: Path):
    settle(qtbot, window, window.minimumSizeHint().width())
    assert window.crumb.text().startswith("…  ›  <b>six</b>")  # at its narrowest: the folder alone
    settle(qtbot, window, window.minimumSizeHint().width() + 180)
    text = window.crumb.text()
    assert "…" in text and "<b>six</b>" in text and ">five</a>" in text and "'0'" in text
    assert window.crumb.toolTip() == str(sample / "one" / "two" / "three" / "four" / "five" / "six")
    # The folders left showing still take you there.
    window._on_crumb("0")
    assert window.map.top is window.tree.root
    settle(qtbot, window, 1500)
    window.go_back()
    assert "…" not in window.crumb.text() and window.crumb.toolTip() == ""


def test_long_status_lines_are_shortened(qtbot):
    label = ElidedLabel("A status line far longer than the room it has, so it ends with …")
    qtbot.addWidget(label)
    label.show()  # a hidden widget isn't sent resize events
    assert label.minimumSizeHint().width() < 100
    label.resize(80, 20)
    label.setText(label.text())
    assert label.toolTip().startswith("A status line")
    label.resize(2000, 20)
    assert label.toolTip() == ""


def test_home_page_tiles_go_into_one_column(qtbot):
    home = HomePage()
    qtbot.addWidget(home)
    home.resize(1300, 700)
    home.show()
    assert home._columns == 2
    home.resize(700, 700)
    assert home._columns == 1
    qtbot.waitUntil(lambda: home.minimumSizeHint().width() < 700, timeout=2000)
