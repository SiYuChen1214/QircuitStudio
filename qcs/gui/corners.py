"""Geometry shared by nested UI surfaces and animation snapshots."""

import math

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainterPath

DOCK_MARGIN = 12
CANVAS_DOCK_MARGIN = 8
DOCK_STROKE_INSET = 0.75
CANVAS_FRAME_MARGIN = 1
CANVAS_CORNER_GAP = CANVAS_DOCK_MARGIN + CANVAS_FRAME_MARGIN - DOCK_STROKE_INSET


def inset_radius(outer_radius: float, inset: float) -> float:
    """Radius of a parallel contour; negative inset expands the contour."""
    return max(0.0, outer_radius - inset)


def device_width(width: float, scale: float) -> float:
    """線寬取整數個實際像素（至少一個），回傳邏輯寬度。

    1.25 px 的線在 100% 縮放時蓋不滿第二列像素，旁邊會多一列淡色，看起來糊。"""
    return max(1, round(width * scale)) / scale


def align_line(
    position: float, width: float, scale: float, *, origin: float = 0.0, extent: float | None = None
) -> float:
    """把直線的中心移到兩緣都在實際像素邊界上的位置，移動不到一個像素。

    width 是 `device_width()` 的結果，origin 是元件在視窗裡的位置（縮放 125%、150% 時元件本身
    可能從小數像素開始）。左緣、上緣的線往外靠；右緣、下緣的線傳入 extent（元件的寬或高），
    也往外靠，兩邊才對稱。都不超出元件：Qt 把裁切範圍四捨五入到整數像素，超出的那一欄畫不出來。"""
    if extent is None:
        edge = math.floor((origin + position - width / 2) * scale + 1e-6)
        edge = max(edge, math.floor(origin * scale + 0.5))
        return edge / scale + width / 2 - origin
    edge = math.ceil((origin + position + width / 2) * scale - 1e-6)
    edge = min(edge, math.floor((origin + extent) * scale + 0.5))
    return edge / scale - width / 2 - origin


def corner_arc(path: QPainterPath, rect: QRectF, radius: float, corner: str) -> None:
    """Append a clockwise circular quadrant, not a quadratic approximation."""
    x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
    size = 2 * radius
    if corner == "top-left":
        x, y, start = x0, y0, 180
    elif corner == "top-right":
        x, y, start = x1 - size, y0, 90
    elif corner == "bottom-right":
        x, y, start = x1 - size, y1 - size, 0
    else:  # bottom-left
        x, y, start = x0, y1 - size, 270
    if radius > 0:
        path.arcTo(QRectF(x, y, size, size), start, -90)
    else:
        path.lineTo(x, y)
