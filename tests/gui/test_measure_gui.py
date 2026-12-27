"""第 2 階段第 3 批（3a）的介面測試：測量、重置、隔板、條件（if）、MCX 控制位元數。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QGraphicsSimpleTextItem, QSpinBox

from qcs.gui.canvas.view import CircuitView, default_qubits
from qcs.gui.panels.inspector import InspectorPanel
from qcs.gui.panels.results import BlochPanel, StatevectorPanel

pytestmark = pytest.mark.gui


def panel(gui, panel_id):
    """像使用者一樣把這個面板的分頁切到前面再讀內容：看不到的結果面板不會重畫（等切換出來才畫）。"""
    from PySide6.QtWidgets import QApplication

    dock = gui.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def canvas(gui) -> CircuitView:
    return panel(gui, "circuit.canvas").findChild(CircuitView)


def inspector(gui) -> InspectorPanel:
    return panel(gui, "gate.inspector")


def ops(gui):
    return gui.ctx.document.model.operations


def select(gui, op) -> None:
    gui.ctx.selection.set({op.id})


def texts(gui) -> list[str]:
    return [i.text() for i in canvas(gui).scene_.items() if isinstance(i, QGraphicsSimpleTextItem)]


# ── 放下 ─────────────────────────────────────────────
def test_defaults_for_new_components() -> None:
    assert default_qubits("barrier", 1, 4) == (0, 1, 2, 3)  # 隔板預設橫跨全部
    assert default_qubits("measure", 2, 4) == (2,)
    assert default_qubits("mcx", 0, 5) == (0, 1, 2)  # 先放 2 個控制＋1 個目標，之後可以加


def test_drop_new_components_and_undo(gui) -> None:
    gui.ctx.document.model.num_qubits = 4
    view = canvas(gui)
    for column, gate in enumerate(("measure", "reset", "barrier", "mcx")):
        view.drop_gate(gate, column=column, qubit=1)
    assert [o.gate for o in ops(gui)] == ["measure", "reset", "barrier", "mcx"]
    assert ops(gui)[0].clbits == (1,)  # 測量預設寫進同編號的古典位元
    assert ops(gui)[2].qubits == (0, 1, 2, 3)
    for _ in range(4):
        gui.ctx.run_command("edit.undo")
    assert ops(gui) == []


def test_canvas_shows_measure_target_and_condition_badge(gui) -> None:
    view = canvas(gui)
    view.drop_gate("measure", 0, 0)
    view.drop_gate("x", 1, 1)
    select(gui, ops(gui)[1])
    check = inspector(gui).findChild(QCheckBox, "ConditionCheck")
    check.setChecked(True)
    labels = texts(gui)
    assert "→c0" in labels
    assert "if c0=1" in labels


# ── 閘屬性 ───────────────────────────────────────────
def test_inspector_sets_condition_and_it_is_undoable(gui) -> None:
    view = canvas(gui)
    view.drop_gate("measure", 0, 0)
    view.drop_gate("x", 1, 1)
    target = ops(gui)[1]
    select(gui, target)
    insp = inspector(gui)
    insp.findChild(QCheckBox, "ConditionCheck").setChecked(True)
    assert ops(gui)[1].condition == (0, 1)
    insp.findChild(QComboBox, "ConditionValueBox").setCurrentIndex(0)
    assert ops(gui)[1].condition == (0, 0)
    insp.findChild(QSpinBox, "ConditionBitSpin").setValue(3)
    assert ops(gui)[1].condition == (3, 0)
    insp.findChild(QCheckBox, "ConditionCheck").setChecked(False)
    assert ops(gui)[1].condition is None
    gui.ctx.run_command("edit.undo")
    assert ops(gui)[1].condition == (3, 0)  # 取消條件也能復原


def test_retired_condition_editors_cannot_edit_the_new_selection(gui) -> None:
    view = canvas(gui)
    view.drop_gate("x", 0, 0)
    view.drop_gate("z", 1, 0)
    select(gui, ops(gui)[0])
    insp = inspector(gui)
    insp.findChild(QCheckBox, "ConditionCheck").setChecked(True)
    old_bit = insp.findChild(QSpinBox, "ConditionBitSpin")
    old_check = insp.findChild(QCheckBox, "ConditionCheck")

    # 不等待延遲刪除，立即切換選取並觸發舊欄位。
    select(gui, ops(gui)[1])
    active = insp.findChildren(QSpinBox, "ConditionBitSpin")
    assert len(active) == 1 and active[0] is not old_bit
    old_bit.setValue(4)
    old_check.setChecked(False)
    assert [op.condition for op in ops(gui)] == [(0, 1), None]


CONDITIONAL_QASM = """\
OPENQASM 3.0;
include "stdgates.inc";
bit[1] c;
qubit[2] q;
h q[0];
if (c[0]) {
  x q[1];
}
z q[0];
"""


def test_clicking_a_conditional_line_keeps_the_focus_and_the_cursor(gui, qapp, qtbot) -> None:
    """條件欄位以前會先開成獨立的視窗：主視窗變成非作用中，程式碼編輯器失去焦點。"""
    insp = inspector(gui)
    gui.ctx.qiskit_ready = True
    code = panel(gui, "code.view")
    code.refresh()  # Qiskit 載入完才能編輯
    edit = code.qasm_edit
    edit.setPlainText(CONDITIONAL_QASM)
    code.apply_pending()
    gui.window.activateWindow()
    edit.setFocus()
    qtbot.waitUntil(edit.hasFocus)
    line = edit.document().find("if (c[0])")
    edit.verticalScrollBar().setValue(line.blockNumber())  # 框很矮，先捲到那一行
    at = edit.cursorRect(line).center()
    clicked = edit.cursorForPosition(at).position()
    qtbot.mouseClick(edit.viewport(), Qt.MouseButton.LeftButton, pos=at)
    # 等欄位出現在面板裡。主視窗要是被搶走作用中，這時也已經收到通知
    qtbot.waitUntil(lambda: insp.findChild(QSpinBox, "ConditionBitSpin").isVisible())
    qapp.processEvents()
    assert gui.ctx.selection.ids == {ops(gui)[1].id}
    assert gui.window.isActiveWindow() and edit.hasFocus()
    assert edit.textCursor().position() == clicked


def test_inspector_hides_condition_for_measure_and_barrier(gui) -> None:
    gui.ctx.document.model.num_qubits = 2
    view = canvas(gui)
    view.drop_gate("measure", 0, 0)
    select(gui, ops(gui)[0])
    assert inspector(gui).findChild(QCheckBox, "ConditionCheck") is None
    assert inspector(gui).findChild(QSpinBox, "MeasureTargetSpin") is not None
    view.drop_gate("barrier", 0, 0)
    select(gui, ops(gui)[1])
    assert inspector(gui).findChild(QCheckBox, "ConditionCheck") is None


def test_inspector_changes_the_measure_target(gui) -> None:
    canvas(gui).drop_gate("measure", 0, 1)
    select(gui, ops(gui)[0])
    inspector(gui).findChild(QSpinBox, "MeasureTargetSpin").setValue(5)
    assert ops(gui)[0].clbits == (5,)
    assert "→c5" in texts(gui)


def test_inspector_adds_and_removes_mcx_controls(gui) -> None:
    gui.ctx.document.model.num_qubits = 5
    canvas(gui).drop_gate("mcx", 0, 0)
    select(gui, ops(gui)[0])
    spin = inspector(gui).findChild(QSpinBox, "CountSpin")
    assert spin.value() == 2
    spin.setValue(4)
    assert len(ops(gui)[0].qubits) == 5
    qubits = ops(gui)[0].qubits
    assert qubits[-1] == 2  # 目標位元不變，新的控制位元插在目標前面
    assert sorted(qubits) == [0, 1, 2, 3, 4]
    inspector(gui).findChild(QSpinBox, "CountSpin").setValue(2)
    assert len(ops(gui)[0].qubits) == 3 and ops(gui)[0].qubits[-1] == 2
    gui.ctx.run_command("edit.undo")
    assert len(ops(gui)[0].qubits) == 5


def test_barrier_span_can_be_changed(gui) -> None:
    gui.ctx.document.model.num_qubits = 4
    canvas(gui).drop_gate("barrier", 0, 0)
    select(gui, ops(gui)[0])
    inspector(gui).findChild(QSpinBox, "CountSpin").setValue(2)
    assert ops(gui)[0].qubits == (0, 1)


# ── 複製貼上保留條件與古典位元 ──────────────────────
def test_copy_paste_keeps_condition_and_clbits(gui) -> None:
    view = canvas(gui)
    view.drop_gate("measure", 0, 0)
    view.drop_gate("x", 1, 1)
    select(gui, ops(gui)[1])
    inspector(gui).findChild(QCheckBox, "ConditionCheck").setChecked(True)
    gui.ctx.run_command("circuit.select_all")
    gui.ctx.run_command("circuit.copy")
    gui.ctx.run_command("circuit.paste")
    assert [o.gate for o in ops(gui)] == ["measure", "x", "measure", "x"]
    assert ops(gui)[2].clbits == (0,) and ops(gui)[3].condition == (0, 1)


# ── 沒有純態時，狀態面板說明原因 ────────────────────
def test_state_panels_explain_why_there_is_no_statevector(gui, qtbot) -> None:
    view = canvas(gui)
    view.drop_gate("h", 0, 0)
    view.drop_gate("measure", 1, 0)
    view.drop_gate("x", 2, 0)  # 測量之後又有閘：這個測量是「中途」的
    sv = panel(gui, "results.statevector")
    bloch = panel(gui, "results.bloch")
    assert isinstance(sv, StatevectorPanel) and isinstance(bloch, BlochPanel)
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision, timeout=60000
    )
    assert gui.ctx.results.statevector is None
    # 同一區的分頁一次只看得到一個：讀哪個就先把哪個切到前面（看不到的面板等切換出來才重畫）
    assert "中途" in panel(gui, "results.statevector").empty.body_label.text()
    assert "中途" in panel(gui, "results.bloch").empty.body_label.text()


def test_terminal_measure_still_shows_the_statevector(gui, qtbot) -> None:
    view = canvas(gui)
    view.drop_gate("h", 0, 0)
    view.drop_gate("measure", 1, 0)
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision, timeout=60000
    )
    assert abs(gui.ctx.results.statevector[0]) == pytest.approx(0.7071, abs=1e-4)


# ── 端到端：含測量的電路可以執行，直方圖用古典位元 ──
def test_run_with_measures_uses_classical_bits(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    view = canvas(gui)
    view.drop_gate("measure", 2, 0)
    view.drop_gate("measure", 2, 1)
    gui.ctx.settings.set("sim.noise_enabled", False)
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.results.result is not None, timeout=120000)
    result = gui.ctx.results.result
    assert result.measure_bits == 2
    assert set(result.bases["Z"].ideal_counts) == {"00", "11"}


# ── 留空欄：閘可以放在任意欄 ─────────────────────────
def test_drop_gate_at_any_column_keeps_empty_columns(gui) -> None:
    from qcs.core.model.layout import compute_columns

    view = canvas(gui)
    view.drop_gate("h", 3, 0)
    assert compute_columns(ops(gui)) == [3]
    view.drop_gate("x", 1, 1)
    assert sorted(compute_columns(ops(gui))) == [1, 3]
    view.drop_move(ops(gui)[0].id, 0, 0)  # 拖回最左欄
    assert 0 in compute_columns(ops(gui))


# ── 每次執行用隨機種子 ───────────────────────────────
def test_random_seed_option_changes_the_seed_each_run(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    gui.ctx.settings.set("sim.noise_enabled", False)
    gui.ctx.settings.set("sim.random_seed", True)
    seeds = []
    for _ in range(2):
        gui.ctx.results.result = None
        assert gui.ctx.run_command("sim.run")
        qtbot.waitUntil(lambda: gui.ctx.results.result is not None, timeout=120000)
        seeds.append(gui.ctx.results.result.seed)
    assert seeds[0] != seeds[1]
    assert gui.ctx.settings.get("sim.seed") == 42  # 固定種子的設定不被改動


def test_fixed_seed_is_used_when_random_seed_is_off(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    gui.ctx.settings.set("sim.random_seed", False)
    gui.ctx.results.result = None
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.results.result is not None, timeout=120000)
    assert gui.ctx.results.result.seed == gui.ctx.settings.get("sim.seed")
