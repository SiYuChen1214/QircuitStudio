"""捲軸隱藏後，滾輪是唯一的捲動方式：滑過數字框不能改值，要讓面板捲動。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QScrollArea, QSpinBox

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
