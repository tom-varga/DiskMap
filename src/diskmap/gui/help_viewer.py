"""In-app viewer for docs/USER_GUIDE.md, shown from the Help menu."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from PySide6.QtGui import QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QDialog, QPushButton, QTextBrowser, QVBoxLayout, QWidget


def find_user_guide() -> Path | None:
    """Locate the bundled or repo-local USER_GUIDE.md.

    A frozen build has it bundled as data alongside the app (see the
    ``datas`` entry in ``packaging/diskmap.spec``); running from source
    finds it relative to this file instead.

    Returns:
        The guide's path, or None if it can't be found either way.
    """
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        candidate = Path(frozen_root) / "docs" / "USER_GUIDE.md"
        if candidate.is_file():
            return candidate

    # src/diskmap/gui/help_viewer.py -> repo root is three parents up.
    repo_candidate = Path(__file__).resolve().parents[3] / "docs" / "USER_GUIDE.md"
    return repo_candidate if repo_candidate.is_file() else None


def _github_slug(heading_text: str) -> str:
    r"""Reproduce GitHub's heading-anchor algorithm closely enough for this doc.

    Lowercase, drop characters outside ``[\\w\\s-]``, then turn each
    remaining space into a hyphen individually (not collapsed) - this is what
    makes "Troubleshooting / FAQ" (the "/" removed, both spaces kept) slug to
    ``troubleshooting--faq``, matching the TOC links as written in the source
    markdown and as GitHub itself would render them.
    """
    slug = re.sub(r"[^\w\s-]", "", heading_text.strip().lower())
    return slug.replace(" ", "-")


def _insert_heading_anchors(browser: QTextBrowser) -> None:
    """Give each heading a ``#slug`` anchor matching the TOC's links.

    Qt's Markdown importer carries a link's ``#slug`` href over verbatim but
    never generates a matching anchor at the heading itself - GitHub-style
    heading anchors are a rendering convention, not part of CommonMark - so
    without this, every table-of-contents entry looks clickable but silently
    goes nowhere.
    """
    doc = browser.document()
    cursor = QTextCursor(doc)
    block = doc.begin()
    while block.isValid():
        if block.blockFormat().headingLevel() > 0:
            slug = _github_slug(block.text())
            anchor_format = QTextCharFormat()
            anchor_format.setAnchor(True)
            anchor_format.setAnchorNames([slug])
            cursor.setPosition(block.position())
            # A zero-width space rather than insertHtml("<a name>..."): Qt's
            # HTML-insertion path silently drops a content-less anchor tag,
            # while setting anchor metadata on a real character is what
            # scrollToAnchor actually searches the document for.
            cursor.insertText("​", anchor_format)
        block = block.next()


class HelpDialog(QDialog):
    """Renders USER_GUIDE.md as rich text - Qt's built-in markdown support, no extra dependency."""

    def __init__(self, markdown_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("DiskMap Help")
        self.resize(760, 640)

        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        self.browser.setMarkdown(markdown_text)
        _insert_heading_anchors(self.browser)

        btn_close = QPushButton("Close")
        btn_close.setDefault(True)
        btn_close.clicked.connect(self.close)

        layout = QVBoxLayout(self)
        layout.addWidget(self.browser)
        layout.addWidget(btn_close)


def show_user_guide(parent: QWidget | None = None) -> HelpDialog:
    """Open the User Guide in a window, or explain why it couldn't be found.

    The window isn't modal, so the guide can stay open beside the map. Keep the returned dialog
    referenced for as long as it should stay open.
    """
    path = find_user_guide()
    if path is None:
        text = (
            "# User Guide not found\n\n"
            "Couldn't locate `docs/USER_GUIDE.md`. "
            "It's available online in the project's repository."
        )
    else:
        text = path.read_text()
    dialog = HelpDialog(text, parent)
    dialog.show()
    return dialog
