"""程式碼面板：語法上色、展開、選取高亮不蓋掉語法顏色。"""

from __future__ import annotations

import pytest

from qcs.app.edits import AddOperation

pytestmark = pytest.mark.gui


def _code(gui):
    return gui.window.docking.docks["code.view"].widget()


def test_syntax_highlighter_colors_keywords_numbers_and_comments(gui, qapp) -> None:
    gui.ctx.qiskit_ready = True
    gui.ctx.document.execute(AddOperation("rx", (0,)))
    panel = _code(gui)
    panel.refresh()
    qapp.processEvents()
    formats = {}
    for edit, language in ((panel.qasm_edit, "qasm"), (panel.qiskit_edit, "python")):
        doc = edit.document()
        colors = set()
        block = doc.begin()
        while block.isValid():
            for span in block.layout().formats():
                colors.add(span.format.foreground().color().name())
            block = block.next()
        formats[language] = colors
    assert len(formats["qasm"]) >= 2 and len(formats["python"]) >= 2  # 不只一種顏色＝有上色


def test_selected_line_highlight_uses_background_only(gui, qapp) -> None:
    from PySide6.QtCore import Qt

    gui.ctx.qiskit_ready = True
    op = AddOperation("h", (0,))
    gui.ctx.document.execute(op)
    panel = _code(gui)
    panel.refresh()
    gui.ctx.selection.set({op.created_id})
    extras = panel.qasm_edit.extraSelections()
    assert extras
    for sel in extras:
        assert sel.format.background().style() != Qt.BrushStyle.NoBrush  # 有背景色
        assert (
            sel.format.foreground().style() == Qt.BrushStyle.NoBrush
        )  # 沒指定文字色，語法顏色才不會被蓋掉


def test_code_panel_expands_and_restores(gui, qapp) -> None:
    gui.window.resize(1400, 900)
    gui.window.show()
    qapp.processEvents()
    docking = gui.window.docking
    area = docking.docks["code.view"].dockAreaWidget()
    splitter = area.parentWidget()
    while not hasattr(splitter, "sizes"):
        splitter = splitter.parentWidget()
    before = splitter.sizes()
    index = splitter.indexOf(area)
    assert gui.ctx.run_command("view.toggle_code_max")
    qapp.processEvents()
    assert splitter.sizes()[index] > before[index]
    assert gui.ctx.run_command("view.toggle_code_max")
    qapp.processEvents()
    assert splitter.sizes() == before


def test_adjacent_condition_labels_do_not_overlap(gui, qapp) -> None:
    """相鄰的有條件的閘，標籤會碰在一起時要錯開，不能疊字。"""
    from PySide6.QtWidgets import QGraphicsSimpleTextItem

    from qcs.app.edits import SetCondition
    from qcs.gui.canvas.view import CircuitView

    ctx = gui.ctx
    for q in (0, 0, 0):
        edit = AddOperation("x", (q,))
        ctx.document.execute(edit)
        ctx.document.execute(SetCondition(edit.created_id, (0, 1)))
    view = gui.window.docking.docks["circuit.canvas"].widget().findChild(CircuitView)
    qapp.processEvents()
    badges = [
        i
        for i in view.scene().items()
        if isinstance(i, QGraphicsSimpleTextItem) and i.text().startswith("if ")
    ]
    assert len(badges) == 3
    rects = [i.sceneBoundingRect() for i in badges]
    for a in range(3):
        for b in range(a + 1, 3):
            assert not rects[a].intersects(rects[b]), (rects[a], rects[b])
