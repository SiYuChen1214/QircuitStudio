"""Nested surfaces use the same center in static and animated views."""

import math

import pytest
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap

from qcs.gui.corners import (
    CANVAS_CORNER_GAP,
    DOCK_MARGIN,
    DOCK_STROKE_INSET,
    corner_arc,
    inset_radius,
)
from qcs.gui.motion import blank_card


@pytest.mark.parametrize("radius", [0, 3, 13, 16, 24])
def test_inner_radius_is_the_outer_radius_less_the_gap(radius):
    assert inset_radius(radius, CANVAS_CORNER_GAP) == max(0, radius - CANVAS_CORNER_GAP)


def test_outer_corner_is_a_true_circular_quadrant():
    path = QPainterPath(QPointF(75, 0))
    corner_arc(path, QRectF(0, 0, 100, 100), 25, "top-right")
    assert path.currentPosition() == QPointF(100, 25)
    # The old quadratic missed the ideal diagonal of this radius by 1.52 px.
    mid = path.pointAtPercent(0.5)
    assert math.hypot(mid.x() - 75, mid.y() - 25) == pytest.approx(25, abs=0.03)


@pytest.mark.parametrize("dpr", [1.0, 1.75])
def test_animation_matches_the_nested_canvas_silhouette(qapp, dpr):
    bg = QColor("#151515")
    card = QColor("#222220")
    pm = QPixmap(round(180 * dpr), round(120 * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(bg)
    inset = CANVAS_CORNER_GAP + DOCK_STROKE_INSET
    canvas = QRectF(inset, 17 + inset, 180 - 2 * inset, 103 - 2 * inset)
    radius = 24.0
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(card)
    r = inset_radius(radius, CANVAS_CORNER_GAP)
    painter.drawRoundedRect(canvas, r, r)
    painter.fillRect(30, 50, 100, 36, QColor("#ff8800"))
    painter.end()

    frame = blank_card(pm, 17, radius=radius, canvas=canvas.toRect(), canvas_color=card).toImage()
    original = pm.toImage()
    # The blank animation card must preserve both sides of the curved edge.
    for n in (0.5, 1.5, 2.5, 4.5, 6.5, 8.5):
        x, y = int((canvas.right() - n) * dpr), int((canvas.top() + n) * dpr)
        assert frame.pixelColor(x, y) == original.pixelColor(x, y)
    assert frame.pixelColor(round(90 * dpr), round(60 * dpr)) == card


@pytest.mark.gui
def test_only_the_canvas_has_the_tighter_dock_margin(gui):
    docks = gui.window.docking.docks
    canvas = docks["circuit.canvas"]
    view = gui.ctx.services["canvas_view"]
    pos = view.mapTo(canvas, QPoint())
    expected = CANVAS_CORNER_GAP + DOCK_STROKE_INSET
    assert (pos.x(), pos.y()) == (expected, expected)
    assert canvas.width() - view.width() == 2 * expected
    assert canvas.height() - view.height() == 2 * expected
    assert docks["gates.palette"].layout().contentsMargins().left() == DOCK_MARGIN
    assert docks["results.histogram"].layout().contentsMargins().left() == DOCK_MARGIN
