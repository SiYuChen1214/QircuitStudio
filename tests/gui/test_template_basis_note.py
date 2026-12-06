"""範本：對話框說明「只換電路」＋目前實驗設定＋建議基底；載入時直方圖切到建議基底，
而且不動實驗設定（實測：testers 以為範本帶了雜訊設定）。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from qcs.core.templates import TEMPLATES
from qcs.gui.dialogs.template_dialog import TemplateDialog

pytestmark = pytest.mark.gui


def select(dialog: TemplateDialog, template_id: str) -> None:
    for row in range(dialog.list.count()):
        item = dialog.list.item(row)
        if item.data(Qt.ItemDataRole.UserRole) == template_id:
            dialog.list.setCurrentItem(item)
            return
    raise AssertionError(template_id)


def histogram(gui):
    return gui.window.docking.docks["results.histogram"].widget()


def test_bell_phase_variants_recommend_the_x_basis() -> None:
    assert TEMPLATES.get("bell.phi_plus").basis == "Z"
    assert TEMPLATES.get("bell.phi_minus").basis == "X"
    assert TEMPLATES.get("bell.psi_minus").basis == "X"


def test_dialog_note_says_only_the_circuit_is_replaced(gui) -> None:
    dialog = TemplateDialog(gui.ctx, gui.window)
    select(dialog, "bell.phi_minus")
    text = dialog.note.text()
    assert "只會換掉電路" in text
    assert str(gui.ctx.settings.get("sim.shots")) in text
    assert "X 基底" in text


def test_dialog_note_without_recommendation_has_no_basis_sentence(gui) -> None:
    dialog = TemplateDialog(gui.ctx, gui.window)
    select(dialog, "grover")
    assert "建議看" not in dialog.note.text()


def test_loading_a_template_switches_histogram_basis_but_not_settings(gui) -> None:
    before = {k: gui.ctx.settings.get(k) for k in ("sim.shots", "sim.seed", "sim.noise_enabled")}
    panel = histogram(gui)
    assert panel._basis == "Z"
    gui.ctx.run_command("template.load.bell.phi_minus")
    assert panel._basis == "X"
    gui.ctx.run_command("template.load.bell.phi_plus")
    assert panel._basis == "Z"
    after = {k: gui.ctx.settings.get(k) for k in before}
    assert after == before


def test_template_without_basis_keeps_current_histogram_basis(gui) -> None:
    panel = histogram(gui)
    gui.ctx.run_command("template.load.bell.phi_minus")
    assert panel._basis == "X"
    gui.ctx.load_template("grover")
    assert panel._basis == "X"
