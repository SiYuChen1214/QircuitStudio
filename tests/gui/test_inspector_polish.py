"""逐步檢視的細節：動畫可打斷、新出現的球淡入、圓角提示框、分頁切換的位置、↺ 重設縮放。"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.step_inspector import READY
from qcs.gui.widgets import rounded_tip

pytestmark = pytest.mark.gui


def ready_panel(gui, qtbot):
    for gate, qs in [("h", (0,)), ("cx", (0, 1))]:
        gui.ctx.document.execute(AddOperation(gate, qs))
    dock = gui.window.docking.docks["results.steps"]
    dock.toggleView(True)
    dock.raise_()
    panel = dock.widget()
    insp = panel.insp
    qtbot.waitUntil(
        lambda: insp.status == READY and insp.timeline.revision == gui.ctx.document.revision,
        timeout=60000,
    )
    QApplication.processEvents()
    return panel


# ── 動畫 ───────────────────────────────────────────────
def test_new_sphere_fades_in_instead_of_popping(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "on")
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(0)
    QApplication.processEvents()
    assert len(panel._springs) == 1  # 初始態：只有一顆球
    panel.insp.set_step(1)  # 出現「前」「後」兩顆
    assert len(panel._springs) == 2
    entering = panel._springs[0]
    assert entering.fade < 0.5 and np.linalg.norm(entering.vector) < 0.5  # 從無到有，不是直接出現
    sphere0 = panel.figure.figure._qcs_bloch[0]
    assert getattr(sphere0.ax, "_qcs_fade", 1.0) < 0.5
    qtbot.waitUntil(lambda: all(s.settled for s in panel._springs), timeout=5000)
    assert getattr(sphere0.ax, "_qcs_fade", 1.0) == pytest.approx(1.0)


def test_stepping_again_mid_animation_continues_from_where_the_arrow_is(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "on")
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    insp.set_step(0)
    QApplication.processEvents()
    insp.set_step(1)
    qtbot.wait(120)  # 動畫跑到一半
    mid = np.array(panel._springs[1].vector)
    assert not panel._springs[1].settled
    insp.set_step(2)  # 打斷
    assert np.array(panel._springs[1].vector) == pytest.approx(mid, abs=1e-9)  # 位置沒跳回起點
    qtbot.waitUntil(lambda: all(s.settled for s in panel._springs), timeout=5000)
    want = insp.pair().right.bloch[0]
    assert panel._springs[1].vector == pytest.approx(want, abs=1e-6)
    assert not panel._spring_timer.isActive()  # 停下來之後計時器也停了


def test_no_animation_when_motion_is_off(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "off")
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(0)
    QApplication.processEvents()
    panel.insp.set_step(1)
    assert all(s.settled for s in panel._springs) and not panel._spring_timer.isActive()
    assert panel._springs[0].fade == 1.0


# ── 版面 ───────────────────────────────────────────────
def test_page_switcher_sits_above_the_table_so_it_cannot_be_clipped(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    assert panel.page_control.parentWidget() is not None
    # 在右欄的內容裡，不在擠滿控制項的那一列
    assert panel.page_control.geometry().top() >= panel.status_label.geometry().bottom() - 1 or (
        panel.page_control.mapTo(panel, panel.page_control.rect().topLeft()).y()
        > panel.mode_control.mapTo(panel, panel.mode_control.rect().topLeft()).y()
    )
    labels = [
        b.text()
        for b in panel.page_control.findChildren(type(panel.page_control._buttons["phase"]))
    ]
    assert "相位" in labels and panel.page_control._buttons["phase"].isEnabled()


def test_metric_name_column_fits_its_text(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(2)
    panel.page_control.set_value("metrics")
    panel._page_changed("metrics")
    QApplication.processEvents()
    table = panel.metrics
    longest = max(
        table.fontMetrics().horizontalAdvance(table.item(r, 0).text())
        for r in range(table.rowCount())
    )
    assert table.columnWidth(0) >= longest  # 指標名稱不會被省略號截斷


def test_numbers_are_monospace_and_right_aligned(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(2)
    panel._render_page("metrics")
    item = panel.metrics.item(1, 2)  # |r| 作用後
    assert item.textAlignment() & Qt.AlignmentFlag.AlignRight
    mono = gui.theme.tokens["font.mono"]
    assert item.font().families() == ["IBM Plex Mono", mono]  # 沒裝 Plex 就落到主題的等寬字型
    name = panel.metrics.item(1, 0)
    assert not name.textAlignment() & Qt.AlignmentFlag.AlignRight  # 名稱不靠右


# ── 圓角提示框 ─────────────────────────────────────────
def move_over(table, row: int, column: int):
    index = table.model().index(row, column)
    center = table.visualRect(index).center()
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(center),
        QPointF(table.viewport().mapToGlobal(center)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(table.viewport(), event)


def test_metric_rows_show_a_detailed_rounded_tip_without_window_focus(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(2)
    panel._render_page("metrics")
    table = panel.metrics
    assert table.item(0, 1).toolTip() == ""  # 不用 Qt 內建的方角提示
    move_over(table, 1, 2)  # 「|r|」那一列
    assert rounded_tip.tip_visible()
    tip = rounded_tip._tip
    assert "|r|" in tip.title_label.text()
    body = tip.body_label.text()
    assert len(body) > 80 and "球心" in body  # 寫得夠細
    assert tip.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # 半透明視窗 → 圓角
    assert tip.windowFlags() & Qt.WindowType.ToolTip
    # 離開有說明的格子就收起來
    table.viewport().mapToGlobal(table.viewport().rect().bottomRight())
    QApplication.sendEvent(table.viewport(), QEvent(QEvent.Type.Leave))
    assert not rounded_tip.tip_visible()


def test_every_metric_row_has_an_explanation(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(2)
    panel._render_page("metrics")
    for r in range(panel.metrics.rowCount()):
        for c in range(panel.metrics.columnCount()):
            title, body = panel.metrics.item(r, c).data(Qt.ItemDataRole.UserRole + 1)
            assert title and len(body) > 40, (r, c)


def test_initial_state_tip_explains_why_there_is_no_comparison(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(0)
    panel._render_page("metrics")
    _title, body = panel.metrics.item(0, 1).data(Qt.ItemDataRole.UserRole + 1)
    assert "沒有可以比較" in body


def test_statevector_bar_and_phase_wheel_use_the_rounded_tip(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("z", (0,)))
    dock = gui.window.docking.docks["results.statevector"]
    dock.toggleView(True)
    dock.raise_()
    sv = dock.widget()
    qtbot.waitUntil(lambda: gui.ctx.results.statevector is not None, timeout=30000)
    sv.refresh()
    fig = sv.figure.figure
    # q0 做 H 然後 Z：|10⟩（最左邊是 q0）是第 3 根長條
    sv._on_bar_hover(SimpleNamespace(inaxes=fig.axes[0], xdata=2, ydata=0.3))
    assert rounded_tip.tip_visible()
    assert "|10⟩" in rounded_tip._tip.title_label.text()
    assert "機率" in rounded_tip._tip.body_label.text()
    sv._on_bar_hover(SimpleNamespace(inaxes=fig.axes[0], xdata=9, ydata=0.1))
    assert not rounded_tip.tip_visible()

    bloch = gui.window.docking.docks["results.bloch"]
    bloch.toggleView(True)
    wheel = bloch.widget().wheel
    center = wheel.width() / 2
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(center + 15, center),
        QPointF(wheel.mapToGlobal(QPointF(center + 15, center).toPoint())),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(wheel, event)
    assert rounded_tip.tip_visible() and "相位" in rounded_tip._tip.body_label.text()
    QApplication.sendEvent(wheel, QEvent(QEvent.Type.Leave))
    assert not rounded_tip.tip_visible()


def test_rounded_tip_stays_inside_the_screen(qapp) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication

    rounded_tip.show_tip("測試" * 60, QPoint(0, 0), None, title="標題")
    tip = rounded_tip._tip
    bounds = QGuiApplication.primaryScreen().availableGeometry()
    for cursor in (QPoint(0, 0), QPoint(bounds.right(), bounds.bottom()), bounds.center()):
        tip.move(tip.place(cursor))
        assert bounds.contains(tip.geometry()), (cursor, tip.geometry(), bounds)
    rounded_tip.hide_tip()


# ── ↺ ────────────────────────────────────────────────
def test_reset_button_also_resets_the_zoom(gui) -> None:
    dock = gui.window.docking.docks["results.bloch"]
    dock.toggleView(True)
    panel = dock.widget()
    s = 2**-0.5
    gui.ctx.results.statevector = np.array([s, 0, 0, s], dtype=complex)
    panel.refresh()  # 要有球，縮放才有東西可縮
    panel.figure.set_zoom(2.0)
    assert panel.figure.zoom() == pytest.approx(2.0)
    panel.reset_button.click()
    assert panel.figure.zoom() == pytest.approx(1.0)
