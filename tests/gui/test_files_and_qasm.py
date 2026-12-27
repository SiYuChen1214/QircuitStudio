"""第 2 階段第 2 批的介面測試：檔案命令、未存檔提示、視窗標題、可編輯的 QASM。"""

from __future__ import annotations

import pytest
from PySide6.QtGui import QKeySequence, QTextCursor

from qcs.app.physics_model import model_of
from qcs.app.step_inspector import inspector_of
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
