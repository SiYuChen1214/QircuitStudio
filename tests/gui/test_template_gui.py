"""範本庫對話框、存成範本、LaTeX 匯出命令。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QInputDialog, QSpinBox

from qcs.core.templates import TEMPLATES
from qcs.gui.dialogs.template_dialog import TemplateDialog

pytestmark = pytest.mark.gui


def ops(gui):
    return gui.ctx.document.model.operations


def select(dialog: TemplateDialog, template_id: str) -> None:
    for row in range(dialog.list.count()):
        item = dialog.list.item(row)
        if item.data(Qt.ItemDataRole.UserRole) == template_id:
            dialog.list.setCurrentItem(item)
            return
    raise AssertionError(template_id)


def test_dialog_lists_every_template_with_a_description(gui) -> None:
    dialog = TemplateDialog(gui.ctx, gui.window)
    shown = {dialog.list.item(r).data(Qt.ItemDataRole.UserRole) for r in range(dialog.list.count())}
    assert {t.id for t in TEMPLATES} <= shown
    for template in TEMPLATES:
        if template.owner == "builtin":
            select(dialog, template.id)
            assert dialog.desc.text(), template.id
            assert dialog.title.text(), template.id


@pytest.mark.usefixtures("layout_font")
def test_the_list_is_wide_enough_for_the_longest_name(gui, monkeypatch) -> None:
    """名稱比清單寬時，選取框右邊的圓角會被切掉（英文的 Quantum Fourier transform (QFT)）。"""
    from qcs.gui.dialogs import template_dialog

    monkeypatch.setattr(
        template_dialog, "template_title", lambda _ctx, t: "Quantum Fourier transform (QFT) inverse"
    )
    dialog = TemplateDialog(gui.ctx, gui.window)
    dialog.show()
    assert dialog.list.sizeHintForColumn(0) <= dialog.list.viewport().width()
    dialog.reject()


def test_loading_a_parameterised_template_and_undo(gui) -> None:
    dialog = TemplateDialog(gui.ctx, gui.window)
    select(dialog, "grover")
    dialog.findChild(QSpinBox, "TemplateParam_n").setValue(4)
    dialog.findChild(QSpinBox, "TemplateParam_target").setValue(9)
    assert dialog.load_current()
    assert gui.ctx.document.model.num_qubits == 4
    assert sum(o.gate == "measure" for o in ops(gui)) == 4
    gui.ctx.run_command("edit.undo")
    assert gui.ctx.document.model.operations == []


def test_invalid_parameter_stays_in_dialog_with_a_message(gui) -> None:
    dialog = TemplateDialog(gui.ctx, gui.window)
    select(dialog, "grover")
    dialog.findChild(QSpinBox, "TemplateParam_n").setValue(2)
    dialog.findChild(QSpinBox, "TemplateParam_target").setValue(9)
    assert not dialog.load_current()
    assert "目標" in dialog.message.text()
    assert ops(gui) == []


def test_choice_parameter_uses_a_combo_box(gui) -> None:
    dialog = TemplateDialog(gui.ctx, gui.window)
    select(dialog, "deutsch_jozsa")
    combo = dialog.findChild(QComboBox, "TemplateParam_oracle")
    combo.setCurrentIndex(0)
    assert dialog.values()["oracle"] == 0


def test_save_current_circuit_as_template_then_load_and_delete(gui, monkeypatch, tmp_path) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("我的 Bell", True))
    monkeypatch.setattr(type(gui.ctx.paths), "templates_dir", property(lambda self: tmp_path))
    try:
        assert gui.ctx.run_command("template.save_current")
        assert (tmp_path / "我的 Bell.qcs.json").exists()
        gui.ctx.run_command("circuit.clear")
        dialog = TemplateDialog(gui.ctx, gui.window)
        select(dialog, "user.我的 Bell")
        assert dialog.delete_button.isVisibleTo(dialog)
        assert dialog.load_current()
        assert [o.gate for o in ops(gui)] == ["h", "cx"]
        dialog = TemplateDialog(gui.ctx, gui.window)
        select(dialog, "user.我的 Bell")
        dialog.delete_current()
        assert "user.我的 Bell" not in TEMPLATES
    finally:
        TEMPLATES.unregister_owner("user")


def test_export_latex_writes_a_tex_file(gui, tmp_path) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    target = tmp_path / "bell.tex"
    gui.window.files.pick_save_path = lambda *a, **k: target
    assert gui.ctx.run_command("file.export_latex")
    assert r"\Qcircuit" in Path(target).read_text(encoding="utf-8")


def test_export_conditional_latex_without_console(gui, tmp_path, monkeypatch) -> None:
    import sys

    gui.ctx.load_template("teleport")
    target = tmp_path / "量子遙傳.tex"
    gui.window.files.pick_save_path = lambda *a, **k: target
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", None)
        patch.setattr(sys, "stderr", None)
        assert gui.ctx.run_command("file.export_latex")
        assert sys.stdout is sys.stderr is None
    text = target.read_text(encoding="utf-8")
    assert r"\Qcircuit" in text and r"\meter" in text and "If_else" in text


def test_save_template_confirms_only_exact_name_and_preserves_other_files(
    gui, monkeypatch, tmp_path
):
    from PySide6.QtWidgets import QMessageBox

    from qcs.app.edits import AddOperation
    from qcs.gui.widgets import hold_confirm

    monkeypatch.setattr(type(gui.ctx.paths), "templates_dir", property(lambda self: tmp_path))
    names = iter(("AB", "A:B", "AB", "AB"))
    monkeypatch.setattr(QInputDialog, "getText", lambda *args, **kw: (next(names), True))
    warnings = []
    decisions = iter((False, True))
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    monkeypatch.setattr(hold_confirm, "_run_dialog", lambda dlg: next(decisions))
    try:
        gui.ctx.run_command("template.load.bell.phi_plus")
        assert gui.ctx.run_command("template.save_current")
        path = tmp_path / "AB.qcs.json"
        before = path.read_bytes()
        gui.ctx.document.execute(AddOperation("x", (0,)))
        assert gui.ctx.run_command("template.save_current")
        assert len(warnings) == 1 and path.read_bytes() == before
        assert gui.ctx.run_command("template.save_current")
        assert path.read_bytes() == before
        assert gui.ctx.run_command("template.save_current")
        assert path.read_bytes() != before and [
            op.gate for op in TEMPLATES.get("user.AB").build().operations
        ] == ["h", "cx", "x"]
    finally:
        TEMPLATES.unregister_owner("user")
