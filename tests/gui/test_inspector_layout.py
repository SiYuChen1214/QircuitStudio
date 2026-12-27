"""閘屬性在窄欄位裡保持清楚的層級與正確的空白狀態。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QScrollArea,
    QSpinBox,
    QWidget,
)

from qcs.app.edits import AddOperation, AddQubit, SetCondition, SetVariable
from qcs.gui.panels.inspector import InspectorPanel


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


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("language", ["zh_TW", "en"])
@pytest.mark.parametrize("font_size", [14, 20])
def test_nothing_is_cut_off_in_the_default_column(themed, qtbot, language, font_size) -> None:
    """1280×720 的預設版面只留 241 px 給閘設定；橫向捲軸是關的，超出的部分看不到也捲不到。"""
    ctx = themed.ctx
    ctx.catalog.load(language)
    ctx.settings.set("appearance.font_size", font_size)
    panel = InspectorPanel(ctx)
    qtbot.addWidget(panel)
    panel.resize(241, 600)
    panel.show()
    area = panel.findChild(QScrollArea)
    cut_off = {}

    def check(state: str) -> None:
        for _ in range(3):  # 換欄位、重排、捲動區跟著調整
            QApplication.processEvents()
        extra = area.widget().width() - area.viewport().width()
        if extra > 0:
            cut_off[state] = extra

    while ctx.document.model.num_qubits < 3:
        ctx.document.execute(AddQubit())
    check("nothing selected")
    for gate, qubits in (("rx", (0,)), ("ccx", (0, 1, 2)), ("mcx", (0, 1, 2)), ("barrier", (0, 1)),
                         ("measure", (0,))):  # fmt: skip
        edit = AddOperation(gate, qubits)
        ctx.document.execute(edit)
        ctx.selection.set({edit.created_id})
        check(gate)
    ctx.document.execute(SetVariable("theta", 1.0))
    check("variable")
    assert not cut_off


def test_selecting_conditional_gate_does_not_open_standalone_window(gui) -> None:
    """選取已有條件的閘時，條件細節必須內嵌在屬性面板，不得開出獨立頂層視窗。"""
    panel = gui.window.docking.docks["gate.inspector"].widget()
    QApplication.processEvents()
    before_top = {w for w in QApplication.topLevelWidgets() if w.isVisible()}

    edit = AddOperation("x", (0,))
    gui.ctx.document.execute(edit)
    gui.ctx.document.execute(SetCondition(edit.created_id, (0, 1)))
    gui.ctx.selection.set({edit.created_id})
    QApplication.processEvents()

    after_top = {w for w in QApplication.topLevelWidgets() if w.isVisible()}
    assert after_top <= before_top

    details = panel.findChild(QWidget, "ConditionDetails")
    check = panel.findChild(QCheckBox, "ConditionCheck")
    bit_spin = panel.findChild(QSpinBox, "ConditionBitSpin")
    value_box = panel.findChild(QComboBox, "ConditionValueBox")
    assert details is not None and check is not None
    assert bit_spin is not None and value_box is not None
    assert not details.isWindow()
    assert details.window() is panel.window()
    assert check.isChecked()
    assert not details.isHidden()

    # 取消勾選立即就地收合，不應殘留任何獨立視窗。
    check.setChecked(False)
    QApplication.processEvents()
    details = panel.findChild(QWidget, "ConditionDetails")
    assert details is not None and details.isHidden()
    assert {w for w in QApplication.topLevelWidgets() if w.isVisible()} <= before_top

    # 重新勾選與重新選取條件閘，皆維持內嵌展開且無額外頂層視窗。
    panel.findChild(QCheckBox, "ConditionCheck").setChecked(True)
    QApplication.processEvents()
    gui.ctx.selection.set(set())
    QApplication.processEvents()
    gui.ctx.selection.set({edit.created_id})
    QApplication.processEvents()

    details = panel.findChild(QWidget, "ConditionDetails")
    assert details is not None and not details.isHidden() and not details.isWindow()
    assert {w for w in QApplication.topLevelWidgets() if w.isVisible()} <= before_top
