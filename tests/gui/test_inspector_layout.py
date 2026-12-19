"""閘屬性在窄欄位裡保持清楚的層級與正確的空白狀態。"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication, QCheckBox, QFrame

from qcs.app.edits import AddOperation


def test_empty_inspector_hides_gate_controls_and_keeps_sections_aligned(gui) -> None:
    panel = gui.window.docking.docks["gate.inspector"].widget()
    panel.resize(320, 370)
    QApplication.processEvents()
    assert not panel.empty_title.isHidden()
    assert panel.unit_row.isHidden()
    assert panel.param_hint.isHidden()
    assert panel.gate_title.isHidden()
    gate = panel.findChild(QFrame, "InspectorGateSection")
    variables = panel.findChild(QFrame, "InspectorVariablesSection")
    assert gate.x() == variables.x() and gate.width() == variables.width()

    edit = AddOperation("rz", (0,))
    gui.ctx.document.execute(edit)
    gui.ctx.selection.set({edit.created_id})
    QApplication.processEvents()
    assert panel.empty_title.isHidden()
    assert not panel.unit_row.isHidden()
    assert not panel.gate_title.isHidden()

    previous = panel.edits[0]
    condition = panel.findChild(QCheckBox, "ConditionCheck")
    assert not condition.isHidden()
    gui.ctx.selection.set(set())
    # deleteLater 還沒執行也不應看見舊的欄位蓋住空白提示。
    assert previous.isHidden() and condition.isHidden()
    assert not panel.empty_hint.isHidden()
