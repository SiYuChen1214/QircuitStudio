"""畫布：滑過閘浮出外框；外觀設定的密度會改量子線間距、欄寬、閘方塊大小；閘清單的方塊依類別上色。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from qcs.gui.canvas import scene as canvas_scene
from qcs.gui.canvas.scene import ROLE

pytestmark = pytest.mark.gui


def _find_view(gui):
    from qcs.gui.canvas.view import CircuitView

    return gui.window.docking.docks["circuit.canvas"].widget().findChild(CircuitView)


def _tile_pen_style(scene, op_id):
    tile = next(i for i in scene.op_items[op_id] if i.data(ROLE) == "tile")
    return tile.pen().style()


def test_hovering_a_gate_outlines_it_and_leaving_clears_it(gui) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    view = _find_view(gui)
    scene = view.scene_
    op_id = next(iter(scene.op_items))
    assert _tile_pen_style(scene, op_id) == Qt.PenStyle.NoPen
    scene.set_hover(op_id)
    assert _tile_pen_style(scene, op_id) == Qt.PenStyle.SolidLine
    scene.set_hover(None)
    assert _tile_pen_style(scene, op_id) == Qt.PenStyle.NoPen


def test_hover_does_not_override_the_selection_outline(gui) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    scene = _find_view(gui).scene_
    op_id = next(iter(scene.op_items))
    gui.ctx.selection.set({op_id})
    tile = next(i for i in scene.op_items[op_id] if i.data(ROLE) == "tile")
    width = tile.pen().widthF()
    scene.set_hover(op_id)
    scene.set_hover(None)
    assert tile.pen().widthF() == width  # 已選取的閘：滑過、離開都不動它的粗框


def test_density_changes_the_circuit_geometry(gui) -> None:
    try:
        sizes = {}
        for density in ("compact", "standard", "comfortable"):
            canvas_scene.apply_density(density)
            sizes[density] = (canvas_scene.ROW_H, canvas_scene.COL_W, canvas_scene.TILE)
        assert sizes["compact"] < sizes["standard"] < sizes["comfortable"]
        assert sizes["standard"] == (56, 64, 40)
    finally:
        canvas_scene.apply_density("standard")


def test_changing_the_density_setting_rebuilds_the_canvas_with_new_spacing(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    try:
        gui.ctx.settings.set("appearance.density", "compact")
        qtbot.waitUntil(lambda: canvas_scene.ROW_H < 56, timeout=5000)
        compact_y = canvas_scene.wire_y(1) - canvas_scene.wire_y(0)
        gui.ctx.settings.set("appearance.density", "comfortable")
        qtbot.waitUntil(lambda: canvas_scene.ROW_H > 56, timeout=5000)
        assert canvas_scene.wire_y(1) - canvas_scene.wire_y(0) > compact_y
    finally:
        gui.ctx.settings.set("appearance.density", "standard")


def test_palette_tiles_carry_their_category_for_coloring(gui) -> None:
    pal = gui.window.docking.docks["gates.palette"].widget()
    cats = {t.property("qcsGate") for t in pal.tiles}
    assert {"pauli", "clifford"} <= cats
    from PySide6.QtWidgets import QApplication

    css = QApplication.instance().styleSheet()
    for cat in ("pauli", "clifford", "phase", "rotation", "multi", "measure", "custom"):
        assert f'QToolButton[qcsGate="{cat}"]' in css
