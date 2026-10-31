"""The map: a scanned folder drawn as nested blocks."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
)
from PySide6.QtWidgets import QWidget

from ..layout import treemap as tm
from ..scan.tree import Dir, Tree
from ..units import fmt_count, fmt_size
from . import colours

STYLE = tm.Style(header=15.0, pad=2.0, min_side=4.0)
_FOLD = 7.0  # size of a file tile's folded corner


class MapView(QWidget):
    """Draws one folder of a scanned tree, and everything in it, as a treemap.

    The drawing is cached in a pixmap and redone only when the folder, the size or the tree
    changes.
    """

    #: The folder being shown changed.
    topChanged = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(QSize(200, 150))
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.tree: Tree | None = None
        self.top: Dir | None = None
        self.logical = False
        self.root_box: tm.Box | None = None
        #: Shown for the tree's root in place of its path, such as "Macintosh HD" for /.
        self.root_label = ""
        self._groups: dict[Dir, int] = {}
        self._pixmap: QPixmap | None = None
        self._message = ""
        self._font = QFont(self.font())
        self._font.setPointSizeF(10.5)
        self._small_font = QFont(self._font)
        self._small_font.setPointSizeF(9.5)
        # Resizing redraws once the size settles, not on every step of the drag.
        self._relayout = QTimer(self, singleShot=True, interval=60)
        self._relayout.timeout.connect(self._invalidate)

    def set_tree(self, tree: Tree | None, top: Dir | None = None) -> None:
        """Show ``tree``, starting at folder ``top`` (default: its root)."""
        self.tree = tree
        self._groups = tm.top_level_groups(tree.root, self.logical) if tree else {}
        self.top = top or (tree.root if tree else None)
        self._invalidate()
        self.topChanged.emit(self.top)

    def set_top(self, d: Dir) -> None:
        """Show folder ``d`` of the current tree."""
        self.top = d
        self._invalidate()
        self.topChanged.emit(d)

    def set_message(self, text: str) -> None:
        """Show ``text`` in place of the map, such as a scan's progress. Empty shows the map."""
        if text != self._message:
            self._message = text
            self.update()

    def _invalidate(self) -> None:
        self._pixmap = None
        self.root_box = None
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Redo the layout once the size stops changing."""
        super().resizeEvent(event)
        self._relayout.start()

    def ensure_layout(self) -> tm.Box | None:
        """Lay out the current folder for the current size, if it isn't already."""
        if self.root_box is None and self.top is not None:
            self.root_box = tm.layout(
                self.top,
                0,
                0,
                self.width(),
                self.height(),
                style=STYLE,
                logical=self.logical,
                groups=self._groups,
            )
            if self.root_label and self.tree is not None and self.top is self.tree.root:
                self.root_box.name = self.root_label
        return self.root_box

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the cached map, drawing it first if needed, or the message."""
        p = QPainter(self)
        if self._message or self.top is None:
            p.fillRect(self.rect(), self.palette().window())
            p.setPen(self.palette().windowText().color())
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._message)
            return
        if self._pixmap is None:
            self._pixmap = self.render_pixmap()
        elif self._pixmap.deviceIndependentSize().toSize() != self.size():
            # Mid-resize: show the old drawing until the size settles and it's redone.
            p.fillRect(self.rect(), colours.FREE)
        p.drawPixmap(0, 0, self._pixmap)

    def render_pixmap(self) -> QPixmap:
        """Draw the map into a pixmap the size of the widget."""
        dpr = self.devicePixelRatioF()
        pm = QPixmap(QSize(max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr))))
        pm.setDevicePixelRatio(dpr)
        pm.fill(colours.FREE)
        box = self.ensure_layout()
        if box is not None:
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            _Painter(p, self._font, self._small_font).paint(box)
            p.end()
        return pm


class _Painter:
    def __init__(self, p: QPainter, font: QFont, small_font: QFont) -> None:
        self.p = p
        self.font = font
        self.small_font = small_font
        self.fm = QFontMetricsF(font)
        self.small_fm = QFontMetricsF(small_font)

    def paint(self, root: tm.Box) -> None:
        for b in root.walk():
            if b.w < 1 or b.h < 1:
                continue
            if b.kind == tm.FOLDER:
                self.folder(b)
            elif b.kind == tm.FILE:
                self.file(b)
            else:
                self.small(b)

    def folder(self, b: tm.Box) -> None:
        p = self.p
        r = QRectF(b.x, b.y, b.w, b.h)
        p.fillRect(r, colours.folder_fill(b.group, b.depth))
        p.setPen(QPen(colours.folder_edge(b.group), 0))
        p.drawRect(r.adjusted(0, 0, -1, -1))
        if b.titled and b.w > 24:
            self.label(
                QRectF(b.x + 4, b.y, b.w - 8, STYLE.header),
                b.name,
                fmt_size(b.size) if b.w > 140 else "",
            )

    def file(self, b: tm.Box) -> None:
        p = self.p
        r = QRectF(b.x + 0.5, b.y + 0.5, b.w - 1, b.h - 1)
        fold = _FOLD if b.w > 3 * _FOLD and b.h > 3 * _FOLD else 0.0
        page = QPolygonF(
            [
                r.topLeft(),
                QPointF(r.right() - fold, r.top()),
                QPointF(r.right(), r.top() + fold),
                r.bottomRight(),
                r.bottomLeft(),
            ]
        )
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0, colours.file_fill(b.group))
        grad.setColorAt(1, colours.file_shade(b.group))
        p.setPen(QPen(colours.file_edge(b.group), 0))
        p.setBrush(QBrush(grad))
        p.drawPolygon(page)
        if fold:
            p.setBrush(colours.file_shade(b.group))
            p.drawPolygon(
                QPolygonF(
                    [
                        QPointF(r.right() - fold, r.top()),
                        QPointF(r.right() - fold, r.top() + fold),
                        QPointF(r.right(), r.top() + fold),
                    ]
                )
            )
        p.setBrush(Qt.BrushStyle.NoBrush)
        if b.w > 46 and b.h > 26:
            self.centred(r, b.name, fmt_size(b.size))

    def small(self, b: tm.Box) -> None:
        p = self.p
        r = QRectF(b.x, b.y, b.w, b.h)
        p.fillRect(r, colours.file_shade(b.group))
        p.fillRect(r, QBrush(colours.file_edge(b.group), Qt.BrushStyle.BDiagPattern))
        if b.w > 70 and b.h > 26:
            self.centred(r, fmt_count(b.index, "small item"), fmt_size(b.size))

    def label(self, r: QRectF, name: str, size: str) -> None:
        p = self.p
        p.setFont(self.font)
        p.setPen(colours.TEXT)
        size_w = self.fm.horizontalAdvance(size) + 8 if size else 0.0
        text = self.fm.elidedText(name, Qt.TextElideMode.ElideMiddle, r.width() - size_w)
        p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        if size and text == name:
            p.setPen(colours.MUTED_TEXT)
            p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, size)

    def centred(self, r: QRectF, name: str, size: str) -> None:
        p = self.p
        inner = r.adjusted(4, 0, -4, 0)
        line = self.small_fm.height()
        mid = r.center().y()
        p.setFont(self.small_font)
        p.setPen(colours.TEXT)
        text = self.small_fm.elidedText(name, Qt.TextElideMode.ElideMiddle, inner.width())
        p.drawText(
            QRectF(inner.left(), mid - line, inner.width(), line),
            Qt.AlignmentFlag.AlignCenter,
            text,
        )
        if self.small_fm.horizontalAdvance(size) <= inner.width():
            p.setPen(colours.MUTED_TEXT)
            p.drawText(
                QRectF(inner.left(), mid, inner.width(), line), Qt.AlignmentFlag.AlignCenter, size
            )
