"""畫布的底色要有圓角（和旁邊的卡片一致），四個角不能是方的。"""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor

pytestmark = pytest.mark.gui


def _view(gui):
    return gui.ctx.services["canvas_view"]


def test_the_canvas_background_is_rounded_at_the_corners(gui, qtbot) -> None:
    view = _view(gui)
    view.resize(400, 300)
    view.show()
    qtbot.waitExposed(view)
    card = QColor(view.tokens["color.card"])
    image = view.viewport().grab().toImage()
    w, h = image.width(), image.height()
    # 最外面的角落（0,0）在圓角外面：不是畫布底色；中間是畫布底色
    for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        assert image.pixelColor(x, y).alpha() < 255 or image.pixelColor(x, y) != card, (x, y)
    assert image.pixelColor(w // 2, h - 6).rgb() == card.rgb()


def test_a_zero_radius_gives_square_corners(gui, qtbot, monkeypatch) -> None:
    view = _view(gui)
    monkeypatch.setitem(view.tokens, "radius.lg", 0)
    view.resize(400, 300)
    view.show()
    qtbot.waitExposed(view)
    image = view.viewport().grab().toImage()
    assert image.pixelColor(0, 0).rgb() == QColor(view.tokens["color.card"]).rgb()
