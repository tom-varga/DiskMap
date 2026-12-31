"""The map: a scanned folder drawn as nested blocks."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QContextMenuEvent,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QHideEvent,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
)
from PySide6.QtWidgets import QWidget

from ..layout import changes
from ..layout import treemap as tm
from ..layout.changes import Comparison
from ..layout.ignore import NOTHING, Ignore
from ..layout.kinds import KindIndex
from ..layout.search import Highlight
from ..scan.tree import Dir, Tree
from ..units import fmt_count, fmt_size
from . import colours
from .hover_card import DELAY_MS, HoverCard, icon_for
from .items import Card, Item, describe, item_for

STYLE = tm.Style(header=15.0, pad=2.0, min_side=4.0)
_FOLD = 7.0  # size of a file tile's folded corner
_SELECTED = QColor("#0a84ff")
_HOVER = QColor(255, 255, 255, 200)
#: Search: what covers blocks that don't match, and the outline round those that do.
_DIM = QColor(0, 0, 0, 125)
_MATCH = QColor("#ffd60a")
#: The spotlight on one file chosen in the list: a lighter dimming, and its outline.
_SPOT_DIM = QColor(0, 0, 0, 90)
_SPOT = QColor("#ff9f0a")


class MapView(QWidget):
    """Draws one folder of a scanned tree, and everything in it, as a treemap.

    The drawing is cached in a pixmap and redone only when the folder, the size or the tree
    changes. The hover and selection outlines are drawn on top of it, so moving the mouse never
    redraws the map. A search's highlighting is a second cached pixmap between the two: it dims
    everything but the matches, so searching never redraws the map either.
    """

    #: The folder being shown changed (a Dir).
    topChanged = Signal(object)
    #: The block under the mouse changed (an Item, or None).
    hoverChanged = Signal(object)
    #: The selected block changed (an Item, or None).
    selectionChanged = Signal(object)
    #: A block was double-clicked (an Item).
    activated = Signal(object)
    #: A block was right-clicked (an Item, and the global position for a menu).
    contextRequested = Signal(object, QPoint)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(QSize(200, 150))
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.tree: Tree | None = None
        self.top: Dir | None = None
        self.logical = False
        self.root_box: tm.Box | None = None
        #: Shown for the tree's root in place of its path, such as "Macintosh HD" for /.
        self.root_label = ""
        #: Blocks beside the root's contents, such as free space. Shown only at the root.
        self.extras: list[tm.Extra] = []
        #: When not 0, the map shows only this many of the top folder's smallest items: the ones
        #: merged into its block of small items, opened by double-clicking it.
        self.small_only = 0
        self.ignore: Ignore = NOTHING
        self._groups: dict[Dir, int] = {}
        self._pixmap: QPixmap | None = None
        #: The current search's results, and its cached highlighting.
        self.matches: Highlight | None = None
        self._overlay: QPixmap | None = None
        #: Color by kind of file with this index, or by top-level folder when None.
        self.kinds: KindIndex | None = None
        #: Color by change since an earlier scan instead, while comparing.
        self.changes: Comparison | None = None
        #: A file (folder, index) or folder (folder, -1) to point out, such as a row of the list.
        self.spotlight: tuple[Dir, int] | None = None
        self._message = ""
        self._hover: tm.Box | None = None
        self._selected: tm.Box | None = None
        self._selected_key: tuple[int, int, int] | None = None
        #: A file or folder selected from outside the map (the list, a search) that has no block of
        #: its own, being merged into a block of small items. It has no outline.
        self._selected_item: Item | None = None
        self._font = QFont(self.font())
        self._font.setPointSizeF(10.5)
        self._small_font = QFont(self._font)
        self._small_font.setPointSizeF(9.5)
        # Resizing redraws once the size settles, not on every step of the drag.
        self._relayout = QTimer(self, singleShot=True, interval=60)
        self._relayout.timeout.connect(self._invalidate)
        # The hover card: shown shortly after the mouse reaches the map, then kept up to date.
        self.card = HoverCard(self)
        #: Makes the hover card for an item. The window replaces it to explain Not Scanned.
        self.describe: Callable[[Item], Card] = describe
        self._card_timer = QTimer(self, singleShot=True, interval=DELAY_MS)
        self._card_timer.timeout.connect(self._show_card)
        self._mouse = QPoint()
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.applicationStateChanged.connect(self._on_app_state)

    def set_tree(self, tree: Tree | None, top: Dir | None = None) -> None:
        """Show ``tree``, starting at folder ``top`` (default: its root)."""
        if tree is not self.tree:
            self._selected_key = None
        self._selected_item = None
        self.small_only = 0
        self.tree = tree
        self.top = top or (tree.root if tree else None)
        self._regroup()
        self._invalidate()
        self.topChanged.emit(self.top)

    def set_top(self, d: Dir) -> None:
        """Show folder ``d`` of the current tree."""
        self.small_only = 0
        self.top = d
        self._regroup()
        self._invalidate()
        self.topChanged.emit(d)

    def set_small_only(self, count: int) -> None:
        """Show only the top folder's ``count`` smallest items (0: everything in it again)."""
        if count != self.small_only:
            self.small_only = count
            self._invalidate()
            self.topChanged.emit(self.top)

    def _regroup(self) -> None:
        # Each folder directly inside the one being shown gets its own color, so zooming into a
        # folder colors its subfolders apart rather than all in the parent's color.
        self._groups = tm.top_level_groups(self.top, self.logical) if self.top else {}

    def set_message(self, text: str) -> None:
        """Show ``text`` in place of the map, such as a scan's progress. Empty shows the map."""
        if text != self._message:
            self._message = text
            self.update()

    def _invalidate(self) -> None:
        self.hide_card()
        self._pixmap = None
        self._overlay = None
        self.root_box = None
        self._hover = None
        self._selected = None
        self.update()

    def set_matches(self, matches: Highlight | None) -> None:
        """Light up a search's matches or a kind of file, dimming the rest of the map (None: off)."""
        self.matches = matches
        self._overlay = None
        self.update()

    def box_for(self, d: Dir, index: int = -1) -> tm.Box | None:
        """Return the block of file ``index`` of folder ``d`` in the current layout.

        With ``index`` -1, the block of folder ``d`` itself. None if it has no block of its own.
        """
        root = self.ensure_layout()
        if root is None:
            return None
        kind = tm.FOLDER if index < 0 else tm.FILE
        return next(
            (b for b in root.walk() if b.kind == kind and b.dir is d and b.index == index), None
        )

    def box_holding(self, d: Dir, index: int = -1) -> tm.Box | None:
        """Return the block that shows file ``index`` of ``d`` (or folder ``d``, for -1).

        That's its own block if it has one. Otherwise it's the block it's merged into: its
        folder's small items, or the innermost folder too small to show what's in it. None if it
        isn't in the folder shown.
        """
        own = self.box_for(d, index)
        if own is not None:
            return own
        root = self.ensure_layout()
        if root is None:
            return None
        chain: set[int] = set()
        node: Dir | None = d
        while node is not None:
            chain.add(id(node))
            node = node.parent
        if id(root.dir) not in chain:
            return None
        box = root
        while True:
            inner = next(
                (c for c in box.children if c.kind == tm.FOLDER and id(c.dir) in chain), None
            )
            if inner is None:
                # No block leads further in: it (or the folder holding it) is among this
                # folder's small items, or the folder is too small to show what's in it.
                small = next((c for c in box.children if c.kind == tm.SMALL), None)
                return small or box
            box = inner

    def set_kinds(self, kinds: KindIndex | None) -> None:
        """Color by kind of file using ``kinds`` (None: by top-level folder), and draw again."""
        if kinds is not self.kinds:
            self.kinds = kinds
            self._pixmap = None
            self.update()

    def set_changes(self, comparison: Comparison | None) -> None:
        """Color by change since an earlier scan (None: stop), and draw again."""
        if comparison is not self.changes:
            self.changes = comparison
            self._pixmap = None
            self.update()

    def set_spotlight(self, spot: tuple[Dir, int] | None) -> None:
        """Point out a file or folder on the map: (folder, file index), or (folder, -1)."""
        if spot != self.spotlight:
            self.spotlight = spot
            self.update()

    def select_item(self, item: Item) -> None:
        """Select ``item``: its block if it has one, otherwise the item itself, unoutlined."""
        box = self.box_for(item.dir, item.index) if item.is_single else None
        if box is not None:
            self.select(box)
            return
        self._update_box(self._selected)
        self._selected = None
        self._selected_item = item
        self._selected_key = item.key()
        self.selectionChanged.emit(item)

    def set_view(self, ignore: Ignore, extras: list[tm.Extra]) -> None:
        """Set what to leave out and what to show beside the root, then draw again."""
        self.ignore = ignore
        self.extras = extras
        self._invalidate()

    def refresh(self) -> None:
        """Lay out and draw again, after the tree changed in place (such as a file trashed)."""
        if self._selected_item is not None:
            self._selected_item = self._selected_key = None
        self.spotlight = None  # its index may point at another file now
        self._regroup()
        self._invalidate()
        self.topChanged.emit(self.top)

    # Hover and selection

    def item_at(self, pos: QPoint | QPointF) -> tuple[tm.Box, Item] | None:
        """Return the innermost block at ``pos`` and what it stands for, if any."""
        box = self.ensure_layout()
        if box is None or self.tree is None or self._message:
            return None
        found = tm.hit(box, pos.x(), pos.y())
        return (found[-1], item_for(found[-1], self.tree)) if found else None

    @property
    def hovered(self) -> Item | None:
        """Return the item under the mouse, if any."""
        return item_for(self._hover, self.tree) if self._hover and self.tree else None

    def select_hovered(self) -> Item | None:
        """Select the block under the mouse, if there is one, and return it."""
        if self._hover is not None:
            self.select(self._hover)
        return self.selected if self._hover is not None else None

    @property
    def selected(self) -> Item | None:
        """Return the selected item, if it's on the map."""
        self.ensure_layout()
        if self.tree is None:
            return None
        if self._selected is None:
            return self._selected_item
        return item_for(self._selected, self.tree)

    def select(self, box: tm.Box | None) -> None:
        """Select ``box`` (or nothing)."""
        if box is self._selected and self._selected_item is None:
            return
        self._selected_item = None
        self._update_box(self._selected)
        self._selected = box
        self._selected_key = item_for(box, self.tree).key() if box and self.tree else None
        self._update_box(box)
        self.selectionChanged.emit(self.selected)

    def _set_hover(self, box: tm.Box | None) -> None:
        if box is self._hover:
            return
        self._update_box(self._hover)
        self._hover = box
        self._update_box(box)
        self.hoverChanged.emit(item_for(box, self.tree) if box and self.tree else None)
        if box is None:
            self.hide_card()
        elif self.card.isVisible():
            self._show_card()  # moving from block to block: no delay
        else:
            self._card_timer.start()

    def _show_card(self) -> None:
        box = self._hover
        if box is None or self.tree is None:
            return
        item = item_for(box, self.tree)
        self.card.show_card(self.describe(item), icon_for(box, item), self._mouse)

    def hide_card(self) -> None:
        """Hide the hover card, and cancel one that's about to appear."""
        self._card_timer.stop()
        self.card.hide()

    def _on_app_state(self, state: Qt.ApplicationState) -> None:
        if state != Qt.ApplicationState.ApplicationActive:
            self.hide_card()

    def _update_box(self, box: tm.Box | None) -> None:
        if box is not None:
            self.update(QRectF(box.x, box.y, box.w, box.h).toAlignedRect().adjusted(-3, -3, 3, 3))

    def _find_selected(self, root: tm.Box) -> None:
        key = self._selected_key
        if key is None:
            return
        kind, dir_id, index = key
        self._selected = next(
            (b for b in root.walk() if b.kind == kind and id(b.dir) == dir_id and b.index == index),
            None,
        )
        if self._selected is not None:
            self._selected_item = None
        elif self._selected_item is None:
            self._selected_key = None
            self.selectionChanged.emit(None)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Outline the block under the mouse, and keep the hover card beside it."""
        self._mouse = event.globalPosition().toPoint()
        hit = self.item_at(event.position())
        self._set_hover(hit[0] if hit else None)
        if self.card.isVisible():
            self.card.move_to(self._mouse)

    def leaveEvent(self, event: QEvent) -> None:
        """Clear the hover outline when the mouse leaves."""
        self._set_hover(None)
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Select the block that was clicked."""
        self.hide_card()
        hit = self.item_at(event.position())
        self.select(hit[0] if hit else None)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Report a double-click on a block."""
        hit = self.item_at(event.position())
        if hit is not None and event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(hit[1])

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Escape clears the selection."""
        self.hide_card()
        if event.key() == Qt.Key.Key_Escape and self._selected is not None:
            self.select(None)
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Select the block and ask for its menu."""
        self.hide_card()
        hit = self.item_at(QPointF(event.pos()))
        if hit is not None:
            self.select(hit[0])
            self.contextRequested.emit(hit[1], event.globalPos())

    def hideEvent(self, event: QHideEvent) -> None:
        """Take the hover card away with the map."""
        self.hide_card()
        super().hideEvent(event)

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
                ignore=self.ignore,
                extras=(
                    self.extras
                    if self.tree is not None and self.top is self.tree.root and not self.small_only
                    else ()
                ),
                small_only=self.small_only,
            )
            if self.root_label and self.tree is not None and self.top is self.tree.root:
                self.root_box.name = self.root_label
            if self.small_only:
                self.root_box.name = f"{self.root_box.name}: {self.small_only:,} small items"
            self._find_selected(self.root_box)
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
        if self.matches is not None:
            if self._overlay is None:
                self._overlay = self.render_overlay()
            p.drawPixmap(0, 0, self._overlay)
        if self.spotlight is not None:
            spot = self.box_holding(*self.spotlight)
            if spot is not None:
                r = QRectF(spot.x, spot.y, spot.w, spot.h)
                rest = QPainterPath()
                rest.addRect(QRectF(self.rect()))
                hole = QPainterPath()
                hole.addRect(r)
                p.fillPath(rest.subtracted(hole), _SPOT_DIM)
                # At least 12 points across, so even a sliver of a block can be seen.
                grow = max(0.0, (12 - min(r.width(), r.height())) / 2)
                p.setPen(QPen(_SPOT, 3))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(r.adjusted(-grow, -grow, grow, grow).adjusted(1.5, 1.5, -1.5, -1.5))
        if self._hover is not None and self._hover is not self._selected:
            self._outline(p, self._hover, _HOVER, 2)
        if self._selected is not None:
            self._outline(p, self._selected, _SELECTED, 3)

    def _outline(self, p: QPainter, box: tm.Box, color: QColor, width: int) -> None:
        r = QRectF(box.x, box.y, box.w, box.h).adjusted(
            width / 2, width / 2, -width / 2, -width / 2
        )
        p.setPen(QPen(color, width))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r)

    def render_overlay(self) -> QPixmap:
        """Draw the search highlighting: the map dimmed, except matches, which are outlined."""
        pm = self._blank()
        root = self.ensure_layout()
        matches = self.matches
        if root is None or matches is None:
            return pm
        p = QPainter(pm)
        p.fillRect(QRectF(0, 0, self.width(), self.height()), _DIM)
        lit: list[tm.Box] = []

        def visit(box: tm.Box, siblings: list[tm.Box]) -> None:
            if matches.lit(box, siblings):
                lit.append(box)
            elif box.kind == tm.FOLDER and matches.holds(box.dir):
                # Holds matches: its title stays readable, and its contents are looked at in turn.
                clear(QRectF(box.x, box.y, box.w, STYLE.header if box.titled else box.h))
                for c in box.children:
                    visit(c, box.children)

        def clear(r: QRectF) -> None:
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
            p.fillRect(r, Qt.GlobalColor.transparent)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        visit(root, [root])
        for b in lit:
            clear(QRectF(b.x, b.y, b.w, b.h))
        if matches.outlined:
            p.setPen(QPen(_MATCH, 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for b in lit:
                p.drawRect(QRectF(b.x, b.y, b.w, b.h).adjusted(1, 1, -1, -1))
        p.end()
        return pm

    def _blank(self) -> QPixmap:
        """Return a transparent pixmap the size of the widget, at the screen's resolution."""
        dpr = self.devicePixelRatioF()
        pm = QPixmap(QSize(max(1, round(self.width() * dpr)), max(1, round(self.height() * dpr))))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        return pm

    def render_pixmap(self) -> QPixmap:
        """Draw the map into a pixmap the size of the widget."""
        pm = self._blank()
        pm.fill(colours.FREE)
        box = self.ensure_layout()
        if box is not None:
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            _Painter(p, self._font, self._small_font, self.kinds, self.changes).paint(box)
            p.end()
        return pm


class _Painter:
    """Draws the blocks: colored by top-level folder, or by kind of file when given ``kinds``."""

    def __init__(
        self,
        p: QPainter,
        font: QFont,
        small_font: QFont,
        kinds: KindIndex | None = None,
        changes: Comparison | None = None,
    ) -> None:
        self.p = p
        self.kinds = kinds
        #: When comparing with an earlier scan, blocks are colored by how they changed instead.
        self.changes = changes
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
            elif b.kind == tm.SMALL:
                self.small(b)
            elif b.kind == tm.IGNORED:
                self.ignored(b)
            else:
                self.extra(b)

    def _most(self, d: Dir) -> int | None:
        """Return the kind ``d`` holds most of, when coloring by kind."""
        return self.kinds.totals(d).most() if self.kinds is not None else None

    def _change_colors(self, status: tuple[str, int] | None) -> tuple[QColor, QColor]:
        """Return (fill, edge) for a block that changed as ``status`` says."""
        if status is None:
            return colours.NOT_COMPARABLE, colours.UNCHANGED_EDGE
        how, change = status
        if not how:
            return colours.UNCHANGED, colours.UNCHANGED_EDGE
        steps = round(colours.change_strength(change) * 10)
        return colours.change_fill(how, steps), colours.change_edge(how)

    def folder(self, b: tm.Box) -> None:
        p = self.p
        r = QRectF(b.x, b.y, b.w, b.h)
        if self.changes is not None:
            # A folder showing what's in it is grey, faintly tinted if it grew or shrank, so the
            # change can be followed down from the top. One too small to, shows its own change.
            status = self.changes.folder_status(b.dir)
            if not b.children:
                fill, edge = self._change_colors(status)
            elif status is not None and status[0]:
                steps = round(colours.change_strength(status[1]) * 3)
                fill, edge = colours.change_fill(status[0], steps), colours.folder_edge(-1)
            else:
                fill, edge = colours.folder_fill(-1, b.depth), colours.folder_edge(-1)
        elif self.kinds is None:
            fill, edge = colours.folder_fill(b.group, b.depth), colours.folder_edge(b.group)
        else:
            # Folders are grey, so the files' kinds stand out. One too small to show what's in
            # it takes the color of the kind it holds most of.
            k = None if b.children else self._most(b.dir)
            fill = colours.folder_fill(-1, b.depth) if k is None else colours.kind_shade(k)
            edge = colours.folder_edge(-1) if k is None else colours.kind_edge(k)
        p.fillRect(r, fill)
        p.setPen(QPen(edge, 0))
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
        if self.changes is not None:
            top, edge = self._change_colors(self.changes.file_status(b.dir, b.index))
            bottom = top.darker(108)
        elif self.kinds is None:
            top, bottom = colours.file_fill(b.group), colours.file_shade(b.group)
            edge = colours.file_edge(b.group)
        else:
            k = self.kinds.file_kind(b.dir, b.name)
            top, bottom, edge = colours.kind_fill(k), colours.kind_shade(k), colours.kind_edge(k)
        online = b.name in b.dir.online
        if online and self.changes is None:
            top, bottom = colours.online_fill(top), colours.online_fill(bottom)
        grad = QLinearGradient(r.topLeft(), r.bottomLeft())
        grad.setColorAt(0, top)
        grad.setColorAt(1, bottom)
        p.setPen(QPen(edge, 0, Qt.PenStyle.DashLine if online else Qt.PenStyle.SolidLine))
        p.setBrush(QBrush(grad))
        p.drawPolygon(page)
        if fold:
            p.setBrush(bottom)
            p.drawPolygon(
                QPolygonF(
                    [
                        QPointF(r.right() - fold, r.top()),
                        QPointF(r.right() - fold, r.top() + fold),
                        QPointF(r.right(), r.top() + fold),
                    ]
                )
            )
        if online and b.w > 24 and b.h > 40:
            self.cloud(r.left() + 5, r.top() + 5, edge)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if b.w > 46 and b.h > 26:
            self.centred(r, b.name, fmt_size(b.size))

    def cloud(self, x: float, y: float, color: QColor) -> None:
        """Draw a small cloud, 12 x 8 points, with its top left at ``(x, y)``."""
        shape = QPainterPath()
        shape.setFillRule(Qt.FillRule.WindingFill)
        shape.addRoundedRect(QRectF(x, y + 3.5, 12, 4.5), 2.2, 2.2)
        shape.addEllipse(QRectF(x + 1.5, y + 1.5, 5, 5))
        shape.addEllipse(QRectF(x + 4.5, y, 6, 6))
        p = self.p
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillPath(shape, color)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)

    def small(self, b: tm.Box) -> None:
        p = self.p
        r = QRectF(b.x, b.y, b.w, b.h)
        k = self._most(b.dir)
        if self.changes is not None:
            # Its folder's change in small files, the best guess at what these items did.
            status = self.changes.folder_status(b.dir)
            small = self.changes.small.get(b.dir, 0)
            if status is not None and status[0] == changes.NEW:
                fill, hatch = self._change_colors(status)
            elif status is not None and small:
                fill, hatch = self._change_colors(
                    (changes.GREW if small > 0 else changes.SHRANK, small)
                )
            else:
                fill, hatch = self._change_colors(None if status is None else ("", 0))
        elif k is None:
            fill, hatch = colours.file_shade(b.group), colours.file_edge(b.group)
        else:
            fill, hatch = colours.kind_shade(k), colours.kind_edge(k)
        p.fillRect(r, fill)
        p.fillRect(r, QBrush(hatch, Qt.BrushStyle.BDiagPattern))
        if b.w > 70 and b.h > 26:
            self.centred(r, fmt_count(b.index, "small item"), fmt_size(b.size))

    def ignored(self, b: tm.Box) -> None:
        p = self.p
        r = QRectF(b.x, b.y, b.w, b.h)
        p.fillRect(r, colours.IGNORED)
        p.fillRect(r, QBrush(colours.IGNORED_HATCH, Qt.BrushStyle.FDiagPattern))
        p.setPen(QPen(colours.IGNORED_HATCH, 0))
        p.drawRect(r.adjusted(0, 0, -1, -1))
        if b.w > 80 and b.h > 26:
            self.centred(r, fmt_count(b.index, "ignored item"), fmt_size(b.size))

    def extra(self, b: tm.Box) -> None:
        r = QRectF(b.x, b.y, b.w, b.h)
        self.p.fillRect(r, colours.extra_fill(b.kind))
        if b.w > 60 and b.h > 26:
            text = colours.TEXT if b.kind == tm.UNSEEN else colours.LIGHT_TEXT
            self.centred(r, b.name, fmt_size(b.size), text)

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

    def centred(self, r: QRectF, name: str, size: str, color: QColor | None = None) -> None:
        p = self.p
        inner = r.adjusted(4, 0, -4, 0)
        line = self.small_fm.height()
        mid = r.center().y()
        p.setFont(self.small_font)
        p.setPen(color or colours.TEXT)
        text = self.small_fm.elidedText(name, Qt.TextElideMode.ElideMiddle, inner.width())
        p.drawText(
            QRectF(inner.left(), mid - line, inner.width(), line),
            Qt.AlignmentFlag.AlignCenter,
            text,
        )
        if self.small_fm.horizontalAdvance(size) <= inner.width():
            p.setPen(color or colours.MUTED_TEXT)
            p.drawText(
                QRectF(inner.left(), mid, inner.width(), line), Qt.AlignmentFlag.AlignCenter, size
            )
