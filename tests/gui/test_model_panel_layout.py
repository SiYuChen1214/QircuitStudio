"""「模型」面板的版面：算完後曲線要看得清楚，而且只有一層捲動。"""

from __future__ import annotations

import json

import numpy as np
import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from qcs.gui.panels.model_panel import ModelPanel
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui


def draw_curve(panel: ModelPanel) -> None:
    times = np.linspace(0, 2, 9)
    panel._plot("entropy", times, np.sin(times)[:, None])
    QApplication.processEvents()


def plot_edges(panel: ModelPanel) -> tuple[float, float]:
    """繪圖區的上緣與下緣，離圖的上緣幾像素。"""
    canvas, box = panel._figure.canvas, panel._figure.figure.axes[0].bbox
    ratio = canvas.devicePixelRatioF()
    bottom = canvas.mapTo(panel._figure, QPoint(0, canvas.height())).y()
    return bottom - box.y1 / ratio, bottom - box.y0 / ratio


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_curve_is_in_view_in_the_small_window(qapp, qtbot, paths, language) -> None:
    """1280×720：按鈕佔了三列，圖又固定 140 像素高，曲線只剩不到五十像素。"""
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"ui.language": language}}), "utf-8"
    )
    gui = make_gui(qapp, qtbot, paths)
    gui.window.resize(1280, 720)
    QApplication.processEvents()
    assert gui.ctx.run_command("view.show_panel.physics.model")
    panel = gui.ctx.services["phase8_model_panel"]
    draw_curve(panel)
    top, bottom = plot_edges(panel)
    assert bottom - top >= 70
    assert panel._figure.visibleRegion().boundingRect().height() >= bottom


def test_the_curve_fills_the_height_below_the_buttons(themed, qtbot) -> None:
    """捲動區裡的圖不會自己變高：以前把結果區拉大，圖還是只有 140 像素。"""
    panel = ModelPanel(themed.ctx)
    qtbot.addWidget(panel)
    panel.resize(620, 500)
    panel.show()
    draw_curve(panel)
    left = panel.buttons["ground"].mapTo(panel, QPoint(0, 0)).x()
    assert panel.status.x() + panel.status.contentsMargins().left() == left  # 狀態和按鈕對齊
    heights = []
    for width, height in ((620, 500), (620, 800), (330, 800), (620, 500)):
        panel.resize(width, height)
        QApplication.processEvents()
        view = panel._scroll.viewport()
        bottom = panel._figure.mapTo(view, QPoint(0, panel._figure.height())).y()
        assert 0 <= view.height() - bottom <= 40  # 底下只留一點，露出後面還有設定
        heights.append(panel._figure.height())
    assert heights[1] == heights[0] + 300 and heights[3] == heights[0]


def test_the_curve_is_drawn_at_its_final_size_right_away(themed, qtbot, monkeypatch) -> None:
    """先畫一張矮的再拉高，會閃一下。"""
    from qcs.gui.widgets.mpl_view import _PanelCanvas

    panel = ModelPanel(themed.ctx)
    qtbot.addWidget(panel)
    panel.resize(620, 600)
    panel.show()
    QApplication.processEvents()
    drawn = []
    draw = _PanelCanvas.draw
    monkeypatch.setattr(
        _PanelCanvas, "draw", lambda canvas: (drawn.append(canvas.height()), draw(canvas))
    )
    draw_curve(panel)
    qtbot.waitUntil(lambda: bool(drawn))
    qtbot.wait(50)
    assert set(drawn) == {panel._figure.canvas.height()}


def test_the_panel_scrolls_in_one_place_only(gui) -> None:
    """外面的停靠區也會捲。面板比它高的話就有兩層捲動，滾到底了圖還是被切掉一截。"""
    gui.window.resize(1280, 720)
    QApplication.processEvents()
    assert gui.ctx.run_command("view.show_panel.physics.model")
    QApplication.processEvents()
    panel = gui.ctx.services["phase8_model_panel"]
    assert panel.height() <= panel.parentWidget().height()
