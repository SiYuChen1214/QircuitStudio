"""捲軸隱藏後，滾輪是唯一的捲動方式：滑過數字框不能改值，要讓面板捲動。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea, QSpinBox

from qcs.gui.widgets.mpl_view import FigureView

pytestmark = pytest.mark.gui


def _wheel(widget, delta: int) -> None:
    center = QPointF(widget.rect().center())
    event = QWheelEvent(
        center,
        QPointF(widget.mapToGlobal(widget.rect().center())),
        QPoint(0, 0),
        QPoint(0, delta),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QCoreApplication.sendEvent(widget, event)


def _turn_wheel(widget, delta: int) -> None:
    """像真的滑鼠一樣從視窗送進來。用 sendEvent 送的滾輪，Qt 不會往外層傳。"""
    window = widget.window()
    point = widget.mapTo(window, widget.visibleRegion().boundingRect().center())
    QTest.wheelEvent(window.windowHandle(), QPointF(point), QPoint(0, delta))
    QCoreApplication.processEvents()


def test_wheel_over_unfocused_spinbox_scrolls_panel_instead_of_changing_value(gui, qapp) -> None:
    gui.window.resize(1200, 500)  # 矮視窗：實驗設定放不下，一定要捲動
    gui.window.docking.docks["experiment.card"].raise_()  # 被別的分頁蓋住時不會排版，捲動範圍是舊的
    qapp.processEvents()
    panel = gui.window.docking.docks["experiment.card"].widget()
    gui.window.docking.manager.setSplitterSizes(
        gui.window.docking.docks["experiment.card"].dockAreaWidget(), [400, 80]
    )
    qapp.processEvents()
    scroll = panel.findChild(QScrollArea, "ExperimentScroll")
    spin = panel.findChild(QSpinBox)
    before_value, before_scroll = spin.value(), scroll.verticalScrollBar().value()
    assert scroll.verticalScrollBar().maximum() > 0  # 內容比面板高，才捲得動
    _wheel(spin, -120)  # 往下滾
    qapp.processEvents()
    assert spin.value() == before_value
    assert scroll.verticalScrollBar().value() > before_scroll


def test_scroll_fade_shows_only_when_more_content_is_below(gui, qapp) -> None:
    from PySide6.QtWidgets import QScrollArea

    gui.window.resize(1200, 500)
    docking = gui.window.docking
    docking.docks["experiment.card"].raise_()
    qapp.processEvents()
    docking.manager.setSplitterSizes(docking.docks["experiment.card"].dockAreaWidget(), [400, 80])
    qapp.processEvents()
    panel = docking.docks["experiment.card"].widget()
    scroll = panel.findChild(QScrollArea, "ExperimentScroll")
    assert scroll.verticalScrollBar().maximum() > 0
    assert panel.fade.more_below()
    scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
    assert not panel.fade.more_below()


def _scrolling(view, qtbot) -> QScrollArea:
    """圖比捲動區高的小面板，和 1280 × 720 時的結果區一樣。"""
    view.setMinimumHeight(600)
    area = QScrollArea()
    qtbot.addWidget(area)
    area.setWidgetResizable(True)
    area.setWidget(view)
    area.resize(300, 200)
    area.show()
    QCoreApplication.processEvents()
    return area


def test_wheel_over_a_chart_scrolls_the_panel(themed, qtbot) -> None:
    """matplotlib 的畫布會把滾輪收下。平面的圖用不到，要交給外面，不然滑鼠停在圖上就捲不動。"""
    from qcs.core.viz.scan_plot import line_figure
    from qcs.gui.panels.results import current_tokens

    view = FigureView()
    view.set_figure(line_figure([0, 1], [[0, 1]], current_tokens(themed.ctx), "x", "y", ["z"]))
    area = _scrolling(view, qtbot)
    _turn_wheel(view.canvas, -120)
    assert area.verticalScrollBar().value() > 0


def test_wheel_over_the_bloch_sphere_still_zooms(themed, qtbot) -> None:
    from qcs.core.viz.figures import bloch_figure
    from qcs.gui.panels.results import current_tokens

    view = FigureView()
    view.set_figure(bloch_figure([(0.0, 0.0, 1.0)], current_tokens(themed.ctx)))
    view.enable_rotation()
    area = _scrolling(view, qtbot)
    _turn_wheel(view.canvas, -120)
    assert view.zoom() < 1.0
    assert area.verticalScrollBar().value() == 0


def test_wheel_over_the_model_chart_scrolls_the_model_panel(themed, qtbot) -> None:
    """模型的結果圖比面板高，1280 × 720 時不捲動就看不到橫軸。"""
    import numpy as np

    from qcs.gui.panels.model_panel import ModelPanel

    panel = ModelPanel(themed.ctx)
    qtbot.addWidget(panel)
    panel.resize(340, 260)
    panel.show()
    panel._plot("entropy", np.array([0.0, 1.0]), np.array([[0.0], [1.0]]))
    QCoreApplication.processEvents()
    bar = panel._scroll.verticalScrollBar()
    before = bar.value()
    _turn_wheel(panel._figure.canvas, -120)
    assert bar.value() > before
