"""Checking for a newer version: reading the answer, when to ask, and what's shown."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QObject
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from diskmap import updates
from diskmap.gui.main_window import MainWindow
from diskmap.gui.preferences import PreferencesDialog
from diskmap.gui.window import updates as window_updates
from diskmap.settings import Settings


def test_reading_the_answer():
    def parse(tag):
        return updates.parse_latest(json.dumps({"tag_name": tag}).encode())

    assert parse("v1.2.0") == "1.2.0" and parse("v1.10.3") == "1.10.3"
    for odd in ("1.2.0", "v1.2", "v1.2.0<b>", "v1.2.0\n", "", None, 5, ["v1.2.0"]):
        assert parse(odd) is None
    for bad in (b"", b"<html>", b"[]", b"{}", b"null", b"\xff"):
        assert updates.parse_latest(bad) is None


def test_which_is_newer():
    assert updates.is_newer("1.2.0", "1.1.0") and updates.is_newer("1.10.0", "1.9.9")
    assert not updates.is_newer("1.1.0", "1.1.0") and not updates.is_newer("1.0.0", "1.1.0")
    # A build made between 1.1.0 and 1.1.1.
    assert not updates.is_newer("1.1.0", "1.1.1.dev3+gabc")
    assert updates.is_newer("1.1.1", "1.1.1.dev3+gabc")
    assert not updates.is_newer("", "1.1.0")


def test_once_a_day():
    now = time.time()
    assert updates.is_due(0, now) and updates.is_due(now - 90_000, now)
    assert not updates.is_due(now - 3600, now)
    assert updates.is_due(now + 3600, now)  # the clock was put back


def test_only_a_version_number_is_asked_for():
    from diskmap.updates import _LATEST, RELEASES_PAGE

    assert _LATEST.startswith("https://api.github.com/") and "?" not in _LATEST
    assert RELEASES_PAGE.startswith("https://github.com/tom-varga/DiskMap/")


@pytest.fixture
def said(monkeypatch) -> list[str]:
    """What the message boxes said; the question is answered with Open."""
    texts: list[str] = []

    def note(result):
        return staticmethod(lambda *a, **k: (texts.append(a[2]), result)[1])

    monkeypatch.setattr(QMessageBox, "information", note(None))
    monkeypatch.setattr(QMessageBox, "warning", note(None))
    monkeypatch.setattr(QMessageBox, "question", note(QMessageBox.StandardButton.Open))
    return texts


@pytest.fixture
def opened(monkeypatch) -> list[str]:
    urls: list[str] = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: urls.append(url.toString()))
    return urls


@pytest.fixture
def window(qtbot, monkeypatch) -> MainWindow:
    monkeypatch.setattr(window_updates, "__version__", "1.1.0")
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    w.go_home()
    return w


def answer(monkeypatch, tag: str) -> None:
    text = json.dumps({"tag_name": tag})
    monkeypatch.setattr(updates, "COMMAND", ("/bin/echo", text))


def checked(qtbot, w: QObject) -> None:
    qtbot.waitUntil(lambda: w.settings.update_checked_at > 0, timeout=5000)


@pytest.mark.gui
def test_asking_from_the_menu(qtbot, window, said, opened, monkeypatch):
    answer(monkeypatch, "v1.2.0")
    window.act_updates.trigger()
    assert not window.act_updates.isEnabled()
    qtbot.waitUntil(lambda: bool(opened), timeout=5000)
    assert "DiskMap 1.2.0 is available" in said[0]
    assert "click Done, not Move to Trash" in said[0] and "Open Anyway" in said[0]
    assert opened == [updates.RELEASES_PAGE] and window.act_updates.isEnabled()

    answer(monkeypatch, "v1.1.0")
    window.act_updates.trigger()
    qtbot.waitUntil(lambda: len(said) == 2, timeout=5000)
    assert "up to date" in said[1] and window.settings.update_found == ""


@pytest.mark.gui
@pytest.mark.parametrize("command", ["/usr/bin/false", "/no/such/program"])
def test_no_answer(qtbot, window, said, monkeypatch, command):
    monkeypatch.setattr(updates, "COMMAND", (command,))
    window.act_updates.trigger()
    qtbot.waitUntil(lambda: bool(said), timeout=5000)
    qtbot.wait(100)
    assert len(said) == 1 and "online" in said[0]
    assert window.act_updates.isEnabled() and window.settings.update_checked_at == 0


@pytest.mark.gui
def test_nothing_is_asked_until_the_user_says_so(qtbot, window, said, opened, monkeypatch):
    answer(monkeypatch, "v1.2.0")
    window.start_update_checks()
    qtbot.wait(300)
    assert window.settings.update_checked_at == 0
    assert "once a day?" in window.home.note_text.text() and window.home.note.isVisible()

    window.home.note_yes.click()
    checked(qtbot, window)
    assert Settings.load().update_checks == "on" and Settings.load().update_found == "1.2.0"
    assert window.home.note.isVisible()
    assert window.home.note_text.text() == "DiskMap 1.2.0 is available."
    assert not said  # the daily check never opens a message
    window.home.note_yes.click()
    assert "DiskMap 1.2.0 is available" in said[0] and "Open Anyway" in said[0]
    assert opened == [updates.RELEASES_PAGE]


@pytest.mark.gui
def test_no_thanks(qtbot, window, monkeypatch):
    answer(monkeypatch, "v1.2.0")
    window.start_update_checks()
    window.home.note_no.click()
    assert not window.home.note.isVisible() and Settings.load().update_checks == "off"
    window.start_update_checks()
    qtbot.wait(200)
    assert not window.home.note.isVisible() and window.settings.update_checked_at == 0


@pytest.mark.gui
def test_the_day_is_kept_between_launches(qtbot, window, monkeypatch, support_dir: Path):
    answer(monkeypatch, "v1.3.0")
    window.settings.update_checks = "on"
    window.settings.update_checked_at = asked_at = time.time() - 3600
    window.settings.update_found = "1.2.0"
    window.start_update_checks()
    qtbot.wait(200)
    assert window.settings.update_checked_at == asked_at  # not asked again yet
    assert "1.2.0" in window.home.note_text.text()  # but still said


@pytest.mark.gui
def test_the_setting(qtbot, window):
    dialog = PreferencesDialog(Settings())
    qtbot.addWidget(dialog)
    assert not dialog.update_checks.isChecked()
    assert dialog.result_settings().update_checks == "ask"  # left alone
    dialog.update_checks.setChecked(True)
    on = dialog.result_settings()
    assert on.update_checks == "on"
    window._change_settings(on)
    assert window._update_timer.isActive()
    dialog = PreferencesDialog(on)
    qtbot.addWidget(dialog)
    dialog.update_checks.setChecked(False)
    window._change_settings(dialog.result_settings())
    assert not window._update_timer.isActive() and Settings.load().update_checks == "off"
