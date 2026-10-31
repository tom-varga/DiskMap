"""Regenerate packaging/AppIcon.icns: a small treemap on a dark rounded tile.

Not run as part of the build - the .icns is committed, since generating it needs macOS-only
tools. Run this only when the design itself changes:

    uv run python packaging/make_icon.py   # writes AppIcon.iconset/*.png
    iconutil -c icns packaging/AppIcon.iconset -o packaging/AppIcon.icns
    rm -rf packaging/AppIcon.iconset
"""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from diskmap.layout.treemap import squarify  # noqa: E402

SIZE = 1024

ICONSET_SIZES = [
    (16, "icon_16x16.png"),
    (32, "icon_16x16@2x.png"),
    (32, "icon_32x32.png"),
    (64, "icon_32x32@2x.png"),
    (128, "icon_128x128.png"),
    (256, "icon_128x128@2x.png"),
    (256, "icon_256x256.png"),
    (512, "icon_256x256@2x.png"),
    (512, "icon_512x512.png"),
    (1024, "icon_512x512@2x.png"),
]

# (hue in degrees, sizes of the blocks inside), largest group first.
GROUPS = [
    (122, [30, 18, 12, 8, 6, 4, 3]),
    (172, [10, 6, 4, 2]),
    (208, [8, 5, 3]),
    (262, [5, 3, 2]),
    (292, [3, 2]),
]


def draw_master_icon() -> QImage:
    """Draw the 1024px master icon."""
    img = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # macOS icon grid: an 824px rounded square centred in the 1024 canvas.
    margin = 100
    tile = QRectF(margin, margin, SIZE - 2 * margin, SIZE - 2 * margin)
    grad = QLinearGradient(tile.topLeft(), tile.bottomLeft())
    grad.setColorAt(0, QColor("#2B2F3A"))
    grad.setColorAt(1, QColor("#14161C"))
    path = QPainterPath()
    path.addRoundedRect(tile, 185, 185)
    p.fillPath(path, QBrush(grad))
    p.setClipPath(path)

    inner = tile.adjusted(70, 70, -70, -70)
    totals = [sum(sizes) for _, sizes in GROUPS]
    scale = inner.width() * inner.height() / sum(totals)
    rects = squarify(
        [t * scale for t in totals], inner.x(), inner.y(), inner.width(), inner.height()
    )
    gap = 10
    for (hue, sizes), (x, y, w, h) in zip(GROUPS, rects, strict=True):
        group = QRectF(x, y, w, h).adjusted(gap / 2, gap / 2, -gap / 2, -gap / 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor.fromHslF(hue / 360, 0.55, 0.52))
        p.drawRoundedRect(group, 18, 18)
        header = 34 if group.height() > 160 else 0
        body = group.adjusted(12, 12 + header, -12, -12)
        s = body.width() * body.height() / sum(sizes)
        cells = squarify([v * s for v in sizes], body.x(), body.y(), body.width(), body.height())
        for cx, cy, cw, ch in cells:
            cell = QRectF(cx, cy, cw, ch).adjusted(4, 4, -4, -4)
            fill = QLinearGradient(cell.topLeft(), cell.bottomLeft())
            fill.setColorAt(0, QColor.fromHslF(hue / 360, 0.45, 0.95))
            fill.setColorAt(1, QColor.fromHslF(hue / 360, 0.35, 0.82))
            p.setBrush(QBrush(fill))
            p.setPen(QPen(QColor.fromHslF(hue / 360, 0.4, 0.38), 3))
            p.drawRoundedRect(cell, 8, 8)
    p.end()
    return img


def main() -> None:
    """Write every size the iconset needs."""
    QApplication.instance() or QApplication([])
    out = Path(__file__).parent / "AppIcon.iconset"
    out.mkdir(exist_ok=True)
    master = draw_master_icon()
    for size, name in ICONSET_SIZES:
        master.scaled(
            size,
            size,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ).save(str(out / name))
    print(f"Wrote {len(ICONSET_SIZES)} images to {out}")


if __name__ == "__main__":
    main()
