"""視窗按鈕（最小化、放大、關閉）的圖形：用畫的，不靠字型，100% 縮放時也是實心的線。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QSize
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QWidget

pytestmark = pytest.mark.gui


def glyph(gui, key: str) -> QImage:
    button = gui.window.title_bar.buttons[key]
    QApplication.processEvents()
    image = button.grab().toImage()
    assert image.devicePixelRatio() == 1.0
    return image


def ink(image: QImage) -> dict[tuple[int, int], str]:
    """和底色不同的像素。"""
    paper = image.pixelColor(1, 1).name()
    return {
        (x, y): name
        for x in range(image.width())
        for y in range(image.height())
        if (name := image.pixelColor(x, y).name()) != paper
    }


def text_color(gui) -> str:
    return QColor(gui.theme.tokens["color.text"]).name()


def test_minimize_is_one_solid_row_at_100_percent(gui) -> None:
    drawn = ink(glyph(gui, "min"))
    assert set(drawn.values()) == {text_color(gui)}
    assert len({y for _x, y in drawn}) == 1 and len(drawn) == 10


def test_maximize_has_four_solid_sides_at_100_percent(gui) -> None:
    drawn = ink(glyph(gui, "max"))
    xs, ys = sorted({x for x, _y in drawn}), sorted({y for _x, y in drawn})
    assert (len(xs), len(ys)) == (10, 10)
    middle = (xs[5], ys[5])
    assert middle not in drawn  # 空心
    across = [x for x in xs if (x, middle[1]) in drawn]
    down = [y for y in ys if (middle[0], y) in drawn]
    assert (across, down) == ([xs[0], xs[-1]], [ys[0], ys[-1]])  # 每一邊都只有一個像素寬
    sides = [drawn[x, middle[1]] for x in across] + [drawn[middle[0], y] for y in down]
    assert set(sides) == {text_color(gui)}


@pytest.mark.parametrize("scale", [1.25, 1.5, 1.75, 2.0])
@pytest.mark.parametrize("key", ["min", "max"])
def test_straight_lines_stay_solid_at_other_scales(gui, key, scale) -> None:
    button = gui.window.title_bar.buttons[key]
    image = QImage((QSize(button.size()) * scale), QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(scale)
    image.fill(0)
    button.render(image, QPoint(0, 0), renderFlags=QWidget.RenderFlag(0))
    width, height = image.width(), image.height()
    down = [image.pixelColor(width // 2, y).alpha() for y in range(height)]
    assert set(down) == {0, 255}
    lines = 1 if key == "min" else 2
    assert down.count(255) == lines * max(1, round(scale))


def test_close_is_a_symmetric_cross(gui) -> None:
    drawn = ink(glyph(gui, "close"))
    xs, ys = sorted({x for x, _y in drawn}), sorted({y for _x, y in drawn})
    assert len(xs) == len(ys) and 10 <= len(xs) <= 11
    mirrored = {(xs[0] + xs[-1] - x, y) for x, y in drawn}
    assert mirrored == set(drawn)


def test_glyphs_follow_the_stylesheet_color(gui) -> None:
    """樣式片段可以用 `#TitleButton { color: … }` 改顏色，自己畫了也要照樣有效。"""
    sheet = gui.window.styleSheet()
    gui.window.setStyleSheet(sheet + "QToolButton#TitleButton { color: #ff0000; }")
    assert set(ink(glyph(gui, "min")).values()) == {"#ff0000"}


def test_close_uses_the_color_for_the_red_background_under_the_mouse(gui, monkeypatch) -> None:
    button = gui.window.title_bar.buttons["close"]
    normal = button.glyph_color()
    monkeypatch.setattr(button, "underMouse", lambda: True)
    assert button.glyph_color().name() == QColor(gui.theme.tokens["color.on-error"]).name()
    assert normal.name() == text_color(gui)
    other = gui.window.title_bar.buttons["max"]
    monkeypatch.setattr(other, "underMouse", lambda: True)
    assert other.glyph_color().name() == text_color(gui)  # 只有關閉鈕的底會變紅
