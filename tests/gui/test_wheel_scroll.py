"""捲軸隱藏後，滾輪是唯一的捲動方式：滑過數字框不能改值，要讓面板捲動。"""

from __future__ import annotations

import numpy as np
import pytest
from matplotlib.figure import Figure
from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QScrollArea, QSlider, QSpinBox, QWidget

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


def _wheel_at(window, spot: QPoint, delta: int) -> None:
    """從視窗送進去，和真的滑鼠走同一條路。`sendEvent` 送的滾輪不會往外層傳，測不出這裡的問題。"""
    QTest.wheelEvent(window.windowHandle(), QPointF(spot), QPoint(0, delta))


def _real_wheel(widget, delta: int) -> None:
    window = widget.window()
    spot = widget.mapTo(window, QPoint(widget.width() // 2, 20))
    assert window.childAt(spot) is widget
    _wheel_at(window, spot, delta)


@pytest.fixture
def model_with_chart(gui, qapp):
    """1280 × 720 的模型面板，已經有結果圖，而且圖的上緣對齊看得到的範圍。"""
    gui.window.resize(1280, 720)
    gui.window.docking.show_panel("physics.model")
    panel = gui.window.docking.docks["physics.model"].widget()
    x = np.linspace(0, 1, 5)
    panel._plot("mps", x, np.column_stack([x, 1 - x]))
    qapp.processEvents()
    bar = panel._scroll.verticalScrollBar()
    bar.setValue(panel._figure.mapTo(panel._scroll.widget(), QPoint(0, 0)).y())
    assert bar.value() < bar.maximum()
    return panel


def test_wheel_over_the_model_chart_scrolls_the_panel(model_with_chart) -> None:
    """結果圖比面板高，捲軸又隱藏了：以前滑鼠停在圖上就看不到下半部。"""
    bar = model_with_chart._scroll.verticalScrollBar()
    top = bar.value()
    _real_wheel(model_with_chart._figure.canvas, -120)
    assert bar.value() > top


def test_scrolling_past_the_model_chart_keeps_the_model_and_the_result(
    model_with_chart, gui, qtbot
) -> None:
    """執行時按鈕停用，焦點會自動移到「哈密頓量」。圖捲過去以後，不能改掉模型、清掉結果。"""
    panel, window = model_with_chart, gui.window
    window.activateWindow()
    panel.kind.setFocus()
    qtbot.waitUntil(panel.kind.hasFocus)
    before, chart, bar = panel._spec(), panel._figure, panel._scroll.verticalScrollBar()
    spot = chart.mapTo(window, QPoint(chart.width() // 2, 20))
    for _ in range(30):
        _wheel_at(window, spot, -120)
    assert (panel._spec(), panel._figure) == (before, chart)
    assert bar.value() == bar.maximum()


def _spin_box(parent):
    field = QSpinBox(parent)
    field.setRange(0, 100)
    field.setValue(50)
    return field, field.value


def _combo_box(parent):
    field = QComboBox(parent)
    field.addItems([str(n) for n in range(9)])
    field.setCurrentIndex(4)
    return field, field.currentIndex


def _slider(parent):
    field = QSlider(Qt.Orientation.Horizontal, parent)
    field.setRange(0, 100)
    field.setValue(50)
    return field, field.value


SPOT = QPoint(100, 170)


@pytest.fixture(params=[_spin_box, _combo_box, _slider], ids=lambda make: make.__name__[1:])
def scrolled_to_field(request, themed, qtbot):
    """滑鼠從空白處開始往下滾，現在有焦點的欄位剛好捲到滑鼠下面。"""
    area, body = QScrollArea(), QWidget()
    body.setFixedSize(300, 1500)
    field, value = request.param(body)
    field.setGeometry(20, 400, 240, 80)
    area.setWidget(body)
    area.resize(340, 300)
    qtbot.addWidget(area)
    area.show()
    area.activateWindow()
    field.setFocus()
    qtbot.waitUntil(field.hasFocus)
    for _ in range(10):
        under = area.childAt(SPOT)
        if under is field or field.isAncestorOf(under):
            break
        _wheel_at(area, SPOT, -120)
    else:
        pytest.fail("欄位沒有捲到滑鼠下面")
    yield area, field, value


def test_field_scrolled_under_the_mouse_does_not_take_the_wheel(scrolled_to_field) -> None:
    """滑鼠沒動，是面板捲動才讓欄位跑到滑鼠下面：繼續捲動，不改值。"""
    area, _field, value = scrolled_to_field
    before, bar = value(), area.verticalScrollBar()
    for wobble in (0, 3, -4):  # 轉滾輪時，滑鼠難免晃動幾個像素
        top = bar.value()
        _wheel_at(area, SPOT + QPoint(wobble, 0), -120)
        assert value() == before and bar.value() > top


def test_field_the_user_moves_onto_still_takes_the_wheel(scrolled_to_field) -> None:
    area, _field, value = scrolled_to_field
    before, bar = value(), area.verticalScrollBar()
    top = bar.value()
    _wheel_at(area, SPOT + QPoint(60, 0), -120)
    assert value() != before and bar.value() == top


@pytest.mark.parametrize("scrolled_to_field", [_spin_box], indirect=True, ids=["spin_box"])
@pytest.mark.parametrize("by", ["click", "key"])
def test_field_the_user_operates_takes_the_wheel_again(scrolled_to_field, by) -> None:
    area, field, value = scrolled_to_field
    if by == "click":
        QTest.mouseClick(area.childAt(SPOT), Qt.MouseButton.LeftButton)
    else:
        QTest.keyClick(field, Qt.Key.Key_Up)
    before, bar = value(), area.verticalScrollBar()
    top = bar.value()
    _wheel_at(area, SPOT, -120)
    assert value() != before and bar.value() == top


def test_slider_at_its_end_still_turns_back_when_the_panel_cannot_scroll(themed, qtbot) -> None:
    """滑桿到底後，Qt 把滾輪傳給外層。面板也捲不動時，不能當成正在捲動，否則往回滾沒有反應。"""
    area, body = QScrollArea(), QWidget()
    body.setFixedSize(300, 200)
    field, value = _slider(body)
    field.setGeometry(20, 100, 240, 80)
    field.setValue(0)
    area.setWidget(body)
    area.resize(340, 300)
    qtbot.addWidget(area)
    area.show()
    qtbot.waitExposed(area)
    _wheel_at(area, SPOT, -120)
    assert value() == 0
    _wheel_at(area, SPOT, 120)
    assert value() > 0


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
