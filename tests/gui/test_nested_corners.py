"""Nested surfaces use the same center in static and animated views."""

import math

import pytest
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap

from qcs.gui.corners import (
    CANVAS_CORNER_GAP,
    DOCK_MARGIN,
    DOCK_STROKE_INSET,
    align_line,
    corner_arc,
    device_width,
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


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 1.75, 2.0, 2.5])
@pytest.mark.parametrize("origin", [0, 2, 7, 13, 281])
def test_lines_cover_whole_device_pixels_inside_the_widget(scale, origin):
    """直線的兩緣都要剛好落在實際像素的邊界上，不然旁邊會多一列淡色。也不能超出元件：縮放 125% 時
    元件本身可能從小數像素開始，Qt 把裁切範圍四捨五入，超出的那一欄會被切掉，整條線就不見了。"""
    extent = 237
    first, last = (math.floor(v * scale + 0.5) for v in (origin, origin + extent))
    for wanted in (1.0, 1.25):
        width = device_width(wanted, scale)
        assert width * scale == pytest.approx(max(1, round(wanted * scale)))
        for nominal in (0.75, 1.0, 20.0, 41.25):
            near = align_line(nominal, width, scale, origin=origin)
            far = align_line(extent - nominal, width, scale, origin=origin, extent=extent)
            for center, asked in ((near, nominal), (far, extent - nominal)):
                edges = [(origin + center + side * width / 2) * scale for side in (-1, 1)]
                assert edges == pytest.approx([round(e) for e in edges], abs=1e-6)
                assert first <= round(edges[0]) and round(edges[1]) <= last
                assert abs(center - asked) <= 1 / scale


def test_both_sides_of_a_card_move_outwards_by_the_same_amount():
    left = align_line(0.75, 1.0, 1.0)
    right = align_line(100 - 0.75, 1.0, 1.0, extent=100)
    assert left == 100 - right == 0.5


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
