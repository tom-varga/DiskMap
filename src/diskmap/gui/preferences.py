"""The Settings window: the ignore list, keeping earlier scans, and checking for updates."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..scan import store
from ..settings import Settings
from ..units import fmt_size


class PreferencesDialog(QDialog):
    """Edits a copy of the settings; :meth:`result_settings` returns it when accepted."""

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self.setWindowTitle("Settings")
        self.resize(520, 440)
        explain = QLabel(
            "<b>Ignore list.</b> Ignored items are left out of the map and shown as one "
            "“ignored” block in their folder, so the totals still add up.<br><br>"
            "Enter a <b>name</b> to ignore everything called that, anywhere "
            "(wildcards work: <tt>node_modules</tt>, <tt>*.photoslibrary</tt>), "
            "or a <b>folder path</b> starting with / or ~ to ignore one folder."
        )
        explain.setWordWrap(True)
        explain.setTextFormat(Qt.TextFormat.RichText)
        self.entries = QListWidget()
        self.entries.addItems(settings.ignore)
        self.entries.itemSelectionChanged.connect(self._update)
        self.field = QLineEdit()
        self.field.setPlaceholderText("node_modules, *.photoslibrary or ~/Backups")
        self.field.returnPressed.connect(self.add)
        self.field.textChanged.connect(self._update)
        self.add_button = QPushButton("Add")
        self.add_button.clicked.connect(self.add)
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(self.remove)
        row = QHBoxLayout()
        row.addWidget(self.field, 1)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        self.hide_ignored = QCheckBox("Leave ignored items out of the map")
        self.hide_ignored.setChecked(settings.hide_ignored)
        kept = store.history_size()
        self.keep_earlier = QCheckBox(
            "Keep earlier scans, to compare with later"
            + (f" (they use {fmt_size(kept)} now)" if kept else "")
        )
        self.keep_earlier.setToolTip(
            f"Keeps the {store.KEEP_RECENT} most recent earlier scans of each disk or folder, and "
            f"the first of each month for {store.KEEP_MONTHS} months. Turning this off deletes "
            "the ones kept so far."
        )
        self.keep_earlier.setChecked(settings.keep_earlier_scans)
        self.update_checks = QCheckBox("Check for updates once a day")
        self.update_checks.setToolTip(
            "Asks GitHub for the latest version number. Nothing about you or your files is sent."
        )
        self.update_checks.setChecked(settings.update_checks == "on")
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box = QVBoxLayout(self)
        box.addWidget(explain)
        box.addWidget(self.entries, 1)
        box.addLayout(row)
        box.addWidget(self.hide_ignored)
        box.addWidget(self.keep_earlier)
        box.addWidget(self.update_checks)
        box.addWidget(buttons)
        self._update()

    def add(self) -> None:
        """Add what's typed to the list."""
        text = self.field.text().strip()
        if text and text not in self.ignore_list():
            self.entries.addItem(text)
        self.field.clear()
        self._update()

    def remove(self) -> None:
        """Remove the selected entry."""
        for item in self.entries.selectedItems():
            self.entries.takeItem(self.entries.row(item))
        self._update()

    def ignore_list(self) -> list[str]:
        """Return the entries as they stand."""
        return [self.entries.item(i).text() for i in range(self.entries.count())]

    def result_settings(self) -> Settings:
        """Return the settings as edited."""
        checks = "on" if self.update_checks.isChecked() else "off"
        if checks == "off" and self._settings.update_checks == "ask":
            checks = "ask"  # left alone: the home page still asks
        return replace(
            self._settings,
            ignore=self.ignore_list(),
            hide_ignored=self.hide_ignored.isChecked(),
            keep_earlier_scans=self.keep_earlier.isChecked(),
            update_checks=checks,
        )

    def _update(self) -> None:
        self.add_button.setEnabled(bool(self.field.text().strip()))
        self.remove_button.setEnabled(bool(self.entries.selectedItems()))
