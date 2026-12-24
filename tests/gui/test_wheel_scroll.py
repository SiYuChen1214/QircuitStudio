"""捲軸隱藏後，滾輪是唯一的捲動方式：滑過數字框不能改值，要讓面板捲動。"""

from __future__ import annotations

import numpy as np
import pytest
from matplotlib.figure import Figure
from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea, QSpinBox

from qcs.app.style.tokens import build_tokens
from qcs.core.viz import bloch_figure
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


def _real_wheel(widget, delta: int) -> None:
    """從視窗送進去，和真的滑鼠走同一條路。`sendEvent` 送的滾輪不會往外層傳，測不出這裡的問題。"""
    window = widget.window()
    spot = QPointF(widget.mapTo(window, QPoint(widget.width() // 2, 20)))
    assert window.childAt(spot.toPoint()) is widget
    QTest.wheelEvent(window.windowHandle(), spot, QPoint(0, delta))


def test_wheel_over_the_model_chart_scrolls_the_panel(gui, qapp) -> None:
    """結果圖比面板高，捲軸又隱藏了：以前滑鼠停在圖上就看不到下半部。"""
    gui.window.resize(1280, 720)
    gui.window.docking.show_panel("physics.model")
    panel = gui.window.docking.docks["physics.model"].widget()
    x = np.linspace(0, 1, 5)
    panel._plot("mps", x, np.column_stack([x, 1 - x]))
    qapp.processEvents()
    bar = panel._scroll.verticalScrollBar()
    top = panel._figure.mapTo(panel._scroll.widget(), QPoint(0, 0)).y()
    bar.setValue(top)  # 圖的上緣對齊看得到的範圍
    assert top < bar.maximum()
    _real_wheel(panel._figure.canvas, -120)
    assert bar.value() > top


@pytest.fixture
def chart_in_scroll_area(qtbot):
    """放在捲動區、比看得到的範圍高的圖表。"""
    area, view = QScrollArea(), FigureView()
    view.setFixedSize(300, 900)
    area.setWidget(view)
    area.resize(340, 300)
    qtbot.addWidget(area)
    area.show()
    qtbot.waitExposed(area)
    yield area.verticalScrollBar(), view


def test_wheel_over_a_flat_chart_scrolls_the_panel(chart_in_scroll_area, qapp) -> None:
    bar, view = chart_in_scroll_area
    fig = Figure()
    fig.subplots().plot([0, 1])
    view.set_figure(fig)
    view.enable_rotation()  # 逐步檢視在平面圖與球之間切換時也會呼叫；沒有球就不縮放
    qapp.processEvents()
    _real_wheel(view.canvas, -120)
    assert bar.value() > 0 and view.zoom() == 1.0


def test_wheel_over_a_bloch_sphere_zooms_without_scrolling(chart_in_scroll_area, qapp) -> None:
    bar, view = chart_in_scroll_area
    view.set_figure(bloch_figure([(0.0, 0.0, 1.0)], build_tokens()))
    view.enable_rotation()
    qapp.processEvents()
    _real_wheel(view.canvas, 120)
    assert view.zoom() > 1.0 and bar.value() == 0
    _real_wheel(view.canvas, -120)
    assert view.zoom() == pytest.approx(1.0) and bar.value() == 0
