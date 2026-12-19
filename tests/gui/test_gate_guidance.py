"""閘說明與矩陣順序應和畫布及結果一致。"""

import numpy as np
from qiskit.circuit.library import CXGate

from qcs.app.edits import AddOperation, SetVariable
from qcs.core.gates import GATES
from qcs.core.gates.matrix import gate_matrix_text


def test_cx_tips_use_the_first_wire_as_the_left_digit(gui):
    gui.ctx.qiskit_ready = True
    gui.ctx.run_command("template.load.bell.phi_plus")
    view = gui.ctx.services["canvas_view"]
    op = gui.ctx.document.model.operations[-1]
    canvas = view.tooltip_for(op.id).splitlines()[-4:]
    palette = gate_matrix_text(GATES.get("cx")).splitlines()
    # 直接從 Qiskit 取原生矩陣，顯示的 |00⟩、|01⟩、|10⟩、|11⟩ 對應內部索引 0、2、1、3。
    native = CXGate().to_matrix()
    expected = native[np.ix_([0, 2, 1, 3], [0, 2, 1, 3])]
    for rows in (canvas, palette):
        displayed = np.array([row.split() for row in rows], dtype=float)
        np.testing.assert_array_equal(displayed, expected)
        assert displayed[3, 2] == 1  # |10⟩ → |11⟩


def test_gate_hints_follow_mode_in_the_palette_recent_row_and_canvas(gui, caplog):
    ctx = gui.ctx
    ctx.qiskit_ready = True
    ctx.run_command("template.load.bell.phi_plus")
    palette = gui.window.docking.docks["gates.palette"].widget()
    view = ctx.services["canvas_view"]
    h = ctx.document.model.operations[0]
    palette.note_used("h")
    tile = next(t for t in palette.tiles if t.spec.id == "h")
    recent = palette._recent_tiles[0]
    hint = ctx.tr("gate.hint.h")
    assert hint not in tile.tip_html()
    ctx.run_command("ui.mode.beginner")
    ctx.selection.set({h.id})
    inspector = gui.window.docking.docks["gate.inspector"].widget()
    assert not inspector.matrix_toggle.isHidden()
    assert inspector.matrix_text is None
    assert ctx.tr("inspector.matrix_hint") in view.tooltip_for(h.id)
    for item in (tile, recent):
        assert hint in item.tip_html() and "<pre" not in item.tip_html()
    for spec in GATES:
        if spec.owner == "builtin":
            assert ctx.gate_hint(spec.id), spec.id
    inspector.matrix_toggle.click()
    assert "0.71" in inspector.matrix_text.toPlainText()
    assert inspector.matrix_text.maximumHeight() == inspector.matrix_text.minimumHeight()
    assert not [r for r in caplog.records if r.name == "qcs.core.events" and r.exc_info]
    assert ctx.settings.get("ui.beginner_matrices")
    for item in (tile, recent):
        tip = item.tip_html()
        assert tip.index(hint) < tip.index("<pre")
    tip = view.tooltip_for(h.id)
    assert tip.index(hint) < tip.index(ctx.tr("canvas.matrix"))
    assert not ctx.gate_hint("plugin.untranslated")
    ctx.run_command("view.toggle_gate_matrices")
    assert inspector.matrix_text.isHidden()
    ctx.run_command("ui.mode.research")
    assert inspector.matrix_toggle.isHidden()
    assert "<pre" in tile.tip_html()
    assert hint not in tile.tip_html()
    assert hint not in view.tooltip_for(h.id)


def test_selected_matrix_tracks_variables_and_skips_non_unitary_operations(gui):
    ctx = gui.ctx
    ctx.run_command("ui.mode.beginner")
    ctx.document.execute(SetVariable("theta", 0.0))
    gate = AddOperation("ry", (0,), params=("theta",))
    ctx.document.execute(gate)
    ctx.selection.set({gate.created_id})
    inspector = gui.window.docking.docks["gate.inspector"].widget()
    assert inspector.matrix_toggle.isHidden()
    gui.window._on_qiskit_ready("test", "test")
    ctx.run_command("view.toggle_gate_matrices")
    matrix = inspector.matrix_text
    assert matrix.toPlainText().split() == ["1", "0", "0", "1"]
    ctx.document.execute(SetVariable("theta", np.pi))
    assert matrix.toPlainText().split() == ["0", "-1", "1", "0"]
    reset = AddOperation("reset", (0,))
    ctx.document.execute(reset)
    ctx.selection.set({reset.created_id})
    assert matrix.isHidden() and inspector.matrix_toggle.isHidden()
    assert ctx.tr("inspector.matrix_hint") not in ctx.services["canvas_view"].tooltip_for(
        reset.created_id
    )
