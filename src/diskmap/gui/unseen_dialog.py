"""The Not Scanned panel: how much of a volume the scan couldn't see, and why."""

from __future__ import annotations

import errno
import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..scan import access, unseen
from ..scan.unseen import Unseen
from ..units import fmt_count, fmt_size
from .items import snapshots_text


def summary_html(u: Unseen, name: str) -> str:
    """Explain ``u`` in a few sentences and a list of causes."""
    causes = []
    privacy, owner = u.blocked, u.locked
    if u.open_deleted:
        apps = ", ".join(f"{html.escape(o.app)} ({fmt_size(o.size)})" for o in u.open_deleted[:5])
        more = len(u.open_deleted) - 5
        if more > 0:
            apps += f" and {fmt_count(more, 'other app')}"
        files = sum(o.files for o in u.open_deleted)
        causes.append(
            f"<b>{fmt_size(u.open_deleted_size)} in {fmt_count(files, 'deleted file')} that apps "
            f"still have open.</b> The space comes back when they close them, at the latest when "
            f"they quit: {apps}. Only your own apps are counted."
        )
    if u.denied:
        parts = []
        if privacy:
            parts.append(f"{privacy:,} blocked by macOS privacy protection")
        if owner:
            parts.append(f"{owner:,} readable only by their owner or an administrator")
        causes.append(
            f"<b>{fmt_count(len(u.denied), 'folder')} DiskMap couldn't read</b> "
            f"({'; '.join(parts)}). They're listed below, by what they're for."
        )
    if u.snapshots:
        causes.append(
            f"<b>{html.escape(snapshots_text(u))}.</b> They keep earlier "
            "versions of changed and deleted files. Their sizes can't be seen without "
            "administrator rights."
        )
    if u.purgeable:
        causes.append(
            f"<b>About {fmt_size(u.purgeable)} of purgeable space,</b> which macOS frees when "
            "space runs low: snapshots, caches, and files it can download again. Some of it may "
            "be inside folders the scan did see."
        )
    if u.open_deleted is not None:
        causes.append(
            f"<b>About {fmt_size(u.unmeasured)} that no app can measure:</b> what's inside those "
            "folders and snapshots, deleted files that macOS's own processes have open, and "
            "space the file system uses for itself."
        )
    else:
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
    """Explains the Not Scanned block, and offers the ways to see more and to free space."""

    #: Rescan as an administrator.
    adminRequested = Signal()
    #: Read just the folders only an administrator can, as root.
    lockedRequested = Signal()
    #: Remove local Time Machine snapshots to free their space.
    thinRequested = Signal()

    def __init__(self, u: Unseen, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Not Scanned")
        self.resize(720, 560)
        self.text = QLabel(summary_html(u, name))
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.folders = QTreeWidget()
        self.folders.setHeaderLabels(["Folder that couldn't be read", "Why"])
        self.folders.setUniformRowHeights(True)
        header = self.folders.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        for kind, folders in u.protected_groups():
            group = QTreeWidgetItem([f"{kind} ({len(folders):,})", ""])
            font = group.font(0)
            font.setBold(True)
            group.setFont(0, font)
            for path, err in folders:
                item = QTreeWidgetItem([path, access.why_denied(err)])
                item.setToolTip(0, path)
                group.addChild(item)
            self.folders.addTopLevelItem(group)
        self.folders.expandAll()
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

        self.thin_button = QPushButton("Free Snapshot Space…")
        self.thin_button.setToolTip(
            "Remove the local Time Machine snapshots, as macOS does when space runs low. "
            "Backups on your backup disks aren't touched."
        )
        self.thin_button.clicked.connect(self._thin)
        self.storage_button = QPushButton("Open Storage Settings…")
        self.storage_button.setToolTip(
            "System Settings ▸ General ▸ Storage, where macOS's own tools free space."
        )
        self.storage_button.clicked.connect(unseen.open_storage_settings)
        # Return closes the panel: it must never start one of these by accident.
        for button in (
            self.fda_button,
            self.admin_button,
            self.locked_button,
            self.thin_button,
            self.storage_button,
        ):
            button.setAutoDefault(False)
        close = buttons.button(QDialogButtonBox.StandardButton.Close)
        close.setDefault(True)
        free_row = QHBoxLayout()
        free_row.addWidget(QLabel("Free up space:"))
        if u.snapshots:
            free_row.addWidget(self.thin_button)
        free_row.addWidget(self.storage_button)
        free_row.addStretch(1)

        box = QVBoxLayout(self)
        box.addWidget(self.text)
        box.addWidget(self.folders, 1)
        box.addLayout(free_row)
        box.addWidget(buttons)

    def _admin(self) -> None:
        self.accept()
        self.adminRequested.emit()

    def _locked(self) -> None:
        self.accept()
        self.lockedRequested.emit()

    def _thin(self) -> None:
        self.accept()
        self.thinRequested.emit()
