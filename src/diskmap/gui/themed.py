"""Style sheets that follow the Mac between light and dark mode.

Qt reads the ``palette(...)`` colors in a style sheet once, when the sheet is set. When macOS
switches to dark mode, text follows the new palette but a background from a style sheet keeps
its light color, so white text ends up on a nearly white card. :func:`set_sheet` sets the sheet
again whenever the palette changes.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QWidget

_CHANGES = (QEvent.Type.ApplicationPaletteChange, QEvent.Type.ThemeChange)


class _Resheet(QObject):
    """Sets its widget's style sheet again after a palette or theme change."""

    def __init__(self, widget: QWidget, sheet: str) -> None:
        super().__init__(widget)
        self._sheet = sheet

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's name)
        if event.type() in _CHANGES and isinstance(watched, QWidget):
            watched.setStyleSheet("")
            watched.setStyleSheet(self._sheet)
        return False


def set_sheet(widget: QWidget, sheet: str) -> None:
    """Give ``widget`` the style sheet ``sheet``, and keep its colors right in dark mode."""
    widget.setStyleSheet(sheet)
    widget.installEventFilter(_Resheet(widget, sheet))
