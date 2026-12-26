"""主視窗唯讀文字框、可選取 QLabel 與 DataTable 的 Ctrl+C 行為。

- 唯讀 QPlainTextEdit / QTextEdit / QLineEdit 與可選取 QLabel：有選字時複製文字，沒選字時複製選取的閘。
- DataTable：有焦點且選取列時複製該列為 Tab 分隔文字（TSV），未選列或焦點在畫布時複製選取的閘。
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit

from qcs.app.edits import AddOperation
from qcs.gui.widgets.data_table import NUMBER, TEXT, DataTable

pytestmark = pytest.mark.gui

BEFORE = "原本在剪貼簿裡的字"


def _select_gate_and_reset_clipboard(gui) -> None:
    gate = AddOperation("z", (0,))
    gui.ctx.document.execute(gate)
    gui.ctx.selection.set({gate.created_id})
    gui.ctx.clipboard = []
    QApplication.clipboard().setText(BEFORE)


def _press_ctrl_c(widget) -> None:
    QTest.keyClick(widget, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)


def _copied_gates(gui) -> list[str]:
    return [item[0] for item in gui.ctx.clipboard]


def test_readonly_plain_text_edit_copies_selected_text_and_falls_back_to_gate(gui, qtbot) -> None:
    _select_gate_and_reset_clipboard(gui)
    gui.window.docking.show_panel("results.transpile")
    panel = gui.window.docking.docks["results.transpile"].widget()
    report = panel.findChild(QPlainTextEdit)
    assert report is not None and report.isReadOnly()
    report.setPlainText("depth=3 two_qubit=1")
    report.show()
    gui.window.activateWindow()
    report.setFocus()
    qtbot.waitUntil(report.hasFocus)

    cursor = report.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(7, cursor.MoveMode.KeepAnchor)
    report.setTextCursor(cursor)
    assert report.textCursor().selectedText() == "depth=3"

    _press_ctrl_c(report)
    assert QApplication.clipboard().text() == "depth=3"
    assert _copied_gates(gui) == []

    # 取消選取文字後，Ctrl+C 維持複製選取的閘
    QApplication.clipboard().setText(BEFORE)
    cursor.clearSelection()
    report.setTextCursor(cursor)
    _press_ctrl_c(report)
    assert _copied_gates(gui) == ["z"]
    assert QApplication.clipboard().text() == BEFORE


def test_selectable_qlabel_copies_selected_text_and_falls_back_to_gate(gui, qtbot) -> None:
    _select_gate_and_reset_clipboard(gui)
    gui.window.docking.show_panel("results.info")
    panel = gui.window.docking.docks["results.info"].widget()
    selectable = [
        lbl
        for lbl in panel.findChildren(QLabel)
        if bool(lbl.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse)
    ]
    assert selectable, "expected selectable QLabel in quantum info panel"
    label = selectable[0]
    label.setText("0.9876")
    for w in (label, label.parentWidget()):
        if w is not None:
            w.show()
    gui.window.activateWindow()
    label.setFocus()
    qtbot.waitUntil(label.hasFocus)
    label.setSelection(0, 6)
    assert label.selectedText() == "0.9876"

    _press_ctrl_c(label)
    assert QApplication.clipboard().text() == "0.9876"
    assert _copied_gates(gui) == []

    # 沒選字時照舊複製閘
    QApplication.clipboard().setText(BEFORE)
    label.setSelection(0, 0)
    _press_ctrl_c(label)
    assert _copied_gates(gui) == ["z"]
    assert QApplication.clipboard().text() == BEFORE


def test_data_table_ctrl_c_copies_selected_row_as_tsv_and_respects_hidden_columns(
    gui, qtbot
) -> None:
    _select_gate_and_reset_clipboard(gui)
    table = DataTable(
        gui.ctx,
        "TestCopyTable",
        [("狀態", TEXT), ("隱藏", TEXT), ("振幅", NUMBER), ("機率", NUMBER)],
    )
    table.setParent(gui.window)
    table.setRowCount(2)
    table.put(0, 0, "|00⟩")
    table.put(0, 1, "secret")
    table.put(0, 2, "-0.7071")
    table.put(0, 3, "50.0%")
    table.put(1, 0, "|11⟩")
    table.put(1, 1, "secret2")
    table.put(1, 2, "0.7071")
    table.put(1, 3, "50.0%")
    table.setColumnHidden(1, True)
    table.fit()
    table.show()

    gui.window.activateWindow()
    table.setFocus()
    qtbot.waitUntil(table.hasFocus)

    # 選取第 0 列：複製可見欄位為 TSV（負號保留 ASCII -），且不觸發複製閘
    table.selectRow(0)
    _press_ctrl_c(table)
    assert QApplication.clipboard().text() == "|00⟩\t-0.7071\t50.0%"
    assert _copied_gates(gui) == []

    # 取消選取列：焦點在表格但無選列時維持複製閘
    QApplication.clipboard().setText(BEFORE)
    table.clearSelection()
    _press_ctrl_c(table)
    assert _copied_gates(gui) == ["z"]
    assert QApplication.clipboard().text() == BEFORE

    # 焦點回到畫布：即使表格仍有選列，Ctrl+C 仍複製閘
    gui.ctx.clipboard = []
    QApplication.clipboard().setText(BEFORE)
    table.selectRow(1)
    canvas = gui.ctx.services["canvas_view"]
    canvas.setFocus()
    qtbot.waitUntil(canvas.hasFocus)
    _press_ctrl_c(canvas)
    assert _copied_gates(gui) == ["z"]
    assert QApplication.clipboard().text() == BEFORE
    table.deleteLater()
