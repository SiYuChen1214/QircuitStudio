"""換主題（語法上色重畫）不能被當成「使用者改了 QASM」：電路不能因此變成「已修改」。

實測：在使用者的資料上切換到「報告」工作區（會自動換成紙本主題）再切回來，標題列出現 *、
關閉時跳出「尚未儲存的變更」。原因是上色只改格式、文字沒變，但編輯器照樣發出 textChanged，
程式碼面板 0.5 秒後就把一模一樣的 QASM 重新匯入成一次編輯。"""

from __future__ import annotations

import pytest

from qcs.app.edits import AddOperation
from qcs.app.project import import_qasm_text
from qcs.gui.panels.code_panel import APPLY_DELAY_MS

pytestmark = pytest.mark.gui


def _saved_circuit(gui, qapp):
    ctx = gui.ctx
    ctx.qiskit_ready = True
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("cx", (0, 1)))
    ctx.document.saved_revision = ctx.document.revision  # 當作剛存檔
    panel = gui.window.docking.docks["code.view"].widget()
    panel.refresh()
    qapp.processEvents()
    return ctx, panel


@pytest.mark.parametrize("theme", ["paper", "high-contrast-light", "high-contrast-dark"])
def test_changing_the_theme_does_not_count_as_editing_the_qasm(gui, qapp, qtbot, theme) -> None:
    ctx, _panel = _saved_circuit(gui, qapp)
    revision = ctx.document.revision
    ctx.settings.set("appearance.theme", theme)
    qtbot.wait(APPLY_DELAY_MS * 2)
    assert ctx.document.revision == revision
    assert not ctx.document.dirty


def test_switching_to_the_report_workspace_and_back_keeps_the_circuit_unmodified(
    gui, qapp, qtbot
) -> None:
    ctx, _panel = _saved_circuit(gui, qapp)
    workspaces = ctx.services["workspaces"]
    workspaces.switch("builtin.report")  # 這個工作區會換成紙本主題
    qtbot.wait(APPLY_DELAY_MS * 2)
    workspaces.switch("builtin.edit")  # 切回來：主題還原
    qtbot.wait(APPLY_DELAY_MS * 2)
    assert not ctx.document.dirty


def test_typing_in_the_qasm_editor_still_applies(gui, qapp, qtbot) -> None:
    ctx, panel = _saved_circuit(gui, qapp)
    text = panel.qasm_edit.toPlainText().replace("h q[0];", "x q[0];")
    panel.qasm_edit.setPlainText(text)  # 就像使用者改了文字
    qtbot.waitUntil(lambda: ctx.document.model.operations[0].gate == "x", timeout=3000)
    assert ctx.document.dirty


def test_importing_the_same_circuit_is_not_an_edit(gui, qapp) -> None:
    ctx, panel = _saved_circuit(gui, qapp)
    revision, undo = ctx.document.revision, ctx.document.can_undo
    import_qasm_text(ctx, panel.qasm_edit.toPlainText())
    assert ctx.document.revision == revision
    assert not ctx.document.dirty
    assert ctx.document.can_undo == undo
