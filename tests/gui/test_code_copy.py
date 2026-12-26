"""在「程式碼」面板按 Ctrl+C：選了文字就複製文字，沒有選取文字才複製電路上選取的閘。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation

pytestmark = pytest.mark.gui

BEFORE = "原本在剪貼簿裡的字"


def _open_code(gui, qtbot, name: str):
    """切到這一份程式碼，鍵盤焦點放進去。電路是 rx 和 z，選取的是 z。"""
    ctx = gui.ctx
    ctx.qiskit_ready = True
    z = AddOperation("z", (0,))
    for edit in (AddOperation("rx", (1,)), z):
        ctx.document.execute(edit)
    panel = gui.window.docking.docks["code.view"].widget()
    editor = getattr(panel, name)
    panel.tabs.setCurrentWidget(editor)
    gui.window.activateWindow()
    editor.setFocus()
    qtbot.waitUntil(editor.hasFocus)
    ctx.selection.set({z.created_id})  # 程式碼會捲到 qc.z(0) 那一行
    QApplication.clipboard().setText(BEFORE)
    return editor


def _drag_over(editor, text: str) -> None:
    """用滑鼠從頭拖到尾，選取這段文字。"""
    caret = editor.document().find(text)
    end = editor.cursorRect(caret).center()
    caret.setPosition(caret.selectionStart())
    start = editor.cursorRect(caret).center()
    QTest.mousePress(editor.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(editor.viewport(), end)
    QTest.mouseRelease(editor.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert editor.textCursor().selectedText() == text


def _press_ctrl_c(widget) -> None:
    QTest.keyClick(widget, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)


def _copied_gates(gui) -> list[str]:
    return [item[0] for item in gui.ctx.clipboard]


@pytest.mark.parametrize("name", ["qiskit_circuit_edit", "qiskit_edit"])
def test_ctrl_c_copies_the_text_selected_in_the_qiskit_code(gui, qtbot, name) -> None:
    """以前那一行的閘跟著被選取，按鍵被「複製閘」接走，貼上時仍是舊內容。"""
    editor = _open_code(gui, qtbot, name)
    _drag_over(editor, "qc.z(0)")
    assert gui.ctx.selection.ids  # 沒有選取閘時 Ctrl+C 本來就正常，測不出這個問題
    _press_ctrl_c(editor)
    assert QApplication.clipboard().text() == "qc.z(0)"
    assert _copied_gates(gui) == []


def test_ctrl_c_in_the_code_without_selected_text_copies_the_gate(gui, qtbot) -> None:
    editor = _open_code(gui, qtbot, "qiskit_circuit_edit")
    _press_ctrl_c(editor)
    assert _copied_gates(gui) == ["z"]
    assert QApplication.clipboard().text() == BEFORE


def test_ctrl_c_on_the_canvas_copies_the_gate_even_if_text_is_still_selected(gui, qtbot) -> None:
    """看的是鍵盤焦點在哪裡，不是程式碼裡有沒有留著選取的文字。"""
    editor = _open_code(gui, qtbot, "qiskit_circuit_edit")
    _drag_over(editor, "qc.z(0)")
    canvas = gui.ctx.services["canvas_view"]
    canvas.setFocus()
    qtbot.waitUntil(canvas.hasFocus)
    _press_ctrl_c(canvas)
    assert _copied_gates(gui) == ["z"]
    assert QApplication.clipboard().text() == BEFORE
