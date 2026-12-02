"""The progress page's bar must not keep the CPU busy once the job is done."""

from __future__ import annotations

from diskmap.gui.progress import ProgressPage


def test_busy_bar_is_not_drawn_by_the_mac_style(qtbot):
    # The macOS style's busy bar animates forever once shown, even hidden or deleted. Offscreen
    # tests can't see that animation, so check the bar is drawn by a style that stops.
    page = ProgressPage()
    qtbot.addWidget(page)
    page.start("Opening the saved scan…", None, False)
    assert page.bar.maximum() == 0  # busy
    assert page.bar.style().name().lower() == "fusion"
