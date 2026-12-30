"""畫布上的文字：不凸出閘的方塊、不蓋到隔壁的閘，量子位元的名稱不和量子線、閘重疊。

實測（修改前）：字級 16 以上或密度「緊湊」時，角度凸出方塊下緣；自訂閘 bell_pair 的名稱左右各凸出
約 20 px；暫存器叫 ancilla 時，名稱被量子線劃過、又被第一個閘蓋住，匯出的電路圖也一樣。"""

from __future__ import annotations

from pathlib import Path

import matplotlib
import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QFontDatabase, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGraphicsSimpleTextItem

from qcs.app.edits import AddRegister
from qcs.app.style.tokens import build_tokens
from qcs.core.gates import GATES
from qcs.core.model import CircuitModel
from qcs.gui.canvas.scene import OP_ID, ROLE, CircuitScene
from qcs.gui.export import render_circuit_own
from qcs.gui.theme.fonts import MONO_FONTS, first_installed

pytestmark = pytest.mark.gui

DENSITIES = ("compact", "standard", "comfortable")
BELL = {
    "kind": "composite",
    "num_qubits": 2,
    "operations": [
        {"gate": "h", "qubits": [0], "params": []},
        {"gate": "cx", "qubits": [0, 1], "params": []},
    ],
}


def tokens_for(font_size: int = 14, density: str = "standard") -> dict:
    mono = first_installed(",".join(MONO_FONTS)) or "monospace"
    return build_tokens(font_size=font_size, density=density, font_mono=mono)


def drawn(model: CircuitModel, tokens: dict) -> CircuitScene:
    scene = CircuitScene()
    scene.populate(model, tokens, set())
    return scene


def tile_texts(scene: CircuitScene, op_id: int) -> list[tuple[str, QRectF, QRectF]]:
    """這個閘每一段寫在方塊裡的字：（文字, 文字的範圍, 它所在的方塊）。"""
    items = scene.op_items[op_id]
    tiles = [i.sceneBoundingRect() for i in items if i.data(ROLE) == "tile"]
    texts = [i for i in items if isinstance(i, QGraphicsSimpleTextItem)]
    out = []
    for item in texts if tiles else ():
        box = item.sceneBoundingRect()
        out.append(
            (
                item.text(),
                box,
                min(tiles, key=lambda t: abs(t.center().y() - box.center().y())),
            )
        )
    return out


def wire_labels(scene: CircuitScene) -> list[QGraphicsSimpleTextItem]:
    return [
        i for i in scene.items() if isinstance(i, QGraphicsSimpleTextItem) and i.data(OP_ID) is None
    ]


@pytest.mark.parametrize(
    ("variables", "shown"), [({}, ["τ/4", "τ/2"]), ({"τ": 0.5}, ["tau/4", "τ/2"])]
)
def test_tau_and_a_parameter_called_the_tau_symbol_look_different(qapp, variables, shown) -> None:
    """tau 平常畫成 τ。電路裡有參數叫 τ 時畫成 tau，才分得出是哪一個。"""
    model = CircuitModel(num_qubits=1, variables=variables)
    for text in ("tau/4", "τ/2"):
        model.operations.append(model.new_operation("rx", (0,), (text,)))
    scene = drawn(model, tokens_for())
    assert [tile_texts(scene, op.id)[-1][0] for op in model.operations] == shown


@pytest.mark.parametrize("density", DENSITIES)
@pytest.mark.parametrize("font_size", (11, 14, 17, 20))
def test_gate_text_stays_inside_its_tile(qapp, font_size, density) -> None:
    tokens = tokens_for(font_size, density)
    outside = []
    for spec in GATES:
        model = CircuitModel(num_qubits=max(spec.num_qubits, 1))
        extra = {"clbits": (0,)} if spec.id == "measure" else {}
        op = model.new_operation(
            spec.id, tuple(range(spec.num_qubits)), ("-3*pi/4",) * spec.num_params, **extra
        )
        model.operations.append(op)
        for text, box, tile in tile_texts(drawn(model, tokens), op.id):
            if not tile.contains(box):
                outside.append((spec.id, text, round(box.bottom() - tile.bottom(), 1)))
    assert not outside


@pytest.mark.parametrize("font_size", (14, 20))
def test_a_common_angle_is_shown_in_full(qapp, font_size) -> None:
    """字級調大時，角度不能從 −3π/4 變成看不出是幾度的「-3…」。"""
    model = CircuitModel(num_qubits=1)
    op = model.new_operation("ry", (0,), ("-3*pi/4",))
    model.operations.append(op)
    texts = [text for text, _box, _tile in tile_texts(drawn(model, tokens_for(font_size)), op.id)]
    assert "-3π/4" in texts


def test_a_long_custom_gate_name_is_shortened_inside_the_tile(qapp) -> None:
    model = CircuitModel(num_qubits=2, definitions={"bell_pair": BELL})
    op = model.new_operation("custom:bell_pair", (0, 1), ())
    model.operations.append(op)
    texts = tile_texts(drawn(model, tokens_for()), op.id)
    assert texts
    for text, box, tile in texts:
        assert tile.contains(box), text
        assert text.startswith("bel") and text.endswith("…")


@pytest.mark.parametrize("font_size", (14, 20))
def test_condition_labels_fit_between_two_rows_of_gates(qapp, font_size) -> None:
    """條件標籤比閘寬，會伸到隔壁的欄；高度要放得進兩排方塊之間，才不會蓋到上面那個閘的角度。"""
    model = CircuitModel(num_qubits=2, cregs=[("syndrome", 1)])
    above = model.new_operation("rx", (0,), ("pi/2",))
    conditional = model.new_operation("x", (1,), (), condition=(0, 1))
    model.operations += [above, conditional]
    scene = drawn(model, tokens_for(font_size))
    label = next(
        i.sceneBoundingRect()
        for i in scene.op_items[conditional.id]
        if isinstance(i, QGraphicsSimpleTextItem) and i.text().startswith("if")
    )
    tile = next(i for i in scene.op_items[above.id] if i.data(ROLE) == "tile")
    assert label.top() >= tile.sceneBoundingRect().bottom() - 1


@pytest.mark.parametrize("font_size", (14, 20))
def test_long_register_names_do_not_run_into_the_wires(qapp, font_size) -> None:
    names = ["data", "ancilla", "error_syndrome_register"]
    model = CircuitModel(num_qubits=3, qregs=[(name, 1) for name in names])
    model.operations.append(model.new_operation("h", (1,), ()))
    scene = drawn(model, tokens_for(font_size))
    wires_start = min(line.line().x1() for line in scene._wires)
    labels = wire_labels(scene)
    assert sorted(i.text() for i in labels) == sorted(f"{name}[0]" for name in names)
    for label in labels:
        box = label.sceneBoundingRect()
        assert box.right() < wires_start, label.text()
        assert scene.sceneRect().contains(box), label.text()


def test_default_names_leave_the_circuit_where_it_was(qapp) -> None:
    scene = drawn(CircuitModel(num_qubits=12), tokens_for())
    assert scene.sceneRect().left() == 0
    assert {label.x() for label in wire_labels(scene)} == {10}


def add_long_registers(gui) -> None:
    for name in ("ancilla", "error_syndrome"):
        gui.ctx.document.execute(AddRegister("q", name, 1))


def test_long_names_stay_in_view_when_the_window_is_resized_or_zoomed(gui, qtbot) -> None:
    view = gui.ctx.services["canvas_view"]
    add_long_registers(gui)
    for resize, zoom in ((0, 1.0), (180, 1.0), (0, 1.5), (0, 0.6)):
        gui.window.resize(gui.window.width() + resize, gui.window.height())
        view.set_zoom(zoom)
        qtbot.wait(20)
        for label in wire_labels(view.scene_):
            shown = view.mapFromScene(label.sceneBoundingRect()).boundingRect()
            assert view.viewport().rect().contains(shown), (label.text(), resize, zoom)


def first_ink_column(image: QImage) -> int:
    """最左邊有畫東西的那一欄（和左上角的底色不同就算）。"""
    ground = image.pixelColor(0, 0)
    for x in range(image.width()):
        if any(image.pixelColor(x, y) != ground for y in range(image.height())):
            return x
    raise AssertionError("整張圖是空的")


def test_exported_pictures_include_the_whole_register_name(gui, tmp_path) -> None:
    add_long_registers(gui)
    tokens = tokens_for()
    png, svg = tmp_path / "circuit.png", tmp_path / "circuit.svg"
    render_circuit_own(gui.ctx, tokens, png, 96)
    render_circuit_own(gui.ctx, tokens, svg, 96)
    bitmap = QImage(str(png))
    vector = QImage(bitmap.size(), QImage.Format.Format_ARGB32)
    vector.fill(QColor("white"))
    painter = QPainter(vector)
    QSvgRenderer(str(svg)).render(painter)
    painter.end()
    assert 5 <= first_ink_column(bitmap) <= 20
    assert first_ink_column(vector) == pytest.approx(first_ink_column(bitmap), abs=2)


@pytest.mark.parametrize("density", DENSITIES)
@pytest.mark.parametrize("family", ["DejaVu Sans Mono", "DejaVu Serif", None])
def test_a_wide_font_keeps_the_denominator(qapp, family, density) -> None:
    """字型較寬或方塊較小時，-3π/4、tau/4 寧可把字壓窄一點，也不能截成看不出分母的「-3π…」。"""
    path = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSansMono.ttf"
    QFontDatabase.addApplicationFont(str(path))
    QFontDatabase.addApplicationFont(str(path.with_name("DejaVuSerif.ttf")))
    tokens = tokens_for(14, density)
    if family:
        tokens["font.mono"] = family
    model = CircuitModel(num_qubits=1, variables={"τ": 0.5})
    for text in ("-3*pi/4", "tau/4"):
        model.operations.append(model.new_operation("ry", (0,), (text,)))
    scene = drawn(model, tokens)
    shown = [tile_texts(scene, op.id)[-1] for op in model.operations]
    assert [text for text, _box, _tile in shown] == ["-3π/4", "tau/4"]
    assert all(tile.contains(box) for _text, box, tile in shown)
