"""選取閘 ↔ 程式碼對應行。"""

from __future__ import annotations

import pytest

from qcs.app.edits import AddOperation

pytestmark = pytest.mark.gui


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
    from qcs.app.edits import SetCondition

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
