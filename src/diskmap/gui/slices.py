"""Running long work on the GUI thread a slice at a time, so the window never freezes.

The work is a ``step()`` that does a little and returns True once everything is done. Running it
on the GUI thread, rather than a worker thread, means the tree is never read from two threads at
once while the user trashes or rescans part of it.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QElapsedTimer, QObject, QTimer

#: How long each slice may run, in milliseconds.
SLICE_MS = 12


class Sliced(QObject):
    """Runs one ``step`` function in slices until it says it's done, then calls ``done``."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._step: Callable[[], bool] | None = None
        self._done: Callable[[], None] | None = None
        self._timer = QTimer(self, interval=0)
        self._timer.timeout.connect(self._slice)

    @property
    def running(self) -> bool:
        """Return True while work is under way."""
        return self._step is not None

    def start(self, step: Callable[[], bool], done: Callable[[], None]) -> None:
        """Run ``step`` until it returns True, then call ``done``. Replaces any work under way."""
        self._step, self._done = step, done
        self._timer.start()

    def cancel(self) -> None:
        """Drop the work under way, without calling its ``done``."""
        self._timer.stop()
        self._step = self._done = None

    def finish(self) -> None:
        """Do all the remaining work now."""
        while self._step is not None:
            self._slice(budget_ms=None)

    def _slice(self, budget_ms: int | None = SLICE_MS) -> None:
        step = self._step
        if step is None:
            self._timer.stop()
            return
        clock = QElapsedTimer()
        clock.start()
        while not step():
            if budget_ms is not None and clock.elapsed() >= budget_ms:
                return
        done = self._done
        self.cancel()
        if done is not None:
            done()
