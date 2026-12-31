"""Checking for a newer DiskMap: the menu item, and the daily check if the user turned it on."""

from __future__ import annotations

import time

from PySide6.QtCore import QProcess, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox

from ... import __version__, updates
from .base import WindowBase

_HOUR_MS = 3_600_000


class Updates(WindowBase):
    """The main window's checks for a newer version."""

    def _build_updates(self) -> None:
        self._update_asked = False  # by the menu item, so it always answers
        self._update_process = QProcess(self)
        self._update_process.finished.connect(self._update_answered)
        self._update_process.errorOccurred.connect(self._update_failed_to_start)
        self._update_timer = QTimer(self, interval=_HOUR_MS)
        self._update_timer.timeout.connect(self._check_if_due)
        self.home.updateChecksChosen.connect(self._choose_update_checks)
        self.home.downloadRequested.connect(self.offer_found_update)

    def start_update_checks(self) -> None:
        """Begin the daily checks if they're on, or offer them on the home page."""
        choice = self.settings.update_checks
        if choice == "ask":
            self.home.ask_about_updates()
        elif choice == "on":
            if updates.is_newer(self.settings.update_found, __version__):
                self.home.show_update(self.settings.update_found)
            self._update_timer.start()
            self._check_if_due()

    def _choose_update_checks(self, on: bool) -> None:
        self.settings.update_checks = "on" if on else "off"
        self.settings.save()
        self._follow_update_setting()

    def _follow_update_setting(self) -> None:
        """Start or stop the daily checks after the setting changed."""
        if self.settings.update_checks == "on" and not self._update_timer.isActive():
            self.home.hide_note()
            self.start_update_checks()
        elif self.settings.update_checks == "off":
            self._update_timer.stop()
            self.home.hide_note()

    def _check_if_due(self) -> None:
        if updates.is_due(self.settings.update_checked_at, time.time()):
            self._ask_for_latest()

    def check_for_updates(self) -> None:
        """DiskMap ▸ Check for Updates: ask now, and say what the answer is."""
        self._update_asked = True
        self.act_updates.setEnabled(False)
        self._ask_for_latest()

    def _ask_for_latest(self) -> None:
        if self._update_process.state() == QProcess.ProcessState.NotRunning:
            program, *arguments = updates.COMMAND
            self._update_process.start(program, arguments)

    def _update_failed_to_start(self, error: QProcess.ProcessError) -> None:
        if error == QProcess.ProcessError.FailedToStart:  # otherwise ``finished`` follows
            self._show_answer(None)

    def _update_answered(self) -> None:
        self._show_answer(
            updates.parse_latest(bytes(self._update_process.readAllStandardOutput().data()))
        )

    def _show_answer(self, latest: str | None) -> None:
        asked, self._update_asked = self._update_asked, False
        self.act_updates.setEnabled(True)
        newer = latest is not None and updates.is_newer(latest, __version__)
        if latest is not None:
            self.settings.update_checked_at = time.time()
            self.settings.update_found = latest if newer else ""
            self.settings.save()
            if newer:
                self.home.show_update(latest)
        if not asked:
            return
        if latest is None:
            QMessageBox.warning(
                self,
                "Check for Updates",
                "DiskMap couldn't find out the latest version. Check that this Mac is online, "
                "then try again.",
            )
        elif not newer:
            QMessageBox.information(
                self, "Check for Updates", f"DiskMap is up to date. You have {__version__}."
            )
        else:
            self._offer_update(latest)

    def offer_found_update(self) -> None:
        """Say how to install the version the home page says is available."""
        self._offer_update(self.settings.update_found)

    def _offer_update(self, latest: str) -> None:
        """Say how to install version ``latest``, and offer to open its download page.

        macOS blocks each new download, and its message doesn't say how to get past that, so
        it's explained here, before DiskMap has been quit.
        """
        answer = QMessageBox.question(
            self,
            "Check for Updates",
            f"DiskMap {latest} is available. You have {__version__}.\n\n"
            "1. Download it, quit DiskMap, and put the new one in Applications in its place. Your "
            "saved scans and settings are kept.\n\n"
            "2. Open it. If macOS says it was not opened, click Done, not Move to Trash: Apple "
            "doesn't check DiskMap, so macOS blocks new downloads of it.\n\n"
            "3. In System Settings ▸ Privacy & Security, scroll down to the message about DiskMap "
            "and click Open Anyway.\n\n"
            "Open the download page? It has these steps too.",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Open,
            QMessageBox.StandardButton.Open,
        )
        if answer == QMessageBox.StandardButton.Open:
            self.open_download_page()

    def open_download_page(self) -> None:
        """Open the latest release's page in the browser."""
        QDesktopServices.openUrl(QUrl(updates.RELEASES_PAGE))
