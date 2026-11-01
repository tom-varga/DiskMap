"""The search field above the map, and running a search without freezing the window.

A search starts :data:`PAUSE_MS` after typing stops. It then runs a slice at a time on the GUI
thread (about :data:`SLICE_MS` each), so typing and drawing carry on, and the tree is never read
from two threads at once.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QElapsedTimer, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QLineEdit, QWidget

from ..layout.search import Matches, Search
from ..scan.tree import Dir, Tree

PAUSE_MS = 250

#: Where to look: the whole scan, the folder shown and everything in it, or only directly in it.
EVERYWHERE, BELOW, HERE = "everywhere", "below", "here"
SLICE_MS = 12


class SearchField(QLineEdit):
    """A search box whose Escape clears it."""

    escapePressed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText("Search names (⌘F)")
        self.setClearButtonEnabled(True)
        self.setMinimumWidth(110)  # narrower in a narrow window
        self.setMaximumWidth(220)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Escape clears the search."""
        if event.key() == Qt.Key.Key_Escape:
            self.clear()
            self.escapePressed.emit()
        else:
            super().keyPressEvent(event)


class Finder(QObject):
    """Runs the search typed in a :class:`SearchField` over a tree."""

    #: The search finished (a Matches), or was cleared (None).
    finished = Signal(object)
    #: A search started (the query).
    started = Signal(str)

    def __init__(self, field: SearchField, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.field = field
        self.tree: Tree | None = None
        self.logical = False
        self.matches: Matches | None = None
        #: Where to look (EVERYWHERE, BELOW or HERE), and for the last two, the folder: the one
        #: shown when the search was typed, kept by path so it's found again after a change.
        self.mode = BELOW
        self.scope_path: str | None = None
        #: Returns the folder the map shows; the window sets it.
        self.current_folder: Callable[[], Dir | None] = lambda: None
        self._search: Search | None = None
        self._pause = QTimer(self, singleShot=True, interval=PAUSE_MS)
        self._pause.timeout.connect(self.restart)
        self._slice = QTimer(self, interval=0)
        self._slice.timeout.connect(self._step)
        field.textChanged.connect(self._typed)

    @property
    def query(self) -> str:
        """Return what's being searched for, without surrounding spaces."""
        return self.field.text().strip()

    @property
    def busy(self) -> bool:
        """Return True while a search is running or about to start."""
        return self._search is not None or self._pause.isActive()

    def set_tree(self, tree: Tree | None, logical: bool = False) -> None:
        """Search ``tree`` from now on, searching it again straight away if there's a query."""
        self.tree, self.logical = tree, logical
        self.restart()

    def set_mode(self, mode: str) -> None:
        """Look everywhere, in the folder shown and below, or only directly in it; search again."""
        self.mode = mode
        self._take_scope()
        self.restart()

    def _take_scope(self) -> None:
        folder = self.current_folder() if self.mode != EVERYWHERE else None
        self.scope_path = folder.path() if folder is not None else None

    def _typed(self, text: str) -> None:
        if text.strip():
            self._take_scope()
            self._pause.start()
        else:
            self.restart()  # cleared: at once

    def restart(self) -> None:
        """Start the search over, for the current query and tree."""
        self._pause.stop()
        self._slice.stop()
        self._search = None
        if not self.query or self.tree is None:
            if self.matches is not None or not self.query:
                self.matches = None
                self.finished.emit(None)
            return
        top = self.tree.find(self.scope_path) if self.scope_path else None
        if self.scope_path and top is None:
            top = self.tree.root  # the folder is gone: look everywhere
        self._search = Search(self.tree, self.query, self.logical, top, self.mode != HERE)
        self.started.emit(self.query)
        self._slice.start()

    def finish_now(self) -> Matches | None:
        """Finish any search that's waiting or running, and return what it found."""
        if self._pause.isActive():
            self.restart()
        if self._search is not None:
            self._search.run()
            self._done()
        return self.matches

    def _step(self) -> None:
        search = self._search
        if search is None:
            self._slice.stop()
            return
        clock = QElapsedTimer()
        clock.start()
        while not search.step(2000):
            if clock.elapsed() >= SLICE_MS:
                return
        self._done()

    def _done(self) -> None:
        self._slice.stop()
        if self._search is not None:
            self.matches = self._search.matches
            self._search = None
            self.finished.emit(self.matches)
