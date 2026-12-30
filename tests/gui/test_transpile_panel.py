"""「轉譯」面板：選項、自動更新、等級比較表、文字與圖形、錯誤說明、CSV、工作區狀態。"""

from __future__ import annotations

import csv

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation, AddQubit
from qcs.core.sim.transpile_view import (
    BASIS_PRESETS,
    TranspileRequest,
    TranspileSetup,
    run_transpile_view,
)
from qcs.gui.panels import transpile_panel
from qcs.gui.panels.transpile_panel import MPL_MAX_GATES

pytestmark = pytest.mark.gui

PANEL = "results.transpile"


def panel_of(gui):
    dock = gui.window.docking.docks[PANEL]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def _setup_matches(panel) -> bool:
    """結果是用目前面板上的設定算出來的（改連線方式不會改電路版本，所以不能只看版本）。"""
    try:
        return panel._result.setup == panel.current_setup()
    except Exception:
        return True  # 設定本身不合法（例如還沒選假後端）：沒有「對得上」的結果可等


def settle(panel, qtbot) -> None:
    """等自動轉譯做完（結果和目前的電路版本一致、沒有排隊或執行中的工作）。"""
    qtbot.waitUntil(
        lambda: (
            not panel._timer.isActive()
            and not panel.running
            and panel._result is not None
            and panel._result.revision == panel.ctx.document.revision
            and _setup_matches(panel)
        ),
        timeout=30000,
    )


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def far_cx(gui) -> None:
    """q0–q2 的 CX：在直線上要插 SWAP（預設電路只有 2 個位元，先加一個）。"""
    gui.ctx.document.execute(AddQubit())
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 2)))


def table_numbers(panel) -> list[tuple[str, str, str]]:
    return [
        tuple(panel.table.item(r, c).text() for c in range(1, 4))
        for r in range(panel.table.rowCount())
    ]


def test_the_panel_is_registered(gui) -> None:
    from qcs.app.workspaces import ALL_PANELS, BUILTINS

    assert PANEL in gui.window.docking.docks and PANEL in ALL_PANELS
    assert gui.ctx.commands.get(f"view.show_panel.{PANEL}") is not None
    for command in ("transpile.run", "transpile.export_csv"):
        assert gui.ctx.commands.get(command) is not None
        assert gui.ctx.tr(f"cmd.{command}") != f"cmd.{command}"
    assert PANEL in next(b for b in BUILTINS if b.id == "builtin.analysis").panels
    assert gui.ctx.tr(f"panel.{PANEL}") != f"panel.{PANEL}"


def test_showing_the_panel_transpiles_the_current_circuit(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    expected = run_transpile_view(
        TranspileRequest(
            gui.ctx.document.model.snapshot(), TranspileSetup(BASIS_PRESETS["ibm_cx"], "full")
        )
    )
    rows = table_numbers(panel)
    assert rows[0] == (
        str(expected.original.depth),
        str(expected.original.size),
        str(expected.original.two_qubit),
    )
    for lv, row in zip(expected.levels, rows[1:], strict=True):
        assert row == (str(lv.stats.depth), str(lv.stats.size), str(lv.stats.two_qubit))
    assert [panel.table.item(r, 4).text() for r in range(1, 5)] == ["✓"] * 4
    assert "q_0" in panel.text.toPlainText() and "Rz" in panel.text.toPlainText()  # 文字版電路圖


def test_editing_the_circuit_updates_the_table_automatically(gui, qtbot) -> None:
    panel = panel_of(gui)
    settle(panel, qtbot)
    before = table_numbers(panel)
    bell(gui)
    settle(panel, qtbot)
    assert table_numbers(panel) != before
    assert panel._result.original.size == 2


def test_a_line_device_adds_swaps_for_a_distant_cx(gui, qtbot) -> None:
    far_cx(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    free_two = int(panel.table.item(1, 3).text())
    panel.topology_box.setCurrentIndex(panel.topology_box.findData("line"))
    settle(panel, qtbot)
    assert int(panel.table.item(1, 3).text()) > free_two
    assert panel.table.item(1, 4).text() == "✓"


def test_selecting_a_row_shows_that_circuit_and_its_layout(gui, qtbot) -> None:
    far_cx(gui)
    panel = panel_of(gui)
    panel.topology_box.setCurrentIndex(panel.topology_box.findData("line"))
    settle(panel, qtbot)
    panel.table.selectRow(0)
    assert "cx" in panel.detail.text() and panel._current()[0] is panel._result.original_circuit
    panel.table.selectRow(2)
    assert "→" in panel.detail.text()  # 排線
    assert panel._current()[0] is panel._result.levels[1].circuit


def test_editing_the_gate_list_switches_to_custom_and_unknown_gates_are_explained(
    gui, qtbot
) -> None:
    bell(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    panel.gates_edit.setText("cx, frobnicate")
    panel.gates_edit.textEdited.emit("cx, frobnicate")
    assert panel.basis_box.currentData() == "custom"
    panel.run()
    qtbot.waitUntil(lambda: not panel.running, timeout=30000)
    qtbot.waitUntil(lambda: "frobnicate" in panel.note.text(), timeout=5000)
    assert panel._result is None and panel.table.item(1, 1).text() == ""
    # 回到預設組：恢復
    panel.basis_box.setCurrentIndex(panel.basis_box.findData("ibm_cz"))
    settle(panel, qtbot)
    assert panel.gates_edit.text() == ", ".join(BASIS_PRESETS["ibm_cz"])
    assert panel.table.item(1, 1).text() != ""


def test_a_device_too_small_is_a_plain_note_not_an_error_dialog(gui, qtbot) -> None:
    gui.ctx.document.execute(AddQubit())
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    gui.ctx.document.execute(AddOperation("cx", (1, 2)))
    panel = panel_of(gui)
    panel.topology_box.setCurrentIndex(panel.topology_box.findData("line"))
    panel.device_spin.setValue(2)
    panel.run()
    qtbot.waitUntil(lambda: "放不下" in panel.note.text(), timeout=30000)
    assert panel._result is None


def test_fake_backend_fills_the_gates_and_coupling(gui, qtbot) -> None:
    far_cx(gui)
    panel = panel_of(gui)
    item = panel.topology_box.model().item(panel.topology_box.findData("backend"))
    assert not item.isEnabled()  # 還沒帶入後端：不能選
    panel.pick_backend("FakeManilaV2")
    assert item.isEnabled() and panel.topology_box.currentData() == "backend"
    assert (
        panel.basis_box.currentData() == "backend"
        and "FakeManilaV2" in panel.basis_box.currentText()
        and "cx" in panel.gates_edit.text()
    )
    settle(panel, qtbot)
    assert panel._result.device_qubits == 5 and panel._result.setup.label == "FakeManilaV2"
    assert all(panel.table.item(r, 4).text() == "✓" for r in range(1, 5))
    assert "FakeManilaV2" in panel.topology_box.currentText()


def test_text_and_figure_views(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    assert panel.stack.currentWidget() is panel.text
    panel.view_control.set_value("figure")
    panel.view_control.changed.emit("figure")
    assert panel.stack.currentWidget() is panel.figure
    assert not panel.picture.pixmap().isNull() and panel.picture.pixmap().width() > 100
    import matplotlib.pyplot as plt

    assert plt.get_fignums() == []  # 圖由面板管，不留在 pyplot 裡


def test_the_figure_is_sharp_on_a_scaled_display(gui, qtbot, monkeypatch) -> None:
    """螢幕縮放 200%：畫的像素要變兩倍、顯示大小不變，不是把低解析度的圖放大。"""
    bell(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    circuit, _stats = panel._current()
    normal = panel._mpl_pixmap(circuit)
    monkeypatch.setattr(panel, "devicePixelRatioF", lambda: 2.0)
    sharp = panel._mpl_pixmap(circuit)
    assert sharp.devicePixelRatio() == 2.0
    assert abs(sharp.deviceIndependentSize().width() - normal.width()) <= 2
    assert abs(sharp.width() - 2 * normal.width()) <= 4


def test_the_figure_is_redrawn_on_a_screen_with_another_scale(gui, qtbot, monkeypatch) -> None:
    """視窗搬到縮放不同的螢幕：沿用舊的圖會被縮放，線條和文字就糊了。"""
    bell(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    panel.view_control.set_value("figure")
    panel.view_control.changed.emit("figure")
    drawn = []
    show = panel.picture.setPixmap
    monkeypatch.setattr(panel.picture, "setPixmap", lambda pix: (drawn.append(pix), show(pix)))
    monkeypatch.setattr(panel, "devicePixelRatioF", lambda: 2.0)
    QApplication.sendEvent(panel, QEvent(QEvent.Type.DevicePixelRatioChange))
    assert [pix.devicePixelRatio() for pix in drawn] == [2.0]


def test_a_huge_circuit_is_not_drawn_as_a_figure(gui, qtbot) -> None:
    for _ in range(MPL_MAX_GATES + 5):
        gui.ctx.document.execute(AddOperation("h", (0,)))
    panel = panel_of(gui)
    panel.gates_edit.setText("")  # 不限制：閘數維持
    panel.gates_edit.textEdited.emit("")
    panel.view_control.set_value("figure")
    panel.view_control.changed.emit("figure")
    panel.run()
    settle(panel, qtbot)
    panel.table.selectRow(0)
    assert panel.stack.currentWidget() is panel.big_note
    panel.view_control.set_value("text")
    panel.view_control.changed.emit("text")
    assert panel.stack.currentWidget() is panel.text


def test_mid_circuit_measurement_explains_why_there_is_no_equivalence_check(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("measure", (0,)))
    gui.ctx.document.execute(AddOperation("x", (1,), condition=(0, 1)))
    panel = panel_of(gui)
    settle(panel, qtbot)
    assert panel.table.item(1, 4).text() == "—" and panel.note.text() != ""


def test_a_stale_result_is_discarded_and_recomputed(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    old = panel._result
    # 一個舊版本的結果送進來：不採用，並且排程重算
    from dataclasses import replace

    panel._on_done(replace(old, revision=old.revision - 1))
    assert panel._result is old and panel._rerun
    gui.ctx.document.execute(AddOperation("x", (1,)))
    settle(panel, qtbot)
    assert panel._result.revision == gui.ctx.document.revision


def test_export_csv_has_one_row_per_level(gui, qtbot, tmp_path) -> None:
    bell(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    path = panel.export_csv(tmp_path / "t.csv")
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0][0] == "level" and [r[0] for r in rows[1:]] == ["original", "0", "1", "2", "3"]


def test_state_round_trips(gui, qtbot) -> None:
    panel = panel_of(gui)
    panel.topology_box.setCurrentIndex(panel.topology_box.findData("ring"))
    panel.device_spin.setValue(6)
    panel.seed_spin.setValue(99)
    panel.table.selectRow(3)
    panel.view_control.set_value("figure")
    state = panel.save_state()
    panel.topology_box.setCurrentIndex(panel.topology_box.findData("full"))
    panel.seed_spin.setValue(1)
    panel.restore_state(state)
    assert panel.topology_box.currentData() == "ring" and panel.device_spin.value() == 6
    assert panel.seed_spin.value() == 99 and panel._row == 3
    assert panel.view_control.value == "figure"
    panel.restore_state({"topology": "nonsense", "seed": "x", "row": 99})  # 壞資料不會當掉
    assert panel.topology_box.currentData() == "ring"


def test_no_jobs_are_left_running(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    assert not panel.running
    qtbot.waitUntil(lambda: not transpile_panel._JOBS, timeout=5000)


def test_the_text_view_works_without_a_standard_output(gui, qtbot, monkeypatch) -> None:
    """用 pythonw（桌面捷徑）啟動時 sys.stdout 是 None；Qiskit 的文字電路圖會讀它的 encoding，
    曾經因此在切換模式、改連線、切換文字／圖形時跳出「預期之外的錯誤」。"""
    import sys

    bell(gui)
    panel = panel_of(gui)
    settle(panel, qtbot)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    for key in ("line", "ring", "full"):
        panel.topology_box.setCurrentIndex(panel.topology_box.findData(key))
        settle(panel, qtbot)
    panel.view_control.set_value("figure")
    panel.view_control.changed.emit("figure")
    panel.view_control.set_value("text")
    panel.view_control.changed.emit("text")
    assert "q_0" in panel.text.toPlainText()


def test_first_open_shows_a_pending_placeholder_instead_of_a_blank_table(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    assert panel._result is None  # 剛開：要等 SHOW_DELAY_MS 才開始轉譯
    # 這幾秒表格不能是一整塊空白
    assert panel.table.item(0, 1).text() == "…"
    assert panel.detail.text() == gui.ctx.tr("transpile.running")
    settle(panel, qtbot)
    assert panel.table.item(0, 1).text() not in ("", "…")
    assert panel.detail.text() != gui.ctx.tr("transpile.running")
