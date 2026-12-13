"""畫布只改選取（不重建場景）：畫面必須和整個重建逐像素相同，而且真的沒有重建。

實測（修改前）：只改選取也整個重建場景，20 位元／300 閘約 65 ms；放一個閘時因為接著自動選取，
會重建兩次。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter

from qcs.app.style.tokens import build_tokens
from qcs.core.model import CircuitModel
from qcs.gui.canvas.scene import CircuitScene

pytestmark = pytest.mark.gui


def model_with_every_kind_of_drawing() -> tuple[CircuitModel, dict[str, int]]:
    """單位元方塊（含參數）、CX（⊕）、CCX、SWAP（×）、iSWAP（方塊）、CZ（點）、隔板、測量、條件閘。"""
    m = CircuitModel(num_qubits=3)
    ids: dict[str, int] = {}

    def add(name: str, gate: str, qubits, params=(), **kw) -> None:
        op = m.new_operation(gate, tuple(qubits), tuple(params), **kw)
        m.operations.append(op)
        ids[name] = op.id

    add("h", "h", (0,))
    add("rx", "rx", (1,), ("pi/3",))
    add("cx", "cx", (0, 1))
    add("ccx", "ccx", (0, 1, 2))
    add("swap", "swap", (1, 2))
    add("iswap", "iswap", (0, 2))
    add("cz", "cz", (0, 2))
    add("barrier", "barrier", (0, 1, 2))
    add("measure", "measure", (0,), clbits=(0,))
    add("cond_x", "x", (1,), condition=(0, 1))
    return m, ids


def render(scene: CircuitScene) -> QImage:
    rect = scene.sceneRect()
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    scene.render(painter)
    painter.end()
    return image


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ((), ("h",)),
        (("h",), ("cx",)),  # 單位元 → 多位元（加上虛線框）
        (("cx",), ("barrier",)),  # 多位元 → 隔板（拿掉框、隔板變色）
        (("barrier", "ccx"), ("iswap", "swap", "cond_x")),
        (("rx", "measure", "cz"), ()),
        (("h", "rx", "cx", "ccx", "swap", "iswap", "cz", "barrier", "measure", "cond_x"), ("ccx",)),
    ],
)
def test_changing_only_the_selection_draws_exactly_like_a_rebuild(qapp, before, after) -> None:
    model, ids = model_with_every_kind_of_drawing()
    tokens = build_tokens("dark")
    incremental = CircuitScene()
    incremental.populate(model, tokens, {ids[n] for n in before})
    incremental.set_selection({ids[n] for n in after})
    rebuilt = CircuitScene()
    rebuilt.populate(model, tokens, {ids[n] for n in after})
    assert render(incremental) == render(rebuilt)


def test_the_selection_frame_does_not_pile_up(qapp) -> None:
    model, ids = model_with_every_kind_of_drawing()
    scene = CircuitScene()
    scene.populate(model, build_tokens("dark"), set())
    for _ in range(5):  # 反覆選取、取消選取
        scene.set_selection({ids["ccx"]})
        scene.set_selection(set())
    scene.set_selection({ids["ccx"]})
    frames = [it for it in scene.op_items[ids["ccx"]] if it.data(1) == "frame"]
    assert len(frames) == 1
    assert sum(1 for it in scene.items() if it.data(1) == "frame") == 1


def test_clicking_a_gate_does_not_rebuild_the_canvas(gui, monkeypatch) -> None:
    from qcs.app.edits import AddOperation

    ctx = gui.ctx
    view = ctx.services["canvas_view"]
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("x", (1,)))
    calls: list[int] = []
    original = view.scene_.populate
    monkeypatch.setattr(
        view.scene_, "populate", lambda *a, **k: (calls.append(1), original(*a, **k))
    )
    first, second = (op.id for op in ctx.document.model.operations)
    ctx.selection.set({first})
    ctx.selection.set({second})
    ctx.selection.set(set())
    assert calls == []  # 只改選取：沒有重建
    ctx.document.execute(AddOperation("z", (0,)))
    assert calls == [1]  # 電路改了：照常重建


def test_placing_a_gate_rebuilds_only_once(gui, monkeypatch) -> None:
    """從閘清單放一個閘＝加入＋自動選取新閘：以前會重建兩次。"""
    ctx = gui.ctx
    view = ctx.services["canvas_view"]
    calls: list[int] = []
    original = view.scene_.populate
    monkeypatch.setattr(
        view.scene_, "populate", lambda *a, **k: (calls.append(1), original(*a, **k))
    )
    palette = gui.window.docking.docks["gates.palette"].widget()
    palette._append("h")
    assert calls == [1]
    new_id = ctx.document.model.operations[-1].id
    assert ctx.selection.ids == {new_id}
    tiles = [it for it in view.scene_.op_items[new_id] if it.data(1) == "tile"]
    assert tiles and tiles[0].pen().width() == 3  # 新放的閘有選取外框


@pytest.mark.parametrize(
    "modifier", [Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.ControlModifier]
)
def test_click_modifier_toggles_gates_and_plain_click_selects_only_one(
    gui, qtbot, modifier
) -> None:
    from qcs.app.edits import AddOperation
    from qcs.gui.canvas.scene import column_x, wire_y

    ctx = gui.ctx
    view = ctx.services["canvas_view"]
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("cx", (0, 1)))
    first, second = (op.id for op in ctx.document.model.operations)
    one = view.mapFromScene(QPointF(column_x(0), wire_y(0)))
    two = view.mapFromScene(QPointF(column_x(1), wire_y(1)))
    assert view.op_at(one) == first
    assert view.op_at(two) == second

    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=one)
    assert ctx.selection.ids == {first}
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, modifier, pos=two)
    assert ctx.selection.ids == {first, second}
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, modifier, pos=one)
    assert ctx.selection.ids == {second}
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, modifier, pos=one)
    assert ctx.selection.ids == {first, second}
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=two)
    assert ctx.selection.ids == {second}
    qtbot.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, modifier, pos=two)
    assert ctx.selection.ids == set()
