"""The bar above the map that says it's showing what changed, and stops that."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from ..layout import changes
from . import colours
from .elided_label import ElidedLabel

#: The same in light and dark mode, so it always stands out from the buttons above it.
_SHEET = """
#compareBar { background: #ffe7a8; border-bottom: 1px solid #d9b75c; }
#compareBar QLabel { color: #33280a; }
#compareBar QPushButton {
    color: #33280a; background: #fffaf0; border: 1px solid #b8963c; border-radius: 6px;
    padding: 3px 12px; font-weight: 600;
}
#compareBar QPushButton:hover { background: #ffffff; border-color: #7d641f; }
#compareBar QPushButton:pressed { background: #f3dfa6; }
"""

_LEGEND = ((changes.GREW, "grew"), (changes.SHRANK, "shrank"), (changes.NEW, "new"))


class CompareBar(QFrame):
    """What the scan is compared with, what the colors mean, and Stop Comparing."""

    stopRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("compareBar")
        self.setStyleSheet(_SHEET)
        self.text = ElidedLabel()
        self.legend = QLabel(
            "&nbsp;&nbsp; ".join(
                f'<span style="color:{colours.CHANGE_BASES[how].name()}">■</span> {name}'
                for how, name in _LEGEND
            )
        )
        self.stop_button = QPushButton("Stop Comparing")
        self.stop_button.setToolTip("Go back to the map's usual colors")
        self.stop_button.clicked.connect(self.stopRequested)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 5, 10, 5)
        row.setSpacing(14)
        row.addWidget(self.text, 1)
        row.addWidget(self.legend)
        row.addWidget(self.stop_button)
        self.hide()
