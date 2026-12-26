"""選取閘 ↔ 程式碼對應行。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

from qcs.app.edits import AddOperation, RemoveOperations, SetCondition

pytestmark = pytest.mark.gui


def _code_panel(gui):
    return gui.window.docking.docks["code.view"].widget()


def _editor_in_use(gui, qtbot, name: str = "qasm_edit"):
    """使用者正在用的編輯器（有鍵盤焦點）。電路依序是 rx（編號 2）和 z（編號 3）。"""
    ctx = gui.ctx
    ctx.qiskit_ready = True
    removed = AddOperation("h", (0,))
    for edit in (removed, AddOperation("rx", (1,)), AddOperation("z", (0,))):
        ctx.document.execute(edit)
    ctx.document.execute(RemoveOperations((removed.created_id,)))
    gui.window.resize(1920, 1080)
    panel = _code_panel(gui)
    editor = getattr(panel, name)
    panel.tabs.setCurrentWidget(editor)
    gui.window.activateWindow()
    editor.setFocus()
    qtbot.waitUntil(editor.hasFocus)
    return editor


def _caret_in(edit, line: str, after: str) -> QTextCursor:
    """開頭是 line 的那一行裡，緊接在 after 後面的位置。"""
    block = next(b for b in iter_blocks(edit) if b.text().startswith(line))
    cursor = QTextCursor(block)
    cursor.setPosition(block.position() + block.text().index(after) + len(after))
    return cursor


def _state(gui, edit) -> tuple[str, list[str], list[str]]:
    """（游標前面的字、選取的閘、標示的行）"""
    caret, ctx = edit.textCursor(), gui.ctx
    gates = [op.gate for op in ctx.document.model.operations if op.id in ctx.selection.ids]
    marked = [extra.cursor.block().text() for extra in edit.extraSelections()]
    return caret.block().text()[: caret.positionInBlock()], gates, marked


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


def test_clicking_in_a_gate_line_leaves_the_caret_where_the_user_clicked(gui, qtbot) -> None:
    """以前第一次點，游標會跑到行首，要再點一次。"""
    edit = _editor_in_use(gui, qtbot)
    spot = edit.cursorRect(_caret_in(edit, "rx", after="pi/2")).center()
    QTest.mouseClick(edit.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    assert _state(gui, edit) == ("rx(pi/2", ["rx"], ["rx(pi/2) q[1];"])


def test_clicking_the_second_line_of_a_conditional_gate_stays_on_it(gui, qtbot) -> None:
    """有條件的閘在 Qiskit 程式碼裡佔兩行。以前點第二行，游標會跑到第一行的開頭。"""
    edit = _editor_in_use(gui, qtbot, "qiskit_circuit_edit")
    gate = AddOperation("x", (1,))
    gui.ctx.document.execute(gate)
    gui.ctx.document.execute(SetCondition(gate.created_id, (0, 1)))
    spot = edit.cursorRect(_caret_in(edit, "    qc.x", after="qc.x")).center()
    QTest.mouseClick(edit.viewport(), Qt.MouseButton.LeftButton, pos=spot)
    assert _state(gui, edit)[0] == "    qc.x"


def test_typing_goes_on_at_the_caret_after_a_new_line_is_applied(gui, qtbot) -> None:
    """以前新的閘套用後，打第一個字就選取它，第二個字起插到行首。"""
    edit = _editor_in_use(gui, qtbot)
    edit.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClicks(edit, "x q[0];")
    _code_panel(gui).apply_pending()
    QTest.keyClicks(edit, " // flip")
    assert edit.toPlainText().endswith("\nx q[0]; // flip")


@pytest.mark.parametrize("switch_window", [False, True])  # 停手半秒才套用，這時可能已經切到別的視窗
def test_applying_an_edited_line_keeps_the_caret_and_the_gate_on_that_line(
    gui, qtbot, switch_window
) -> None:
    """套用後閘的編號會重排。以前照舊編號標示，游標和選取都跑到下一行的 z。"""
    edit = _editor_in_use(gui, qtbot)
    gui.ctx.selection.set({gui.ctx.document.model.operations[0].id})
    edit.setTextCursor(_caret_in(edit, "rx", after="pi/2"))
    QTest.keyClicks(edit, "0")
    if switch_window:
        other = QWidget()
        qtbot.addWidget(other)
        other.show()
        other.activateWindow()
        qtbot.waitUntil(lambda: not edit.hasFocus())
    _code_panel(gui).apply_pending()
    assert [op.id for op in gui.ctx.document.model.operations] == [1, 2]
    assert _state(gui, edit) == ("rx(pi/20", ["rx"], ["rx(pi/20) q[1];"])


@pytest.mark.parametrize(
    ("name", "start", "end", "text"),
    [
        ("qasm_edit", "rx", "z", "(pi/2) q[1];\nz"),
        ("qiskit_circuit_edit", "qc.rx", "qc.z", "(pi/2, 1)\nqc.z"),
    ],
    ids=["qasm", "qiskit"],
)
def test_dragging_over_gate_lines_selects_the_text_in_between(
    gui, qtbot, name, start, end, text
) -> None:
    """以前拖到下一行，選取的起點就變成那一行的開頭，只選得到一行。"""
    edit = _editor_in_use(gui, qtbot, name)
    begin, finish = (
        edit.cursorRect(_caret_in(edit, line, after=line)).center() for line in (start, end)
    )
    QTest.mousePress(edit.viewport(), Qt.MouseButton.LeftButton, pos=begin)
    QTest.mouseMove(edit.viewport(), finish)
    QTest.mouseRelease(edit.viewport(), Qt.MouseButton.LeftButton, pos=finish)
    assert edit.textCursor().selection().toPlainText() == text


def test_applying_leaves_the_code_scrolled_to_where_the_user_is_looking(gui, qtbot) -> None:
    """打完字馬上捲去看別行，套用時不能把畫面拉回來。"""
    edit = _editor_in_use(gui, qtbot)
    for _ in range(60):
        gui.ctx.document.execute(AddOperation("x", (0,)))
    edit.setTextCursor(_caret_in(edit, "rx", after="pi/2"))
    QTest.keyClicks(edit, "0")
    edit.verticalScrollBar().setValue(30)
    _code_panel(gui).apply_pending()
    assert _code_panel(gui).message.text() == "已套用到電路"
    assert edit.verticalScrollBar().value() == 30


def test_selecting_a_gate_elsewhere_still_brings_its_line_into_view(gui, qtbot) -> None:
    edit = _editor_in_use(gui, qtbot)
    for _ in range(60):
        gui.ctx.document.execute(AddOperation("x", (0,)))
    last = AddOperation("s", (1,))
    gui.ctx.document.execute(last)
    gui.ctx.selection.set({last.created_id})
    assert edit.textCursor().block().text() == "s q[1];"
    assert edit.viewport().rect().contains(edit.cursorRect())
