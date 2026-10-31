"""The Not Scanned panel: how much of a volume the scan couldn't see, and why."""

from __future__ import annotations

import errno
import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..scan import access
from ..scan.unseen import Unseen
from ..units import fmt_count, fmt_size


def summary_html(u: Unseen, name: str) -> str:
    """Explain ``u`` in a few sentences and a list of causes."""
    causes = []
    privacy = sum(1 for _, err in u.denied if access.why_denied(err).startswith("blocked"))
    owner = len(u.denied) - privacy
    if u.denied:
        parts = []
        if privacy:
            parts.append(f"{privacy:,} blocked by macOS privacy protection")
        if owner:
            parts.append(f"{owner:,} readable only by their owner or an administrator")
        causes.append(
            f"<b>{fmt_count(len(u.denied), 'folder')} DiskMap couldn't read</b> "
            f"({'; '.join(parts)}). They're listed below."
        )
    if u.snapshots:
        causes.append(
            f"<b>{fmt_count(u.snapshots, 'local Time Machine snapshot')}.</b> They keep earlier "
            "versions of changed and deleted files. Their sizes can't be seen without "
            "administrator rights."
        )
    if u.purgeable:
        causes.append(
            f"<b>About {fmt_size(u.purgeable)} of purgeable space,</b> which macOS frees when "
            "space runs low: snapshots, caches, and files it can download again. Some of it may "
            "be inside folders the scan did see."
        )
    causes.append(
        "Space the file system uses for itself, and files macOS doesn't list in any folder, "
        "such as parts of other users' data."
    )
    items = "".join(f"<li>{c}</li>" for c in causes)
    return (
        f"<p>The {html.escape(name)} volume uses <b>{fmt_size(u.volume.used)}</b>. This scan "
        f"found {fmt_size(u.found)}, so <b>{fmt_size(u.unseen)}</b> wasn't seen. It can include:"
        f"</p><ul>{items}</ul>"
    )


class UnseenDialog(QDialog):
    """Explains the Not Scanned block, and offers the ways to see more."""

    #: Rescan as an administrator.
    adminRequested = Signal()
    #: Read just the folders only an administrator can, as root.
    lockedRequested = Signal()

    def __init__(self, u: Unseen, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Not Scanned")
        self.resize(720, 560)
        self.text = QLabel(summary_html(u, name))
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.folders = QTreeWidget()
        self.folders.setHeaderLabels(["Folder that couldn't be read", "Why"])
        self.folders.setRootIsDecorated(False)
        self.folders.setUniformRowHeights(True)
        header = self.folders.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        for path, err in u.denied:
            item = QTreeWidgetItem([path, access.why_denied(err)])
            item.setToolTip(0, path)
            self.folders.addTopLevelItem(item)
        self.folders.setVisible(bool(u.denied))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        self.fda_button = QPushButton("Turn On Full Disk Access…")
        self.fda_button.clicked.connect(access.open_full_disk_access_settings)
        self.admin_button = QPushButton("Rescan as Administrator…")
        self.admin_button.clicked.connect(self._admin)
        locked = sum(1 for _, err in u.denied if err == errno.EACCES)
        self.locked_button = QPushButton(
            f"Scan {fmt_count(locked, 'Locked Folder')} as Administrator…"
        )
        self.locked_button.setToolTip(
            "Read just these folders as root and add them to the map, without scanning "
            "everything again."
        )
        self.locked_button.clicked.connect(self._locked)
        role = QDialogButtonBox.ButtonRole.ActionRole
        if access.full_disk_access() is False:
            buttons.addButton(self.fda_button, role)
        if locked:
            buttons.addButton(self.locked_button, role)
        buttons.addButton(self.admin_button, role)

        box = QVBoxLayout(self)
        box.addWidget(self.text)
        box.addWidget(self.folders, 1)
        box.addWidget(buttons)

    def _admin(self) -> None:
        self.accept()
        self.adminRequested.emit()

    def _locked(self) -> None:
        self.accept()
        self.lockedRequested.emit()
