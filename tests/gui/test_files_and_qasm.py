"""第 2 階段第 2 批的介面測試：檔案命令、未存檔提示、視窗標題、可編輯的 QASM。"""

from __future__ import annotations

import pytest
from PySide6.QtGui import QKeySequence, QTextCursor

from qcs.app.edits import AddOperation, SetVariable
from qcs.app.physics_model import model_of
from qcs.app.step_inspector import inspector_of
from qcs.core.model import CircuitModel
from qcs.core.physics.hamiltonian import HamiltonianSpec
from qcs.gui.canvas.view import CircuitView

pytestmark = pytest.mark.gui

BELL_QASM = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q;\nh q[0];\ncx q[0], q[1];\n'


def panel(gui, panel_id):
    return gui.window.docking.docks[panel_id].widget()


def canvas(gui) -> CircuitView:
    return panel(gui, "circuit.canvas").findChild(CircuitView)


def gates(gui) -> list[str]:
    return [op.gate for op in gui.ctx.document.model.operations]


@pytest.fixture
def files(gui):
    return gui.window.files


@pytest.fixture
def ready(gui):
    """假裝 Qiskit 已載入完成（真正的載入在背景，測試不必等它）。"""
    gui.ctx.qiskit_ready = True
    gui.ctx.qiskit_ready_changed.emit()
    return gui


# ── 命令與快捷鍵 ─────────────────────────────────────
def test_file_commands_are_registered_with_shortcuts(gui) -> None:
    actions = gui.window.actions.actions
    for cid, key in (
        ("file.new", "Ctrl+N"),
        ("file.open", "Ctrl+O"),
        ("file.save", "Ctrl+S"),
        ("file.save_as", "Ctrl+Shift+S"),
    ):
        assert QKeySequence(key) in actions[cid].shortcuts(), cid
    for cid in ("file.open_recent", "file.import_qasm", "file.export_qasm3", "file.export_qasm2"):
        assert cid in actions


# ── 視窗標題 ─────────────────────────────────────────
def test_title_shows_name_and_unsaved_mark(gui, files, tmp_path) -> None:
    assert gui.window.title_bar.title.text() == files.title()  # 自製標題列中間也顯示
    assert files.title().endswith("未命名")
    canvas(gui).drop_gate("h", column=0, qubit=0)
    assert files.title().endswith("未命名*")
    files.pick_save_path = lambda *_a, **_k: tmp_path / "bell.qcs"
    assert files.save()
    assert files.title().endswith("bell.qcs")  # 存檔後 * 消失
    canvas(gui).drop_gate("x", column=1, qubit=1)
    assert files.title().endswith("bell.qcs*")


# ── 儲存、開啟 ───────────────────────────────────────
def test_save_then_open_roundtrip_through_the_dialog_functions(gui, files, tmp_path) -> None:
    canvas(gui).drop_gate("h", column=0, qubit=0)
    canvas(gui).drop_gate("rx", column=1, qubit=1)
    target = tmp_path / "x.qcs"
    files.pick_save_path = lambda *_a, **_k: target
    assert files.save()
    files.prompt_unsaved = lambda: "discard"
    files.new()
    assert gates(gui) == []
    files.pick_open_path = lambda *_a: target
    files.open()
    assert gates(gui) == ["h", "rx"]
    assert gui.ctx.project_path == target


def test_save_uses_existing_path_without_asking_again(gui, files, tmp_path) -> None:
    asked: list[int] = []
    target = tmp_path / "a.qcs"

    def pick(*_a, **_k):
        asked.append(1)
        return target

    files.pick_save_path = pick
    canvas(gui).drop_gate("h", column=0, qubit=0)
    files.save()
    canvas(gui).drop_gate("x", column=1, qubit=1)
    files.save()
    assert asked == [1]  # 第二次直接存回同一個檔案


def test_open_corrupt_file_shows_friendly_error_and_keeps_circuit(gui, files, tmp_path) -> None:
    canvas(gui).drop_gate("h", column=0, qubit=0)
    files.prompt_unsaved = lambda: "discard"
    bad = tmp_path / "bad.qcs"
    bad.write_text("壞掉了", encoding="utf-8")
    files.pick_open_path = lambda *_a: bad
    files.open()
    assert gates(gui) == ["h"]
    assert len(gui.window._error_boxes) == 1


# ── 未存檔提示 ───────────────────────────────────────
def test_new_asks_when_dirty_and_cancel_keeps_everything(gui, files) -> None:
    canvas(gui).drop_gate("h", column=0, qubit=0)
    files.prompt_unsaved = lambda: "cancel"
    files.new()
    assert gates(gui) == ["h"]
    files.prompt_unsaved = lambda: "discard"
    files.new()
    assert gates(gui) == []


def test_new_does_not_ask_when_clean(gui, files) -> None:
    def must_not_ask():
        raise AssertionError("沒有未存檔的變更，不該詢問")

    files.prompt_unsaved = must_not_ask
    files.new()


def test_choosing_save_in_the_prompt_saves_before_continuing(gui, files, tmp_path) -> None:
    canvas(gui).drop_gate("h", column=0, qubit=0)
    target = tmp_path / "s.qcs"
    files.prompt_unsaved = lambda: "save"
    files.pick_save_path = lambda *_a, **_k: target
    files.new()
    assert target.exists() and gates(gui) == []


def test_closing_window_with_unsaved_changes_can_be_cancelled(gui, files) -> None:
    canvas(gui).drop_gate("h", column=0, qubit=0)
    files.prompt_unsaved = lambda: "cancel"
    assert gui.window.close() is False  # 被取消，視窗還在
    assert gui.window.isVisible()
    files.prompt_unsaved = lambda: "discard"
    assert gui.window.close() is True


# ── 最近開啟 ─────────────────────────────────────────
def test_open_recent_lists_existing_files_only(gui, files, tmp_path) -> None:
    keep = tmp_path / "keep.qcs"
    files.pick_save_path = lambda *_a, **_k: keep
    canvas(gui).drop_gate("h", column=0, qubit=0)
    files.save()
    gui.ctx.recent_files.add(str(tmp_path / "gone.qcs"))  # 已被刪掉的檔案
    seen: list[list[str]] = []

    def pick(items):
        seen.append(items)
        return items[0]

    files.pick_recent = pick
    files.prompt_unsaved = lambda: "discard"
    files.new()
    files.open_recent()
    assert seen == [[str(keep)]]
    assert gates(gui) == ["h"]


# ── OpenQASM 檔案 ────────────────────────────────────
def test_import_and_export_qasm_files(gui, files, tmp_path) -> None:
    source = tmp_path / "bell.qasm"
    source.write_text(BELL_QASM, encoding="utf-8")
    files.pick_open_path = lambda *_a: source
    files.import_qasm()
    assert gates(gui) == ["h", "cx"]
    out3, out2 = tmp_path / "o3.qasm", tmp_path / "o2.qasm"
    files.pick_save_path = lambda *_a, **_k: out3
    files.export_qasm(3)
    files.pick_save_path = lambda *_a, **_k: out2
    files.export_qasm(2)
    assert "OPENQASM 3" in out3.read_text(encoding="utf-8")
    assert "OPENQASM 2.0" in out2.read_text(encoding="utf-8")


def test_an_exported_qasm3_file_keeps_chinese_parameter_names(gui, files, tmp_path) -> None:
    gui.ctx.document.execute(SetVariable("角度", 0.7))
    gui.ctx.document.execute(AddOperation("rx", (0,), params=("角度/2",)))
    target = tmp_path / "角度.qasm"
    files.pick_save_path = lambda *_a, **_k: target
    files.export_qasm(3)
    files.prompt_unsaved = lambda: "discard"
    files.new()  # 另一個專案，沒有原來的參數可以對照
    files.pick_open_path = lambda *_a: target
    files.import_qasm()
    assert gates(gui) == ["rx"]
    assert gui.ctx.document.model.variables == {"角度": 0.0}  # QASM 不帶數值


def test_import_bad_qasm_file_reports_error_and_keeps_circuit(gui, files, tmp_path) -> None:
    canvas(gui).drop_gate("z", column=0, qubit=0)
    source = tmp_path / "bad.qasm"
    source.write_text("OPENQASM 3.0;\nqubit[1] q;\nfoo q[0];", encoding="utf-8")
    files.pick_open_path = lambda *_a: source
    files.import_qasm()
    assert gates(gui) == ["z"]
    assert len(gui.window._error_boxes) == 1


# ── 可編輯的 QASM 面板 ───────────────────────────────
def test_editing_qasm3_updates_the_circuit_and_keeps_the_users_text(gui, ready) -> None:
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText(BELL_QASM + "// 我的註解\n")
    code.apply_pending()
    assert gates(gui) == ["h", "cx"]
    assert "// 我的註解" in code.qasm_edit.toPlainText()  # 沒被重新排版蓋掉
    assert "cx q[0],q[1]" in code.qasm2_edit.toPlainText().replace(" ", "") or "cx" in (
        code.qasm2_edit.toPlainText()
    )  # 另一個版本的 QASM 跟著更新
    gui.ctx.run_command("edit.undo")
    assert gates(gui) == []  # 套用 QASM 也能復原
    assert "cx" not in code.qasm_edit.toPlainText()  # 電路真的變了，文字跟著重新產生


def test_editing_qasm2_tab_works_too(gui, ready) -> None:
    code = panel(gui, "code.view")
    code.qasm2_edit.setPlainText(
        'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nx q[1];\ncz q[0],q[1];\n'
    )
    code.apply_pending()
    assert gates(gui) == ["x", "cz"]


def test_bad_qasm_shows_message_and_leaves_circuit_and_text_alone(gui, ready) -> None:
    canvas(gui).drop_gate("z", column=0, qubit=0)
    code = panel(gui, "code.view")
    broken = "OPENQASM 3.0;\nqubit[1] q;\nnot_a_gate q[0];"
    code.qasm_edit.setPlainText(broken)
    code.apply_pending()
    assert gates(gui) == ["z"]
    assert code.qasm_edit.toPlainText() == broken
    assert "電路維持原樣" in code.message.text()
    assert code.message.property("qcsRole") == "warning"


@pytest.mark.parametrize("name", ["ｔａｕ", "ｔｈｅｔａ"])
def test_a_fullwidth_parameter_name_shows_the_reason_and_leaves_the_circuit_alone(
    gui, ready, name
) -> None:
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText(BELL_QASM)
    code.apply_pending()
    before = gui.ctx.document.model.snapshot()
    assert code.message.text() == "已套用到電路"  # 不能留著這一則
    typed = 'OPENQASM 3.0;\ninclude "stdgates.inc";\n'
    typed += f"input float[64] {name};\nqubit[1] q;\nrx({name}/2) q[0];\n"
    code.qasm_edit.setPlainText(typed)
    code.apply_pending()
    assert gui.ctx.document.model.snapshot() == before
    assert code.qasm_edit.toPlainText() == typed
    shown = code.message.text()
    assert f"「{name}」" in shown and "半形字母" in shown and "電路維持原樣" in shown
    assert code.message.property("qcsRole") == "warning"


def test_chinese_parameter_names_stay_in_the_text_after_an_edit_on_the_canvas(gui, ready) -> None:
    """以前在畫布上改一個閘，文字裡的名稱就變成 ___，之後改哪一行都套用不了。"""
    code = panel(gui, "code.view")
    typed = 'OPENQASM 3.0;\ninclude "stdgates.inc";\ninput float[64] 角度;\ninput float[64] 相位;\n'
    typed += "qubit[2] q;\nrx(角度/2) q[0];\nrz(相位) q[1];\n"
    code.qasm_edit.setPlainText(typed)
    code.apply_pending()
    values = {"角度": 0.7, "相位": 1.1}
    for name, value in values.items():
        gui.ctx.document.execute(SetVariable(name, value))
    canvas(gui).drop_gate("h", column=2, qubit=1)

    regenerated = code.qasm_edit.toPlainText()
    assert "input float[64] 角度;" in regenerated and "rz(相位) q[1];" in regenerated
    code.qasm_edit.setPlainText(regenerated + "x q[0];\n")
    code.apply_pending()
    assert code.message.property("qcsRole") == "muted", code.message.text()  # 不是錯誤訊息
    assert gates(gui) == ["rx", "rz", "h", "x"]
    assert gui.ctx.document.model.variables == values


def rotate_by(gui, **values: float) -> None:
    """每個參數接一個 RX(名稱/2)。h、t 是 OpenQASM 3 保留的名稱，文字裡寫成 h_0、t_1。"""
    for name, value in values.items():
        gui.ctx.document.execute(SetVariable(name, value))
        gui.ctx.document.execute(AddOperation("rx", (0,), params=(f"{name}/2",)))


def angles(gui) -> list[float]:
    model = gui.ctx.document.model
    return [value for op in model.operations for value in model.param_values(op)]


def cut_line(edit, line: str) -> None:
    """選取一整行（含換行）後剪下。"""
    cursor = edit.document().find(line)
    cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
    cursor.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.KeepAnchor)
    edit.setTextCursor(cursor)
    edit.cut()


@pytest.mark.parametrize("moved", [False, True], ids=["same place", "moved"])
def test_cutting_a_line_and_pasting_it_back_keeps_both_reserved_names(
    gui, ready, qtbot, moved
) -> None:
    """剪下 h 那一行後，t 在文字裡還是 t_1，照剪完的電路對照卻是 t_0：以前 t_1 變成數值 0 的新參數。"""
    rotate_by(gui, h=0.7, t=1.1)
    code = panel(gui, "code.view")
    cut_line(code.qasm_edit, "rx(0.5*h_0) q[0];")
    qtbot.waitUntil(lambda: gates(gui) == ["rx"], timeout=5000)  # 等面板自動套用
    if moved:
        code.qasm_edit.moveCursor(QTextCursor.MoveOperation.End)
    code.qasm_edit.paste()
    qtbot.waitUntil(lambda: gates(gui) == ["rx", "rx"], timeout=5000)
    assert gui.ctx.document.model.variables == {"h": 0.7, "t": 1.1}
    assert angles(gui) == pytest.approx([0.55, 0.35] if moved else [0.35, 0.55])


def test_cutting_a_line_does_not_reset_the_parameters_on_other_lines(gui, ready) -> None:
    rotate_by(gui, h=0.7, t=1.1)
    code = panel(gui, "code.view")
    cut_line(code.qasm_edit, "rx(0.5*h_0) q[0];")
    code.apply_pending()
    code.qasm_edit.appendPlainText("x q[0];")
    code.apply_pending()
    assert gates(gui) == ["rx", "x"]
    assert gui.ctx.document.model.variables == {"h": 0.7, "t": 1.1}
    assert angles(gui) == pytest.approx([0.55])


def test_names_are_looked_up_again_after_the_text_is_rewritten(gui, ready) -> None:
    """在畫布上改電路後文字重新產生，t 改寫成 t_0，不能再照剪下之前的電路對照。"""
    rotate_by(gui, h=0.7, t=1.1)
    code = panel(gui, "code.view")
    cut_line(code.qasm_edit, "rx(0.5*h_0) q[0];")
    code.apply_pending()
    canvas(gui).drop_gate("x", column=2, qubit=1)
    assert "rx(0.5*t_0) q[0];" in code.qasm_edit.toPlainText()
    code.qasm_edit.appendPlainText("z q[1];")
    code.apply_pending()
    assert gates(gui) == ["rx", "x", "z"]
    assert gui.ctx.document.model.variables == {"h": 0.7, "t": 1.1}
    assert angles(gui) == pytest.approx([0.55])


def test_cutting_a_line_does_not_rename_a_register_on_the_next_edit(gui, ready) -> None:
    """暫存器 t、參數 h：剪下 h 那一行後，文字裡的 t_1 仍然是暫存器 t。"""
    snapshot = CircuitModel(num_qubits=2).snapshot()
    snapshot["qregs"] = [["t", 2]]
    gui.ctx.document.load(snapshot)
    rotate_by(gui, h=0.7)
    code = panel(gui, "code.view")
    cut_line(code.qasm_edit, "rx(0.5*h_0) t_1[0];")
    code.apply_pending()
    code.qasm_edit.appendPlainText("x t_1[1];")
    code.apply_pending()
    assert gates(gui) == ["x"]
    assert gui.ctx.document.model.qregs == [("t", 2)]


def test_typing_is_debounced_not_applied_instantly(gui, ready, qtbot) -> None:
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText(BELL_QASM)
    assert gates(gui) == []  # 還沒到計時器
    qtbot.waitUntil(lambda: gates(gui) == ["h", "cx"], timeout=5000)


def test_circuit_change_regenerates_qasm_and_cancels_pending_text(gui, ready) -> None:
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText("OPENQASM 3.0;\nqubit[1] q;\nx q[0];")  # 等著套用
    canvas(gui).drop_gate("h", column=0, qubit=0)  # 但使用者先拖了一個閘
    assert not code._timer.isActive()
    assert "h q[0];" in code.qasm_edit.toPlainText()


@pytest.mark.parametrize(
    "change",
    [
        lambda ctx: ctx.settings.set("sim.shots", 2000),
        lambda ctx: model_of(ctx).set(HamiltonianSpec(qubits=3)),
        lambda ctx: inspector_of(ctx).toggle_gate_breakpoint(1),
        lambda ctx: ctx.document.mark_dirty(),
    ],
    ids=["simulation-setting", "physics-model", "breakpoint", "marked-unsaved"],
)
def test_changes_outside_the_circuit_leave_the_typed_qasm_alone(gui, ready, change) -> None:
    """這些改動也會通知面板，但電路沒有變：註解、游標和訊息都要留著。"""
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText(BELL_QASM + "// 我的註解")
    code.apply_pending()
    gui.ctx.selection.set({gui.ctx.document.model.operations[0].id})
    code.qasm_edit.moveCursor(QTextCursor.MoveOperation.End)

    def on_screen() -> tuple:
        edit = code.qasm_edit
        return edit.toPlainText(), edit.textCursor().position(), code.message.text()

    before = on_screen()
    change(gui.ctx)
    assert on_screen() == before


def test_changing_a_setting_does_not_drop_qasm_waiting_to_be_applied(gui, ready, qtbot) -> None:
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText(BELL_QASM)
    gui.ctx.settings.set("sim.shots", 2000)
    qtbot.waitUntil(lambda: gates(gui) == ["h", "cx"], timeout=5000)


def test_opening_a_file_regenerates_the_qasm_even_for_the_same_circuit(
    gui, ready, files, tmp_path
) -> None:
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText(BELL_QASM + "// 我的註解")
    code.apply_pending()
    target = tmp_path / "bell.qcs"
    files.pick_save_path = lambda *_a, **_k: target
    files.save()
    files.pick_open_path = lambda *_a: target
    files.open()
    assert gates(gui) == ["h", "cx"]
    assert "// 我的註解" not in code.qasm_edit.toPlainText()  # 檔案裡沒有註解


def test_qasm_editors_are_read_only_until_qiskit_is_ready(gui) -> None:
    gui.ctx.qiskit_ready = False
    gui.ctx.qiskit_ready_changed.emit()
    code = panel(gui, "code.view")
    assert code.qasm_edit.isReadOnly() and code.qasm2_edit.isReadOnly()
    assert code.qiskit_edit.isReadOnly()  # Qiskit 程式碼永遠唯讀（D3：單向）


def test_save_flushes_pending_qasm_before_debounce_expires(gui, ready, tmp_path) -> None:
    """剛打完合法 QASM、計時器還沒到就存檔：應先把 QASM 套用到電路再存進 .qcs。"""
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText(BELL_QASM)
    assert code._timer.isActive()
    assert gates(gui) == []

    target = tmp_path / "fresh.qcs"
    gui.window.files.pick_save_path = lambda *_a, **_kw: target
    assert gui.window.files.save()
    assert not code._timer.isActive()
    assert gates(gui) == ["h", "cx"]

    # 重新讀回來確認檔案裡存的就是剛打的 QASM 電路
    gui.ctx.document.execute(SetVariable("theta", 0.0))  # 隨便標 dirty 再清空
    gui.window.files.prompt_unsaved = lambda: "discard"
    gui.window.files.open(target)
    assert gates(gui) == ["h", "cx"]


def test_run_simulation_flushes_pending_qasm_before_debounce_expires(gui, ready, qtbot) -> None:
    """剛打完合法 QASM、計時器還沒到就按執行：模擬要用剛打好的電路。"""
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText('OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[1] q;\nx q[0];\n')
    assert code._timer.isActive()
    assert gates(gui) == []

    gui.ctx.settings.set("sim.shots", 32)
    gui.ctx.settings.set("sim.noise_enabled", False)
    assert gui.window.runner.run_experiment()
    assert not code._timer.isActive()
    assert gates(gui) == ["x"]
    qtbot.waitUntil(lambda: not gui.ctx.results.running, timeout=15000)
    assert gui.ctx.results.result is not None
    assert gui.ctx.results.result.bases["Z"].ideal_counts == {"1": 32}


def test_close_flushes_pending_qasm_and_prompts_to_save(gui, ready, tmp_path) -> None:
    """剛打完合法 QASM、計時器還沒到就關閉視窗：應套用後標記 dirty 並詢問是否存檔。"""
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText(BELL_QASM)
    assert code._timer.isActive()
    assert not gui.ctx.document.dirty

    asked = []
    target = tmp_path / "closed.qcs"
    gui.window.files.pick_save_path = lambda *_a, **_kw: target

    def fake_prompt() -> str:
        asked.append(gates(gui))
        return "save"

    gui.window.files.prompt_unsaved = fake_prompt
    assert gui.window.files.confirm_discard()
    assert asked == [["h", "cx"]]
    assert target.exists()


def test_invalid_pending_qasm_does_not_crash_or_wipe_text_on_save_and_close(
    gui, ready, tmp_path
) -> None:
    """剛打了還沒打完的錯誤 QASM 時存檔或關閉：顯示錯誤提示、不當機，也不清空使用者文字。"""
    canvas(gui).drop_gate("z", column=0, qubit=0)
    code = panel(gui, "code.view")
    broken = "OPENQASM 3.0;\nqubit[1] q;\nnot_a_gate q[0];"
    code.qasm_edit.setPlainText(broken)
    assert code._timer.isActive()

    target = tmp_path / "still_valid.qcs"
    gui.window.files.pick_save_path = lambda *_a, **_kw: target
    assert gui.window.files.save()
    assert not code._timer.isActive()
    assert gates(gui) == ["z"]
    assert code.qasm_edit.toPlainText() == broken
    assert code.message.property("qcsRole") == "warning"


def test_qasm3_panel_edit_keeps_keyword_and_uppercase_names(gui, ready) -> None:
    """在程式碼面板編輯含大寫／關鍵字暫存器與關鍵字參數的 QASM 3，不會失敗也不會改名或歸零。"""
    from qcs.app.edits import ReplaceCircuit

    model = CircuitModel(num_qubits=2, qregs=[("Data", 1), ("readonly", 1)], cregs=[("_Out", 2)])
    model.set_variable("switch", 1.25)
    model.operations.append(model.new_operation("rx", (0,), ("switch",)))
    model.operations.append(model.new_operation("measure", (0,), clbits=(0,)))
    gui.ctx.document.execute(ReplaceCircuit(model.snapshot()))

    code = panel(gui, "code.view")
    qasm = code.qasm_edit.toPlainText()
    assert "Data" in qasm and "readonly_0" in qasm and "switch_0" in qasm

    code.qasm_edit.setPlainText(qasm + "x readonly_0[0];\n")
    assert code.flush_pending()

    updated = gui.ctx.document.model
    assert updated.qregs == [("Data", 1), ("readonly", 1)]
    assert updated.cregs == [("_Out", 2)]
    assert updated.variables["switch"] == pytest.approx(1.25)
    assert [op.gate for op in updated.operations] == ["rx", "measure", "x"]


def test_cutting_and_pasting_qasm3_preserves_reserved_parameter_t_and_its_value(gui, ready) -> None:
    """剪掉用到 t_0 的 QASM 並套用後再貼回，參數名稱維持 t、數值維持原值而非變成 t_0 = 0。"""
    from qcs.app.edits import AddOperation

    gui.ctx.document.execute(SetVariable("t", 1.5))
    gui.ctx.document.execute(AddOperation("rx", (0,), params=("t",)))
    code = panel(gui, "code.view")
    original = code.qasm_edit.toPlainText()
    assert "input float[64] t_0;" in original
    assert "rx(t_0) q[0];" in original

    # 1. 剪掉參數宣告與閘那兩行並套用（電路暫時沒有閘用到 t，但 variables 仍保有 t = 1.5）
    without_t = "\n".join(ln for ln in original.splitlines() if "t_0" not in ln) + "\n"
    code.qasm_edit.setPlainText(without_t)
    code.apply_pending()
    assert gates(gui) == []
    assert gui.ctx.document.model.variables == {"t": 1.5}

    # 2. 原封不動貼回剛剛剪下的 QASM 並套用：必須還原成 t = 1.5，不能多出 t_0 = 0
    code.qasm_edit.setPlainText(original)
    code.apply_pending()
    assert gates(gui) == ["rx"]
    assert gui.ctx.document.model.operations[0].params == ("t",)
    assert gui.ctx.document.model.variables == {"t": 1.5}


def test_cutting_only_the_gate_line_and_pasting_back_preserves_parameter_t(gui, ready) -> None:
    """只剪掉 rx(t_0) 那一行（保留 input float[64] t_0;）再貼回，同樣保留 t 與原值。"""
    from qcs.app.edits import AddOperation

    gui.ctx.document.execute(SetVariable("t", 2.25))
    gui.ctx.document.execute(AddOperation("rx", (0,), params=("t",)))
    code = panel(gui, "code.view")
    original = code.qasm_edit.toPlainText()

    without_gate = (
        "\n".join(ln for ln in original.splitlines() if not ln.strip().startswith("rx(")) + "\n"
    )
    code.qasm_edit.setPlainText(without_gate)
    code.apply_pending()
    assert gates(gui) == []

    code.qasm_edit.setPlainText(original)
    code.apply_pending()
    assert gui.ctx.document.model.operations[0].params == ("t",)
    assert gui.ctx.document.model.variables == {"t": 2.25}


def test_explicit_t_0_variable_is_not_overwritten_by_unused_t_alias(gui, ready) -> None:
    """電路同時已有具名參數 t 與 t_0 時，貼上 t_0 不會誤映回 t。"""
    gui.ctx.document.execute(SetVariable("t", 1.5))
    gui.ctx.document.execute(SetVariable("t_0", 0.75))
    code = panel(gui, "code.view")
    typed = (
        'OPENQASM 3.0;\ninclude "stdgates.inc";\ninput float[64] t_0;\nqubit[1] q;\nrx(t_0) q[0];\n'
    )
    code.qasm_edit.setPlainText(typed)
    code.apply_pending()
    assert gui.ctx.document.model.operations[0].params == ("t_0",)
    assert gui.ctx.document.model.variables == {"t": 1.5, "t_0": 0.75}


def test_dropping_a_gate_does_not_parse_qasm3(gui, ready, qasm3_parses) -> None:
    """面板每次改電路都會重寫 QASM。連匯出的文字也解析的話，100 個閘的電路每放一個閘就停約 0.2 秒。"""
    canvas(gui).drop_gate("h", column=0, qubit=0)
    assert "h q[0];" in panel(gui, "code.view").qasm_edit.toPlainText()
    assert qasm3_parses == []


def test_applying_a_qasm3_edit_parses_the_text_only_once(gui, ready, qasm3_parses) -> None:
    """使用者打的文字一定要解析，但一次就夠。曾經要 4 次，改一行就多停三倍的時間。"""
    code = panel(gui, "code.view")
    code.qasm_edit.setPlainText(BELL_QASM)
    assert code.flush_pending()
    assert gates(gui) == ["h", "cx"]
    assert qasm3_parses == [BELL_QASM]
