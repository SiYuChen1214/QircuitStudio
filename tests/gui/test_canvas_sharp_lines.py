"""畫布的直線對齊實際像素：連接線和 ⊕ 旁邊不能多一排半透明的顏色，100% 縮放時才不會糊。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgGenerator
from PySide6.QtWidgets import QApplication

from qcs.app.builtin import DEFAULT_ACCENT
from qcs.app.edits import AddOperation
from qcs.app.style.tokens import build_tokens
from qcs.core.model import CircuitModel
from qcs.gui.canvas.scene import TARGET_PEN, CircuitScene, column_x, wire_y

pytestmark = pytest.mark.gui

SCALES = [0.7, 1.0, 1.15, 1.25, 1.5, 1.75, 2.0]  # 畫布倍率 × 螢幕縮放
TOKENS = build_tokens("light", DEFAULT_ACCENT)


def cnot_scene(density: str = "standard") -> CircuitScene:
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("cx", (0, 1)))
    scene = CircuitScene()
    scene.populate(model, {**TOKENS, "density": density}, set())
    return scene


def picture(scene: CircuitScene, scale: float) -> QImage:
    rect = scene.sceneRect()
    image = QImage(
        round(rect.width() * scale), round(rect.height() * scale), QImage.Format.Format_RGB32
    )
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    scene.render(painter, rect, rect)
    painter.end()
    return image


def across(image: QImage, scale: float, x: float, y: float, reach: float = 6) -> list[str]:
    """(x, y) 左右各 reach 的顏色，去掉底色。"""
    row, left, right = int(y * scale), int((x - reach) * scale), int((x + reach) * scale)
    colors = [image.pixelColor(i, row).name() for i in range(left, right)]
    return [c for c in colors if c != QColor(TOKENS["color.card"]).name()]


def down(image: QImage, scale: float, x: float, y: float, reach: float = 6) -> list[str]:
    column, top, bottom = int(x * scale), int((y - reach) * scale), int((y + reach) * scale)
    colors = [image.pixelColor(column, i).name() for i in range(top, bottom)]
    return [c for c in colors if c != QColor(TOKENS["color.card"]).name()]


@pytest.mark.parametrize("density", ["compact", "standard", "comfortable"])
@pytest.mark.parametrize("scale", SCALES)
def test_the_lines_of_a_cnot_are_whole_pixels(qapp, scale, density) -> None:
    scene = cnot_scene(density)
    image = picture(scene, scale)
    x, middle, target = column_x(0), (wire_y(0) + wire_y(1)) / 2, wire_y(1)
    solid = [QColor(TOKENS["gate.multi"]).name()] * max(1, round(TARGET_PEN * scale))
    assert across(image, scale, x, middle) == solid  # 連接線
    assert across(image, scale, x, target + 7) == solid  # ⊕ 的直線
    assert down(image, scale, x + 7, target) == solid  # ⊕ 的橫線


@pytest.mark.parametrize("scale", SCALES)
def test_the_line_stays_in_the_middle_of_the_dot_and_the_target(qapp, scale) -> None:
    """只移線、不移圓的話，100% 縮放時線會偏離圓心，左右差一個像素。"""
    image = picture(cnot_scene(), scale)
    x = column_x(0)
    for y, reach in ((wire_y(0) + 3, 9), (wire_y(1) + 7, 20)):  # 避開水平的量子線
        ink = across(image, scale, x, y, reach)
        gray = [QColor(c).lightness() for c in ink]
        assert max(abs(a - b) for a, b in zip(gray, reversed(gray), strict=True)) <= 12


def test_the_canvas_itself_draws_whole_pixels_at_100_percent(gui) -> None:
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    view = gui.ctx.services["canvas_view"]
    QApplication.processEvents()
    image = view.viewport().grab().toImage()
    assert image.devicePixelRatio() == 1.0 and view.zoom == 1.0
    at = view.mapFromScene(QPointF(column_x(0), (wire_y(0) + wire_y(1)) / 2))
    row = [image.pixelColor(i, at.y()).name() for i in range(at.x() - 8, at.x() + 8)]
    line = QColor(gui.theme.tokens["gate.multi"]).name()
    assert [c for c in row if c != row[0]] == [line] * TARGET_PEN


def test_exported_vector_files_keep_the_exact_center(qapp, tmp_path) -> None:
    """SVG、PDF 沒有像素：跟著螢幕移半個像素的話，放大之後線就偏離圓心了。"""
    scene, path = cnot_scene(), tmp_path / "circuit.svg"
    rect = scene.sceneRect()
    generator = QSvgGenerator()
    generator.setFileName(str(path))
    generator.setViewBox(rect)
    painter = QPainter(generator)
    scene.render(painter, QRectF(0, 0, rect.width(), rect.height()), rect)
    painter.end()
    svg = path.read_text(encoding="utf-8")
    x = f"{column_x(0):g}"
    drawn = [
        f'points="{x},{wire_y(0):g} {x},{wire_y(1):g} "',  # 連接線
        f'cx="{x}" cy="{wire_y(0):g}"',  # 控制點
    ]
    for shape in drawn:
        at = svg.index(shape)
        group = svg[svg.rindex("<g ", 0, at) : at]
        assert 'transform="matrix(1,0,0,1,0,0)"' in group  # 位移會寫在這裡
