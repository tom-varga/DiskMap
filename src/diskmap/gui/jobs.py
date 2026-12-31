"""Background job runner that keeps scans and saved-scan loading off the GUI thread."""

from __future__ import annotations

import gc
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

log = logging.getLogger("diskmap.gui.jobs")

STATUS_OK = 0
STATUS_ERROR = 1
STATUS_CANCELLED = 2


class JobCancelled(Exception):
    """Raised inside a job body when the user cancels the job."""


class CancelToken:
    """Cancellation flag shared by the GUI thread and a running job."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[], None]] = []

    def cancel(self) -> None:
        """Request cancellation; the job stops at its next ``check_cancel()``."""
        with self._lock:
            self._event.set()
            callbacks, self._callbacks = self._callbacks, []
        for callback in callbacks:
            callback()

    def on_cancel(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` on cancellation, or now if it was already requested."""
        with self._lock:
            if not self._event.is_set():
                self._callbacks.append(callback)
                return
        callback()

    @property
    def cancelled(self) -> bool:
        """True once cancellation has been requested."""
        return self._event.is_set()


class JobContext:
    """Handed to a job body so it can report progress and honor cancellation."""

    def __init__(self, job_id: str, token: CancelToken, signals: _JobSignals) -> None:
        self.job_id = job_id
        self._token = token
        self._signals = signals

    def progress(self, done: int, total: int, message: str = "") -> None:
        """Report progress to the GUI. A ``total`` of 0 shows a busy indicator."""
        self._signals.progress.emit(self.job_id, done, total, message)

    @property
    def cancelled(self) -> bool:
        """True once the user asked to cancel; for jobs that stop cleanly on their own."""
        return self._token.cancelled

    def on_cancel(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` when the job is cancelled, to stop work with a ``cancel()`` of its own.

        It's called on the GUI thread, or here and now if the job is already cancelled.
        """
        self._token.on_cancel(callback)

    def check_cancel(self) -> None:
        """Stop the job here if cancellation was requested.

        Raises:
            JobCancelled: If the user cancelled the job.
        """
        if self._token.cancelled:
            raise JobCancelled

    def log(self, message: str) -> None:
        """Write a line to the log panel."""
        log.info(message)


class _JobSignals(QObject):
    started = Signal(str, str)
    progress = Signal(str, int, int, str)
    result = Signal(str, object)
    finished = Signal(str, int, int)


class _Job(QRunnable):
    def __init__(
        self,
        job_id: str,
        label: str,
        fn: Callable[..., Any],
        args: tuple,
        token: CancelToken,
        signals: _JobSignals,
        owner: JobRunner,
    ) -> None:
        super().__init__()
        self._job_id = job_id
        self._label = label
        self._fn = fn
        self._args = args
        self._token = token
        self._signals = signals
        self._owner = owner

    def run(self) -> None:
        started = time.monotonic()
        self._signals.started.emit(self._job_id, self._label)
        ctx = JobContext(self._job_id, self._token, self._signals)
        status = STATUS_OK
        try:
            payload = self._fn(ctx, *self._args)
            self._signals.result.emit(self._job_id, payload)
        except JobCancelled:
            status = STATUS_CANCELLED
            log.info("job %s cancelled", self._job_id)
        except Exception as e:  # noqa: BLE001 - must not let a worker thread die silently
            status = STATUS_ERROR
            self._owner.last_error = e
            log.error("job %s failed: %s", self._job_id, e, exc_info=True)
        finally:
            elapsed = int((time.monotonic() - started) * 1000)
            self._signals.finished.emit(self._job_id, status, elapsed)


class JobRunner(QObject):
    """Single-slot background job runner.

    One job at a time keeps two scans from racing each other to replace the map.
    """

    started = Signal(str, str)
    progress = Signal(str, int, int, str)
    result = Signal(str, object)
    finished = Signal(str, int, int)
    rejected = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._busy = False
        self._gc_was_enabled = True
        self._token: CancelToken | None = None
        self.last_error: Exception | None = None

        self._signals = _JobSignals(self)
        self._signals.started.connect(self.started)
        self._signals.progress.connect(self.progress)
        self._signals.result.connect(self.result)
        # Not busy until ``finished`` reaches this thread, after ``result`` has been handled.
        # Clearing it on the worker thread left a moment when the runner looked idle while the
        # result was still on its way, and anything that waited for idle saw the old state.
        self._signals.finished.connect(self._job_finished)

    def is_running(self) -> bool:
        """Return True while a job is running."""
        return self._busy

    def start(self, job_id: str, label: str, fn: Callable[..., Any], *args: Any) -> bool:
        """Run ``fn(ctx, *args)`` on the worker thread.

        Args:
            job_id: Identifies the job in every signal this runner emits.
            label: Human-readable description, logged when the job starts.

        Returns:
            False, after emitting ``rejected``, if another job is already running.
        """
        if self._busy:
            self.rejected.emit(f"Busy - {job_id} cannot start while another job is running.")
            return False
        self._busy = True
        # Python's garbage collector runs on whichever thread happens to allocate. On the worker
        # thread it can inspect a Qt object the GUI thread is deleting at that moment (a closed
        # dialog), which crashes shiboken. So it waits until the job ends, on this thread. A scan
        # makes millions of objects, so it also stops the collector going over them again and again.
        self._gc_was_enabled = gc.isenabled()
        gc.disable()
        self.last_error = None
        self._token = CancelToken()
        self._pool.start(_Job(job_id, label, fn, args, self._token, self._signals, self))
        return True

    def cancel(self) -> None:
        """Ask the running job to stop. Does nothing if no job is running."""
        if self._token is not None:
            self._token.cancel()

    def _job_finished(self, job_id: str, status: int, elapsed_ms: int) -> None:
        self._busy = False
        if self._gc_was_enabled:
            gc.enable()
        self.finished.emit(job_id, status, elapsed_ms)

    def wait_for_done(self, msecs: int = 30_000) -> bool:
        """Block until the running job finishes, for at most ``msecs``."""
        return self._pool.waitForDone(msecs)
