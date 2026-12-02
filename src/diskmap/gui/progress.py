"""The page shown while a scan runs: counts so far, the folder being read, and Cancel."""

from __future__ import annotations

from PySide6.QtCore import QElapsedTimer, Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QLabel,
    QProgressBar,
    QPushButton,
    QStyle,
    QStyleFactory,
    QVBoxLayout,
    QWidget,
)

from ..units import fmt_count, fmt_size


class ProgressPage(QWidget):
    """Shows a scan's progress."""

    cancelRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.title = QLabel()
        font = self.title.font()
        font.setPointSizeF(font.pointSizeF() + 6)
        font.setBold(True)
        self.title.setFont(font)
        self.bar = QProgressBar()
        # The Mac style's busy bar never stops animating once it has started, even hidden or
        # deleted: an idle window kept using 5-10% of the CPU. Fusion's stops when it's hidden.
        self._bar_style: QStyle | None = QStyleFactory.create("Fusion")
        if self._bar_style is not None:
            self.bar.setStyle(self._bar_style)
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(460)
        self.counts = QLabel()
        self.note = QLabel()
        self.note.setStyleSheet("color: gray")
        self.current = QLabel()
        self.current.setStyleSheet("color: gray")
        self.current.setFixedWidth(560)
        self.current.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cancel = QPushButton("Stop")
        self.cancel.clicked.connect(self.cancelRequested)
        self._total: int | None = None
        self._clock = QElapsedTimer()
        self._path = ""
        box = QVBoxLayout(self)
        box.addStretch(2)
        for w in (self.title, self.bar, self.counts, self.current, self.note, self.cancel):
            box.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
            box.addSpacing(6)
        box.addStretch(3)

    def start(self, title: str, total: int | None, can_cancel: bool, note: str = "") -> None:
        """Begin showing a new job.

        Args:
            total: bytes expected, when known (a whole volume), for a bar that fills up.
                Otherwise the bar just shows activity.
        """
        self.title.setText(title)
        self._total = total if total and total > 0 else None
        self.bar.setRange(0, 1000 if self._total else 0)
        self.bar.setValue(0)
        self.counts.setText("")
        self.current.setText("")
        self._path = ""
        self.set_note(note)
        self.cancel.setVisible(can_cancel)
        self.cancel.setEnabled(True)
        self._clock.start()

    def show_counts(self, files: int, dirs: int, nbytes: int, current: str) -> None:
        """Show how far the scan has got."""
        seconds = self._clock.elapsed() // 1000
        self.counts.setText(
            f"{fmt_count(files, 'file')} in {fmt_count(dirs, 'folder')}  ·  {fmt_size(nbytes)}"
            f"  ·  {seconds} s"
        )
        if self._total:
            self.bar.setValue(min(1000, round(nbytes * 1000 / self._total)))
        self._path = current
        self._elide()

    def show_stage(self, stage: str, done: int, total: int, current: str, by_bytes: bool) -> None:
        """Show a stage of work that isn't a scan, such as finding duplicates, and how far it got."""
        seconds = self._clock.elapsed() // 1000
        amount = f"{fmt_size(done)} of {fmt_size(total)}" if by_bytes else f"{done:,} of {total:,}"
        self.counts.setText(f"{stage}  ·  {amount}  ·  {seconds} s" if total else stage)
        self.bar.setRange(0, 1000 if total else 0)
        if total:
            self.bar.setValue(min(1000, round(done * 1000 / total)))
        self._path = current
        self._elide()

    def set_note(self, text: str) -> None:
        """Show ``text`` under the counts, or nothing if it's empty."""
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def stopping(self) -> None:
        """Show that Stop was pressed."""
        self.cancel.setEnabled(False)
        self.set_note("Stopping…")

    def _elide(self) -> None:
        fm = self.current.fontMetrics()
        self.current.setText(
            fm.elidedText(self._path, Qt.TextElideMode.ElideMiddle, self.current.width() - 8)
        )

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Keep the folder name fitted to the width."""
        super().resizeEvent(event)
        self._elide()
