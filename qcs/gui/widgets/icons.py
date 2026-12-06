"""工具列的線條圖示：自己用 QPainter 畫，顏色跟著主題權杖，不需要圖檔。"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

CANVAS = 24
SCALE = 2  # 兩倍解析度，高 DPI 螢幕才不糊


def _undo_path() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(9, 6)  # 箭頭
    path.lineTo(4.5, 10.5)
    path.lineTo(9, 15)
    path.moveTo(4.5, 10.5)  # 弧線
    path.lineTo(13, 10.5)
    path.arcTo(QRectF(8.5, 10.5, 9, 8), 90, -180)
    path.lineTo(10, 18.5)
    return path


def _draw(kind: str, color: QColor) -> QPixmap:
    pix = QPixmap(CANVAS * SCALE, CANVAS * SCALE)
    pix.setDevicePixelRatio(SCALE)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, 1.8)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if kind == "undo":
        p.drawPath(_undo_path())
    elif kind == "redo":
        p.translate(CANVAS, 0)
        p.scale(-1, 1)
        p.drawPath(_undo_path())
    elif kind == "play":
        p.setBrush(color)
        p.drawPolygon(QPolygonF([QPointF(8, 5.5), QPointF(8, 18.5), QPointF(19, 12)]))
    elif kind == "stop":
        p.setBrush(color)
        p.drawRoundedRect(QRectF(6.5, 6.5, 11, 11), 2.5, 2.5)
    p.end()
    return pix


def line_icon(kind: str, color: str, disabled_color: str) -> QIcon:
    icon = QIcon()
    icon.addPixmap(_draw(kind, QColor(color)), QIcon.Mode.Normal)
    icon.addPixmap(_draw(kind, QColor(disabled_color)), QIcon.Mode.Disabled)
    return icon
