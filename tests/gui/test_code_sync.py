"""選取閘 ↔ 程式碼對應行。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QLineEdit, QWidget

from qcs.app.edits import AddOperation, SetCondition
from qcs.gui.canvas.view import CircuitView
from qcs.gui.panels.code_panel import CodePanel

pytestmark = pytest.mark.gui

Key = Qt.Key
SHIFT = Qt.KeyboardModifier.ShiftModifier


def _code_panel(gui):
    return gui.window.docking.docks["code.view"].widget()


def test_selecting_a_gate_highlights_its_qasm_line_and_clicking_the_line_selects_it(
    gui, qapp
) -> None:
    ctx = gui.ctx
    ctx.qiskit_ready = True
    first, second = AddOperation("h", (0,)), AddOperation("x", (1,))
    ctx.document.execute(first)
    ctx.document.execute(second)
    panel = _code_panel(gui)
    panel.refresh()
    qapp.processEvents()
    ctx.selection.set({second.created_id})
    extras = panel.qasm_edit.extraSelections()
    assert len(extras) == 1
    assert extras[0].cursor.block().text().strip().startswith("x ")
    ctx.selection.clear()
    assert panel.qasm_edit.extraSelections() == []
    # 反方向：游標移到 h 那一行（編輯器要有焦點才算使用者操作）
    panel.qasm_edit.setFocus()
    qapp.processEvents()
    if panel.qasm_edit.hasFocus():
        block = next(b for b in iter_blocks(panel.qasm_edit) if b.text().strip().startswith("h "))
        cursor = panel.qasm_edit.textCursor()
        cursor.setPosition(block.position())
        panel.qasm_edit.setTextCursor(cursor)
        assert ctx.selection.ids == {first.created_id}


def iter_blocks(edit):
    block = edit.document().begin()
    while block.isValid():
        yield block
        block = block.next()


def test_selecting_a_gate_also_highlights_the_line_in_the_qiskit_code(gui, qapp) -> None:
    ctx = gui.ctx
    ctx.qiskit_ready = True
    plain, conditional = AddOperation("h", (0,)), AddOperation("x", (1,))
    ctx.document.execute(plain)
    ctx.document.execute(conditional)
    ctx.document.execute(SetCondition(conditional.created_id, (0, 1)))
    panel = _code_panel(gui)
    panel.refresh()
    qapp.processEvents()
    edit = panel.qiskit_edit
    ctx.selection.set({plain.created_id})
    texts = [e.cursor.block().text().strip() for e in edit.extraSelections()]
    assert texts == ["qc.h(0)"]
    ctx.selection.set({conditional.created_id})  # 有條件的閘：with 那一行和閘本身那一行都標
    texts = [e.cursor.block().text().strip() for e in edit.extraSelections()]
    assert len(texts) == 2 and texts[0].startswith("with qc.if_test(") and texts[1] == "qc.x(1)"
    ctx.selection.clear()
    assert edit.extraSelections() == []


# ── 正在用的編輯器：游標留在使用者放的地方 ───────────────
@pytest.fixture
def code(themed, qtbot) -> CodePanel:
    """單獨一個程式碼面板，電路是 H(q0)、X(q1)、Z(q0)。"""
    ctx = themed.ctx
    ctx.qiskit_ready = True
    for gate, qubit in (("h", 0), ("x", 1), ("z", 0)):
        ctx.document.execute(AddOperation(gate, (qubit,)))
    panel = CodePanel(ctx)
    qtbot.addWidget(panel)
    panel.resize(480, 400)
    panel.show()
    return panel


def work_in(panel, edit, qtbot) -> None:
    """切到這一份程式碼，鍵盤焦點放進去。"""
    panel.tabs.setCurrentWidget(edit)
    panel.window().activateWindow()
    edit.setFocus()
    qtbot.waitUntil(edit.hasFocus)


def click_end_of(edit, line: str) -> None:
    """用滑鼠點某一行的行尾（文字右邊一點的空白）。"""
    end = QTextCursor(next(b for b in iter_blocks(edit) if b.text().strip() == line))
    end.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    at = edit.cursorRect(end).center() + QPoint(8, 0)
    QTest.mouseClick(edit.viewport(), Qt.MouseButton.LeftButton, pos=at)


def cursor_at_end_of(edit, line: str) -> None:
    """游標放在行尾、那一行的閘已選取。多按一次 End，點擊本身有沒有問題都不影響後面要測的事。"""
    click_end_of(edit, line)
    QTest.keyClick(edit, Key.Key_End)


def left_of_cursor(edit) -> str:
    cursor = edit.textCursor()
    return cursor.block().text()[: cursor.positionInBlock()]


def selected_gates(ctx) -> list[str]:
    return [op.gate for op in ctx.document.model.operations if op.id in ctx.selection.ids]


qasm_editors = pytest.mark.parametrize("name", ["qasm_edit", "qasm2_edit"])


@qasm_editors
def test_clicking_the_end_of_a_line_leaves_the_cursor_there(code, qtbot, name) -> None:
    edit = getattr(code, name)
    work_in(code, edit, qtbot)
    click_end_of(edit, "x q[1];")
    assert left_of_cursor(edit) == "x q[1];"
    assert selected_gates(code.ctx) == ["x"]
    assert [e.cursor.block().text() for e in edit.extraSelections()] == ["x q[1];"]


def test_clicking_a_line_still_moves_the_other_editors_to_that_gate(code, qtbot) -> None:
    work_in(code, code.qasm_edit, qtbot)
    click_end_of(code.qasm_edit, "x q[1];")
    others = (code.qasm2_edit, code.qiskit_circuit_edit, code.qiskit_edit)
    lines = [edit.textCursor().block().text().strip() for edit in others]
    assert lines == ["x q[1];", "qc.x(1)", "qc.x(1)"]


@qasm_editors
def test_typing_goes_on_after_the_new_line_is_applied(code, qtbot, name) -> None:
    edit = getattr(code, name)
    work_in(code, edit, qtbot)
    cursor_at_end_of(edit, "z q[0];")
    QTest.keyClick(edit, Key.Key_Return)
    QTest.keyClicks(edit, "s q[1];")
    qtbot.waitUntil(lambda: len(code.ctx.document.model.operations) == 4, timeout=5000)
    QTest.keyClicks(edit, "//")
    assert edit.textCursor().block().text() == "s q[1];//"


def rewrite_the_line(edit) -> None:
    for _ in "1];":
        QTest.keyClick(edit, Key.Key_Backspace)
    QTest.keyClicks(edit, "0];")


def paste_more_lines(edit) -> None:
    edit.insertPlainText("\ns q[0];\nt q[1];")


def delete_the_line(edit) -> None:
    QTest.keyClick(edit, Key.Key_Home, SHIFT)
    QTest.keyClick(edit, Key.Key_Backspace)
    QTest.keyClick(edit, Key.Key_Backspace)


def comment_out_the_line(edit) -> None:
    QTest.keyClick(edit, Key.Key_Home)
    QTest.keyClicks(edit, "//")


@pytest.mark.parametrize(
    "change", [rewrite_the_line, paste_more_lines, delete_the_line, comment_out_the_line]
)
def test_applying_the_text_does_not_move_the_cursor(code, qtbot, change) -> None:
    """套用後閘會重新編號，選取的閘可能換成別的行的，那時也不能把游標拉過去。"""
    edit, document = code.qasm_edit, code.ctx.document
    work_in(code, edit, qtbot)
    cursor_at_end_of(edit, "x q[1];")
    change(edit)
    position, revision = edit.textCursor().position(), document.revision
    code.apply_pending()
    assert document.revision > revision  # 真的套用了
    assert edit.textCursor().position() == position


def test_switching_windows_before_the_text_is_applied_keeps_the_cursor(code, qtbot) -> None:
    """打完馬上切去看別的視窗，套用時編輯器沒有焦點；回來還是接著打。"""
    edit = code.qasm_edit
    work_in(code, edit, qtbot)
    cursor_at_end_of(edit, "x q[1];")
    rewrite_the_line(edit)
    other = QWidget()
    qtbot.addWidget(other)
    other.show()
    other.activateWindow()
    qtbot.waitUntil(lambda: not edit.hasFocus())
    code.apply_pending()
    code.activateWindow()
    qtbot.waitUntil(edit.hasFocus)
    assert left_of_cursor(edit) == "x q[0];"


def test_changing_the_theme_from_a_dialog_keeps_the_cursor(code, qtbot) -> None:
    """命令面板執行命令時，焦點還在對話框裡；關掉之後會回到編輯器。"""
    edit = code.qasm_edit
    work_in(code, edit, qtbot)
    cursor_at_end_of(edit, "x q[1];")
    dialog = QDialog(code)
    field = QLineEdit(dialog)
    dialog.show()
    dialog.activateWindow()
    qtbot.waitUntil(field.hasFocus)
    code.ctx.settings.set("appearance.theme", "paper")
    dialog.close()
    code.activateWindow()
    qtbot.waitUntil(edit.hasFocus)
    assert left_of_cursor(edit) == "x q[1];"


def test_text_can_be_selected_across_several_gates(code, qtbot) -> None:
    edit = code.qasm_edit
    work_in(code, edit, qtbot)
    cursor_at_end_of(edit, "h q[0];")
    QTest.keyClick(edit, Key.Key_Down, SHIFT)
    QTest.keyClick(edit, Key.Key_Down, SHIFT)
    assert edit.textCursor().selectedText().split("\u2029") == ["", "x q[1];", "z q[0];"]


def test_clicking_the_second_line_of_a_conditional_gate_stays_on_it(code, qtbot) -> None:
    """有條件的閘在 Qiskit 程式碼裡是兩行（with 和閘本身），兩行都算在那個閘的行上。"""
    x = code.ctx.document.model.operations[1]
    code.ctx.document.execute(SetCondition(x.id, (0, 1)))
    edit = code.qiskit_circuit_edit
    work_in(code, edit, qtbot)
    click_end_of(edit, "qc.x(1)")
    assert left_of_cursor(edit).strip() == "qc.x(1)"
    assert len(edit.extraSelections()) == 2


def test_selecting_another_gate_moves_the_editor_in_use_to_its_line(code, qtbot) -> None:
    """游標不在那個閘的行上：和以前一樣移過去。"""
    edit = code.qasm_edit
    work_in(code, edit, qtbot)
    cursor_at_end_of(edit, "h q[0];")
    code.ctx.selection.set({code.ctx.document.model.operations[2].id})
    assert edit.textCursor().block().text() == "z q[0];"
    assert edit.textCursor().atBlockStart()


def click_gate(canvas, op_id: int, qtbot) -> None:
    """在電路畫布上用滑鼠點一個閘。"""
    canvas.window().activateWindow()
    qtbot.waitUntil(canvas.isActiveWindow)
    gate = canvas.scene_.op_items[op_id][0]
    canvas.ensureVisible(gate)
    at = canvas.mapFromScene(gate.sceneBoundingRect().center())
    qtbot.waitUntil(lambda: canvas.op_at(at) == op_id)  # 剛放上去的閘還在淡入，點不到
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=at)


def test_selecting_a_gate_on_the_canvas_scrolls_every_editor_to_its_line(gui, qtbot) -> None:
    """就算剛剛還在用這個編輯器、游標停在同一行、畫面捲到別處，點畫布上的閘也要捲回那一行。"""
    ctx, panel = gui.ctx, _code_panel(gui)
    gui.window.resize(1280, 720)
    ctx.qiskit_ready = True
    for gate in ["h"] * 20 + ["x"] + ["h"] * 20:
        ctx.document.execute(AddOperation(gate, (0,)))
    x = ctx.document.model.operations[20].id
    for edit in (panel.qasm_edit, panel.qasm2_edit, panel.qiskit_circuit_edit, panel.qiskit_edit):
        work_in(panel, edit, qtbot)
        line = next(b for b in iter_blocks(edit) if b.text().strip() in ("x q[0];", "qc.x(0)"))
        cursor = QTextCursor(line)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        edit.setTextCursor(cursor)
        ctx.selection.clear()
        edit.verticalScrollBar().setValue(0)
        assert not edit.viewport().rect().contains(edit.cursorRect())
        click_gate(ctx.services["canvas_view"], x, qtbot)
        assert ctx.selection.ids == {x}
        assert [e.cursor.block() for e in edit.extraSelections()] == [line]
        assert edit.textCursor().position() == line.position()
        assert edit.viewport().rect().contains(edit.cursorRect())


def test_a_code_panel_in_its_own_window_follows_the_canvas_too(code, qtbot) -> None:
    """面板拉到主視窗外面時，那個視窗記得的焦點一直是編輯器，但使用者已經改用畫布了。"""
    ctx, edit = code.ctx, code.qasm_edit
    canvas = CircuitView(ctx)
    qtbot.addWidget(canvas)
    canvas.show()
    work_in(code, edit, qtbot)
    cursor_at_end_of(edit, "x q[1];")
    ctx.selection.clear()
    click_gate(canvas, ctx.document.model.operations[1].id, qtbot)
    assert selected_gates(ctx) == ["x"]
    assert edit.textCursor().block().text() == "x q[1];"
    assert edit.textCursor().atBlockStart()
