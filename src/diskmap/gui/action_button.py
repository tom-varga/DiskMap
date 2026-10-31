"""A push button that stands for a menu action.

``QToolButton.setDefaultAction`` ties a button to an action, but on macOS a tool button is drawn
as a plain rectangle. :class:`ActionButton` gives the same tie to a ``QPushButton``, which macOS
draws as its own rounded button: clicking triggers the action, and the button keeps the action's
label (its ``iconText``), tooltip, enabled state and, for an on/off action, its checked state.
"""

from __future__ import annotations

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QPushButton, QWidget


class ActionButton(QPushButton):
    """A native push button for a ``QAction``, set with :meth:`setDefaultAction`."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._action: QAction | None = None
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

    def _clicked(self) -> None:
        if self._action is not None:
            self._action.trigger()
            self._sync()  # a checkable button flips itself on click: match the action again

    def _sync(self) -> None:
        a = self._action
        if a is None:
            return
        # iconText is the action's text without "…" and "&", or a shorter label set for buttons.
        self.setText(a.iconText())
        self.setToolTip(a.toolTip())
        self.setEnabled(a.isEnabled())
        self.setCheckable(a.isCheckable())
        if a.isCheckable():
            self.setChecked(a.isChecked())
