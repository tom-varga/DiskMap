"""A push button that stands for a menu action.

``QToolButton.setDefaultAction`` ties a button to an action, but on macOS a tool button is drawn
as a plain rectangle. :class:`ActionButton` gives the same tie to a ``QPushButton``, which macOS
draws as its own rounded button: clicking triggers the action, and the button keeps the action's
label (its ``iconText``), tooltip, enabled state and, for an on/off action, its checked state.

In a narrow window the bar puts its buttons in compact mode, where each shows its action's short
label (the action's ``SHORT`` property), if it has one.
"""

from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QPushButton, QWidget

#: The name of an action's property holding its short label, for compact buttons.
SHORT = "shortText"


def set_short_text(action: QAction, text: str) -> None:
    """Give ``action`` a short label for compact buttons."""
    action.setProperty(SHORT, text)


class ActionButton(QPushButton):
    """A native push button for a ``QAction``, set with :meth:`setDefaultAction`."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._action: QAction | None = None
        self._compact = False
        self.clicked.connect(self._clicked)

    def setDefaultAction(self, action: QAction) -> None:
        """Stand for ``action`` from now on (named as on ``QToolButton``)."""
        if self._action is not None:
            self._action.changed.disconnect(self._sync)
        self._action = action
        action.changed.connect(self._sync)
        self._sync()

    def defaultAction(self) -> QAction | None:
        """Return the action this button stands for."""
        return self._action

    def set_compact(self, compact: bool) -> None:
        """Show the action's short label (``compact``) or its full one."""
        if compact != self._compact:
            self._compact = compact
            self._sync()

    def full_width(self) -> int:
        """Return how wide the button is with its full label."""
        return self._width_for(self._action.iconText() if self._action else self.text())

    def compact_width(self) -> int:
        """Return how wide the button is with its short label (its full one, if it has none)."""
        short = self._action.property(SHORT) if self._action else None
        return self._width_for(short) if isinstance(short, str) and short else self.full_width()

    def _width_for(self, text: str) -> int:
        """Return the button's width with ``text`` on it, measured by the style itself."""
        if self.minimumWidth() == self.maximumWidth():
            return self.minimumWidth()  # a fixed width, such as the ‹ › buttons
        shown = self.text()
        if text == shown:
            return self.sizeHint().width()
        # Measured rather than worked out: macOS pads its buttons more than the text needs. The
        # label is put back before anything is drawn.
        self.setText(text)
        width = self.sizeHint().width()
        self.setText(shown)
        return width

    def _clicked(self) -> None:
        if self._action is not None:
            self._action.trigger()
            self._sync()  # a checkable button flips itself on click: match the action again

    def _sync(self) -> None:
        a = self._action
        if a is None:
            return
        # iconText is the action's text without "…" and "&", or a shorter label set for buttons.
        short = a.property(SHORT)
        self.setText(short if self._compact and isinstance(short, str) and short else a.iconText())
        self.setToolTip(a.toolTip())
        self.setEnabled(a.isEnabled())
        self.setCheckable(a.isCheckable())
        if a.isCheckable():
            self.setChecked(a.isChecked())
