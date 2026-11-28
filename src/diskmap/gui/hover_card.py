"""The hover card: what's under the mouse, shown beside it straight away.

DiskMap draws its own card instead of using Qt's tooltip, which waits 700 ms after the mouse
stops (the style's ``SH_ToolTip_WakeUpDelay``) and wraps long lines. The card appears
:data:`DELAY_MS` after the mouse reaches the map, then follows it from block to block with no
delay.
"""

from __future__ import annotations

import os
from functools import cache

from PySide6.QtCore import QFileInfo, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QFileIconProvider, QFrame, QGridLayout, QLabel, QWidget

from ..layout import treemap as tm
from . import colours, themed
from .items import Card, Item

#: Milliseconds from the mouse reaching the map to the first card.
DELAY_MS = 120
ICON = 32
_OFFSET = QPoint(14, 18)  # from the mouse to the card's top-left corner
_NOTE_WIDTH = 360


def _pixmap(size: int) -> tuple[QPixmap, QPainter]:
    dpr = 2.0
    pm = QPixmap(QSize(round(size * dpr), round(size * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, p


@cache
def folder_icon(group: int, size: int = ICON) -> QPixmap:
    """Draw a folder in the color its blocks have on the map."""
    fill = colours.folder_fill(group, 1)
    edge = colours.folder_edge(group)
    pm, p = _pixmap(size)
    s = size / 32
    tab = QPainterPath()
    tab.addRoundedRect(QRectF(2 * s, 5 * s, 12 * s, 6 * s), 2 * s, 2 * s)
    body = QPainterPath()
    body.addRoundedRect(QRectF(2 * s, 8 * s, 28 * s, 19 * s), 3 * s, 3 * s)
    p.setPen(edge)
    p.setBrush(fill.darker(112))
    p.drawPath(tab)
    p.setBrush(fill)
    p.drawPath(body)
    p.setPen(QColor(255, 255, 255, 90))
    p.drawLine(round(4 * s), round(11 * s), round(28 * s), round(11 * s))
    p.end()
    return pm


@cache
def swatch(kind: int, size: int = ICON) -> QPixmap:
    """Draw a square in the color of an extra block (free space, not scanned, system)."""
    fill = {tm.FREE: colours.FREE, tm.UNSEEN: colours.UNSEEN, tm.SYSTEM: colours.SYSTEM}[kind]
    pm, p = _pixmap(size)
    p.setPen(QColor(0, 0, 0, 60))
    p.setBrush(fill)
    p.drawRoundedRect(QRectF(4, 4, size - 8, size - 8), 4, 4)
    p.end()
    return pm


_file_icons: dict[tuple[str, int], QPixmap] = {}


def file_icon(path: str, size: int = ICON) -> QPixmap:
    """Return macOS's icon for the kind of file at ``path``, looked up once per extension."""
    suffix = os.path.splitext(path)[1].lower()
    cached = _file_icons.get((suffix, size))
    if cached is None:
        provider = QFileIconProvider()
        generic = provider.icon(QFileIconProvider.IconType.File)
        icon = provider.icon(QFileInfo(path)) if suffix else generic
        cached = icon.pixmap(QSize(size, size))
        if cached.isNull():
            cached = generic.pixmap(QSize(size, size))
        _file_icons[(suffix, size)] = cached
    return cached


def icon_for(box: tm.Box, item: Item) -> QPixmap:
    """Return the card's icon for the block ``box``, which stands for ``item``."""
    if item.kind == tm.FOLDER:
        return folder_icon(box.group)
    if item.kind == tm.FILE:
        return file_icon(item.real_path)
    if item.is_extra:
        return swatch(item.kind)
    return file_icon("")  # a block of small or ignored items


class HoverCard(QFrame):
    """A small window beside the mouse with an icon, a title and labelled lines."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setObjectName("card")
        themed.set_sheet(
            self,
            "#card { background: palette(window); border: 1px solid palette(mid); }"
            "#card QLabel { background: transparent; }"
            "#card QLabel[role='key'] { color: gray; }",
        )
        self.icon = QLabel()
        self.icon.setFixedSize(ICON, ICON)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        font = self.title.font()
        font.setPointSizeF(font.pointSizeF() + 2)
        self.title.setFont(font)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(12, 10, 14, 10)
        self._grid.setHorizontalSpacing(10)
        self._grid.setVerticalSpacing(3)
        self._grid.addWidget(self.icon, 0, 0, Qt.AlignmentFlag.AlignRight)
        self._grid.addWidget(self.title, 0, 1)
        self._keys: list[QLabel] = []
        self._values: list[QLabel] = []

    def show_card(self, card: Card, icon: QPixmap, at: QPoint) -> None:
        """Fill in ``card`` and show it beside the global position ``at``."""
        self.icon.setPixmap(icon)
        self.title.setText(card.title)
        while len(self._keys) < len(card.rows):
            key, value = QLabel(), QLabel()
            key.setProperty("role", "key")
            key.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setWordWrap(False)  # the full path stays on one line
            row = len(self._keys) + 1
            self._grid.addWidget(key, row, 0)
            self._grid.addWidget(value, row, 1)
            self._keys.append(key)
            self._values.append(value)
        widest = self._widest_value()
        for i, (key, value) in enumerate(zip(self._keys, self._values, strict=True)):
            shown = i < len(card.rows)
            key.setVisible(shown)
            value.setVisible(shown)
            if shown:
                k, v = card.rows[i]
                key.setText(f"{k}:")
                metrics = value.fontMetrics()
                value.setText(metrics.elidedText(v, Qt.TextElideMode.ElideMiddle, widest))
        self._grid.removeWidget(self.note)
        self.note.hide()
        self.adjustSize()
        if card.note:
            # As wide as the lines above, or _NOTE_WIDTH if they're narrower. A wrapped label in a
            # top-level window isn't given the height its lines need, so it's set here.
            margins = self._grid.contentsMargins()
            width = max(_NOTE_WIDTH, self.width() - margins.left() - margins.right())
            self.note.setText(card.note)
            self.note.setFixedSize(width, self.note.heightForWidth(width))
            self._grid.addWidget(self.note, len(self._keys) + 1, 0, 1, 2)
            self.note.show()
            self.adjustSize()
        self.move_to(at)
        self.show()
        self.raise_()

    def _widest_value(self) -> int:
        """Return how wide a value may get before it's shortened: nearly the screen's width."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        width = screen.availableGeometry().width() if screen is not None else 1600
        return max(300, width - 160)

    def move_to(self, at: QPoint) -> None:
        """Put the card beside the global position ``at``, keeping it on the screen."""
        pos = at + _OFFSET
        screen = QGuiApplication.screenAt(at) or self.screen()
        if screen is not None:
            area = screen.availableGeometry()
            if pos.x() + self.width() > area.right():
                pos.setX(max(area.left(), at.x() - _OFFSET.x() - self.width()))
            if pos.y() + self.height() > area.bottom():
                pos.setY(max(area.top(), at.y() - _OFFSET.y() - self.height()))
        self.move(pos)
