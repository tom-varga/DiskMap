"""Quitting properly on Ctrl-C, ``kill`` and a closed terminal.

Python runs a signal's handler only when it next runs some Python, and an idle Qt event loop runs
none: Ctrl-C did nothing until the mouse moved, then raised KeyboardInterrupt inside whichever
slot ran next. So the handlers here do nothing themselves. Python also writes each signal's number
to a socket (``signal.set_wakeup_fd``), and Qt watches that, which wakes the event loop without a
timer and quits from the loop itself, never from the middle of other work.
"""

from __future__ import annotations

import logging
import signal
import socket

from PySide6.QtCore import QCoreApplication, QObject, QSocketNotifier

log = logging.getLogger("diskmap.gui")

#: Ctrl-C, ``kill``, and the terminal closing.
QUIT_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class QuitSignals(QObject):
    """Ends the event loop, with exit code 0, when one of ``QUIT_SIGNALS`` arrives.

    Signals that arrive before the event loop starts end it as soon as it does. Repeats are
    ignored: ``uv run`` can pass on a signal the app was also sent itself.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._read, self._write = socket.socketpair()
        self._read.setblocking(False)
        self._write.setblocking(False)
        self._quitting = False
        self._notifier = QSocketNotifier(self._read.fileno(), QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._arrived)
        signal.set_wakeup_fd(self._write.fileno(), warn_on_full_buffer=False)
        for sig in QUIT_SIGNALS:
            # One that's already ignored stays ignored: that's how `nohup` works.
            if signal.getsignal(sig) != signal.SIG_IGN:
                signal.signal(sig, lambda *_: None)

    def ignore(self) -> None:
        """Ignore the signals from now on, as the app is ending.

        Python's own shutdown would otherwise put back their usual effect, and a repeat arriving
        then would change the exit code.
        """
        for sig in QUIT_SIGNALS:
            signal.signal(sig, signal.SIG_IGN)

    def _arrived(self) -> None:
        numbers = self._read.recv(64)
        if self._quitting:
            return
        self._quitting = True
        log.info("quitting: %s", signal.Signals(numbers[0]).name)
        # exit() rather than quit(): it also ends the loop of an open dialog, which then counts
        # as cancelled, where quit() asks the windows to close and a dialog can refuse.
        QCoreApplication.exit(0)
