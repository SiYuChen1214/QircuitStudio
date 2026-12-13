"""Geometry shared by nested UI surfaces and animation snapshots."""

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
