"""A one-line label that shortens its text with "…" rather than making the window wider.

A plain ``QLabel`` asks for room for its whole text, so a long status line set the window's
minimum width. This one asks for almost none, and draws as much of its text as fits.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter, QPaintEvent, QResizeEvent
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget


class ElidedLabel(QLabel):
    """A label for plain text that ends in "…" when it doesn't fit (the tooltip has it all)."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self) -> QSize:
        """Ask for room for a few characters, not the whole text."""
        return QSize(
            self.fontMetrics().horizontalAdvance("M…") * 3, super().minimumSizeHint().height()
        )

    def setText(self, text: str) -> None:
        """Show ``text``, with all of it in the tooltip when it's cut short."""
        super().setText(text)
        self._update_tooltip()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Keep the tooltip right for the new width."""
        super().resizeEvent(event)
        self._update_tooltip()

    def _update_tooltip(self) -> None:
        fits = self.fontMetrics().horizontalAdvance(self.text()) <= self.contentsRect().width()
        self.setToolTip("" if fits else self.text())

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the text, cut short with "…" at the end if it's too long."""
        p = QPainter(self)
        r = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, r.width())
        p.setPen(self.palette().windowText().color())
        p.drawText(r, int(self.alignment()) | Qt.AlignmentFlag.AlignVCenter, text)
