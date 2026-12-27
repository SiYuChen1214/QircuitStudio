"""保證可用的最小尺寸 1280×720（1920×1080 的筆電開 150%）：結果區、程式碼按鈕、表頭都不被切掉。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui


def settle(qtbot, rounds: int = 10) -> None:
    for _ in range(rounds):
        QApplication.processEvents()
        qtbot.wait(30)


def run_and_wait(gui, qtbot) -> None:
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(
        lambda: gui.ctx.results.result is not None and not gui.ctx.results.running,
        timeout=60000,
    )
    settle(qtbot)


def visible_in(widget, ancestor) -> bool:
    """widget 的整個範圍都在 ancestor 的可見範圍裡（沒有被捲出去或切掉）。"""
    top_left = widget.mapTo(ancestor, QPoint(0, 0))
    bottom = top_left.y() + widget.height()
    return top_left.y() >= 0 and bottom <= ancestor.height()


def test_the_window_cannot_shrink_below_its_minimum(gui) -> None:
    from qcs.gui.main_window import MIN_WINDOW_SIZE

    gui.window.resize(400, 300)
    assert gui.window.width() >= MIN_WINDOW_SIZE[0]
    assert gui.window.height() >= MIN_WINDOW_SIZE[1]
    assert MIN_WINDOW_SIZE[0] <= 1280 and MIN_WINDOW_SIZE[1] <= 690  # 1920×1080＠150% 最大化放得下


def test_first_result_makes_room_for_the_histogram_after_the_window_was_resized(gui, qtbot) -> None:
    """以前用「比例有沒有變」判斷使用者拖過分隔線；縮小視窗會改變比例，被誤判，結果區不會拉大。"""
    from qcs.gui.panels.results import HistogramPanel

    gui.window.resize(1280, 720)
    settle(qtbot)
    apply_bell_noise_preset(gui.ctx)
    run_and_wait(gui, qtbot)
    dock = gui.window.docking.docks["results.histogram"]
    panel = dock.widget()
    panel = panel if isinstance(panel, HistogramPanel) else panel.findChild(HistogramPanel)
    viewport = panel.parentWidget()  # QtAds 的捲動區內容區
    assert viewport.height() >= HistogramPanel.MIN_HEIGHT  # 不用捲動就看得到整張圖
    # 畫布也不能被擠到看不到第二條量子線
    from qcs.gui.canvas.view import CircuitView

    view = gui.window.docking.docks["circuit.canvas"].widget().findChild(CircuitView)
    assert view.height() >= view.minimumHeight()


def test_histogram_title_row_is_readable_in_a_small_window(gui, qtbot) -> None:
    """開讀取錯誤緩解時最擠：標題、總變差距離、三組圖例都在。以前在 1280×720 會互相蓋住。"""
    import matplotlib

    from qcs.gui.panels.results import HistogramPanel
    from tests.core.test_viz import header_boxes, header_outside, header_overlaps
    from tests.gui.test_mitigation_in_process import ghz

    ctx = gui.ctx
    gui.window.resize(1280, 720)
    settle(qtbot)
    apply_bell_noise_preset(ctx)
    ctx.settings.set("sim.mitigate_readout", True)
    panel = gui.window.docking.docks["results.histogram"].widget()
    panel = panel if isinstance(panel, HistogramPanel) else panel.findChild(HistogramPanel)
    # 有的 Linux 把 matplotlib 預設成 200 dpi，同樣大的面板只剩一半的吋數；Windows 是 100
    with matplotlib.rc_context({"figure.dpi": 100}):
        for qubits in (2, 5):  # 結果少、結果多都要給三組長條留足空間
            ctx.document.load(ghz(qubits).snapshot())
            assert ctx.run_command("sim.run")
            qtbot.waitUntil(
                lambda n=qubits: (
                    ctx.results.current_mitigation() is not None
                    and ctx.results.result.num_qubits == n
                ),
                timeout=60000,
            )
            settle(qtbot)
            panel.figure.canvas.draw()
            fig = panel.figure.figure
            assert [len(bars) for bars in fig.axes[0].containers] == [2**qubits] * 3
            shown = {item.get_text() for item, _ in header_boxes(fig) if hasattr(item, "get_text")}
            assert shown >= {ctx.tr(f"results.{k}") for k in ("ideal", "noisy", "mitigated")}
            assert header_overlaps(fig) == [], qubits
            assert header_outside(fig) == [], qubits


def test_dragging_the_divider_still_counts_as_the_users_choice(gui, qtbot) -> None:
    docking = gui.window.docking
    splitter, _index = docking._center_splitter()
    assert docking.ratio_is_automatic()
    splitter.splitterMoved.emit(200, 1)  # 使用者拖了分隔線
    assert not docking.ratio_is_automatic()
    apply_bell_noise_preset(gui.ctx)
    before = docking.canvas_ratio()
    run_and_wait(gui, qtbot)
    assert abs(docking.canvas_ratio() - before) < 0.02  # 第一次有結果也不動使用者的比例


def test_code_panel_buttons_stay_visible_in_a_small_window(gui, qtbot) -> None:
    gui.window.resize(1280, 720)
    settle(qtbot)
    panel = gui.window.docking.docks["code.view"].widget()
    viewport = panel.parentWidget()
    for button in (panel.copy_button, panel.expand_button):
        assert visible_in(button, viewport), button.text()


def apply_qasm(gui, qtbot, text: str):
    """在「程式碼」面板貼上 QASM 並套用，回傳面板。"""
    panel = gui.window.docking.docks["code.view"].widget()
    panel.qasm_edit.setPlainText(text)
    panel.apply_pending()
    settle(qtbot)
    return panel


def test_code_panel_message_is_in_view_in_a_small_window(gui, qtbot) -> None:
    """以前訊息一出現，捲動區就照程式碼框的建議高度排，訊息和按鈕都在畫面外。"""
    gui.window.resize(1280, 720)
    gui.ctx.qiskit_ready = True
    gui.ctx.qiskit_ready_changed.emit()
    settle(qtbot)
    header = 'OPENQASM 3.0;\ninclude "stdgates.inc";\n'
    panel = apply_qasm(gui, qtbot, header + "qubit[1] q;\nh q[0];\n")
    viewport = panel.parentWidget()
    for widget in (panel.message, panel.copy_button, panel.expand_button):
        assert visible_in(widget, viewport), widget.text()
    apply_qasm(gui, qtbot, header + "input float[64] ｔａｕ;\nqubit[1] q;\nrx(ｔａｕ) q[0];\n")
    assert "半形字母" in panel.message.text()
    assert visible_in(panel.message, viewport)


def test_the_line_being_typed_stays_in_view_when_the_message_appears(gui, qtbot) -> None:
    """訊息出現時程式碼框會變矮，正在打的那一行不能跟著被切掉。"""
    gui.window.resize(1280, 720)
    gui.ctx.qiskit_ready = True
    gui.ctx.qiskit_ready_changed.emit()
    settle(qtbot)
    panel = gui.window.docking.docks["code.view"].widget()
    edit = panel.qasm_edit
    gui.window.activateWindow()
    edit.setFocus()
    qtbot.waitUntil(edit.hasFocus)
    header = 'OPENQASM 3.0;\ninclude "stdgates.inc";\n'
    edit.setPlainText(header + "input float[64] ｔａｕ;\nqubit[1] q;\nrx(ｔａｕ) q[0];")
    edit.moveCursor(QTextCursor.MoveOperation.End)
    settle(qtbot, 2)
    assert edit.viewport().rect().contains(edit.cursorRect())
    panel.apply_pending()
    settle(qtbot)
    assert panel.message.isVisible() and edit.textCursor().atEnd()
    assert edit.viewport().rect().contains(edit.cursorRect())


def test_resizing_the_code_editor_keeps_the_place_the_user_scrolled_to(gui, qtbot) -> None:
    """游標留在第一行、捲到下面看別行時，拉動分隔線不能把畫面拉回游標那裡。"""
    edit = gui.window.docking.docks["code.view"].widget().qasm_edit
    gui.window.activateWindow()
    edit.setFocus()
    qtbot.waitUntil(edit.hasFocus)
    edit.setPlainText("\n".join(f"// {i}" for i in range(80)))
    edit.verticalScrollBar().setValue(30)
    edit.resize(edit.width(), edit.height() - 40)
    assert edit.verticalScrollBar().value() == 30


def test_transpile_two_qubit_header_is_not_truncated(gui, qtbot) -> None:
    gui.window.resize(1280, 720)
    dock = gui.window.docking.docks["results.transpile"]
    dock.toggleView(True)
    dock.raise_()
    settle(qtbot)
    table = dock.widget().table
    header = table.horizontalHeader()
    item = table.horizontalHeaderItem(3)
    assert header.sectionSize(3) >= header.fontMetrics().horizontalAdvance(item.text())
    assert item.toolTip() == gui.ctx.tr("transpile.col.two_qubit.tip")


def test_initial_step_label_does_not_repeat_the_stage(gui, qtbot) -> None:
    dock = gui.window.docking.docks["results.steps"]
    dock.toggleView(True)
    dock.raise_()
    settle(qtbot)
    from qcs.gui.panels.step_inspector import StepInspectorPanel

    panel = dock.widget()
    panel = panel if isinstance(panel, StepInspectorPanel) else panel.findChild(StepInspectorPanel)
    text = panel._step_text()
    stage = gui.ctx.tr("inspect.stage.initial")
    assert text.count(stage) == 1, text


def test_right_edge_fade_shows_when_a_table_has_more_columns_to_the_right(gui, qtbot) -> None:
    from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

    from qcs.gui.widgets.scroll_fade import ScrollFade

    table = QTableWidget(2, 6)
    qtbot.addWidget(table)
    for c in range(6):
        table.setItem(0, c, QTableWidgetItem("0.70710678+0.00000000j"))
    table.resizeColumnsToContents()
    table.resize(200, 120)
    table.show()
    fade = ScrollFade(table, gui.ctx, edge="right")
    settle(qtbot, 3)
    assert fade.isVisible()  # 右邊還有欄
    assert fade.width() <= 40 and fade.height() > fade.width()  # 是右緣的直條，不是底部的橫條
    table.horizontalScrollBar().setValue(table.horizontalScrollBar().maximum())
    settle(qtbot, 3)
    assert not fade.isVisible()  # 捲到最右邊就沒有了


def test_ribbon_more_tab_hides_the_default_menu_arrow(gui) -> None:
    css = QApplication.instance().styleSheet()
    assert "QToolButton#RibbonTab::menu-indicator" in css
