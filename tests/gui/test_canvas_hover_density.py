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


def _hover_rings(scene):
    return [i for i in scene.items() if i.data(ROLE) == "hover"]


def _op_with(scene, role):
    return next(
        op_id for op_id, items in scene.op_items.items() if any(i.data(ROLE) == role for i in items)
    )


def test_hovering_a_gate_outlines_it_and_leaving_clears_it(gui) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    scene = _find_view(gui).scene_
    op_id = _op_with(scene, "tile")  # H 閘
    tile = next(i for i in scene.op_items[op_id] if i.data(ROLE) == "tile")
    assert not _hover_rings(scene)
    scene.set_hover(op_id)
    (ring,) = _hover_rings(scene)
    assert tile.pen().style() == Qt.PenStyle.NoPen  # 閘本身不動，外圈是另外一個圖形
    assert ring.data(0) is None  # 不帶 OP_ID：點不到、拖不到
    # 外圈和方塊之間留 2 px：外圈內緣 = 方塊外緣 + HOVER_GAP
    inner = ring.path().boundingRect().width() - canvas_scene.HOVER_WIDTH
    assert inner == pytest.approx(tile.path().boundingRect().width() + 2 * canvas_scene.HOVER_GAP)
    scene.set_hover(None)
    assert not _hover_rings(scene)


def test_hover_ring_uses_the_text_color_not_the_selection_color(gui) -> None:
    from PySide6.QtGui import QColor

    gui.ctx.run_command("template.load.bell.phi_plus")
    scene = _find_view(gui).scene_
    scene.set_hover(_op_with(scene, "tile"))
    (ring,) = _hover_rings(scene)
    tokens = scene._tokens
    assert ring.pen().color().rgb() == QColor(tokens["color.text"]).rgb()
    assert ring.pen().color().rgb() != QColor(tokens["color.focus-ring"]).rgb()


def test_hovering_a_cx_outlines_its_target(gui) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    scene = _find_view(gui).scene_
    op_id = _op_with(scene, "target")  # CX 的 ⊕
    scene.set_hover(op_id)
    target = next(i for i in scene.op_items[op_id] if i.data(ROLE) == "target")
    rings = _hover_rings(scene)
    assert len(rings) == 2  # 控制點和 ⊕ 各一圈
    ring = next(
        r for r in rings if r.path().boundingRect().center() == target.boundingRect().center()
    )
    assert ring.path().boundingRect().center() == target.boundingRect().center()
    outer_target = 2 * canvas_scene.TARGET_R + canvas_scene.TARGET_PEN
    inner = ring.path().boundingRect().width() - canvas_scene.HOVER_WIDTH
    assert inner == pytest.approx(outer_target + 2 * canvas_scene.HOVER_GAP)


def test_selecting_the_hovered_gate_removes_the_hover_ring(gui) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    scene = _find_view(gui).scene_
    op_id = _op_with(scene, "tile")
    scene.set_hover(op_id)
    assert _hover_rings(scene)
    scene.set_selection({op_id})
    assert not _hover_rings(scene)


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


def _palette_tile(gui, gate_id):
    pal = gui.window.docking.docks["gates.palette"].widget()
    return next(t for t in pal.tiles if t.spec.id == gate_id)


def test_palette_tile_shows_its_category_as_a_faint_tint_without_bar_or_border(gui) -> None:
    from PySide6.QtGui import QColor

    from qcs.gui.panels import gate_palette

    tile = _palette_tile(gui, "h")
    tile.resize(60, 40)
    tokens = tile._tokens()
    category = QColor(tokens[f"gate.{tile.spec.category}"])
    image = tile.grab().toImage()
    ratio = image.devicePixelRatio()
    # 沒有左邊色條：原本色條的位置不是純類別色
    bar_x = 7
    bar = image.pixelColor(int(bar_x * ratio), image.height() // 2)
    assert bar.rgb() != category.rgb()
    # 底色是低飽和的類別色：偏向類別色，但離純類別色很遠
    middle = image.pixelColor(image.width() // 2, 4)
    assert middle.rgb() != category.rgb()
    assert gate_palette.TINT_IDLE < gate_palette.TINT_HOVER <= 0.25


def test_palette_tile_has_no_idle_border_but_picked_keeps_a_2px_border(gui) -> None:
    from PySide6.QtWidgets import QApplication

    css = QApplication.instance().styleSheet()
    # 平常沒有外框（高對比主題例外，由 paintEvent 畫）；選取中仍是 2 px 類別色
    assert 'QToolButton[qcsGate="pauli"][qcsPicked="true"] {\n    border: 2px solid' in css
    assert "QToolButton[qcsGate]:hover {\n    background: " in css


def test_used_dot_switches_to_the_on_color_when_the_tile_is_filled(gui, monkeypatch) -> None:
    from PySide6.QtGui import QColor

    gui.ctx.run_command("template.load.bell.phi_plus")
    tile = _palette_tile(gui, "h")
    tile.resize(60, 40)
    assert tile.property("qcsUsed")
    tokens = tile._tokens()
    ratio = tile.grab().toImage().devicePixelRatio()

    def dot_color():
        image = tile.grab().toImage()
        return image.pixelColor(int((tile.width() - 8.5) * ratio), int(8.5 * ratio)).rgb()

    assert dot_color() == QColor(tokens["color.accent"]).rgb()
    monkeypatch.setattr(tile, "is_filled", lambda: True)
    assert dot_color() == QColor(tokens[f"gate.{tile.spec.category}.on"]).rgb()


def test_hovering_a_swap_outlines_both_crosses(gui) -> None:
    from qcs.app.edits import AddOperation

    gui.ctx.document.execute(AddOperation("swap", (0, 1)))
    scene = _find_view(gui).scene_
    op_id = _op_with(scene, "cross")
    scene.set_hover(op_id)
    crosses = [i for i in scene.op_items[op_id] if i.data(ROLE) == "cross"]
    rings = _hover_rings(scene)
    assert len(crosses) == 2 and len(rings) == 2
    for cross in crosses:  # 每個 × 外面一圈同心圓，圓整個包住 ×
        ring = next(
            r for r in rings if r.path().boundingRect().center() == cross.boundingRect().center()
        )
        assert ring.path().boundingRect().contains(cross.boundingRect())
