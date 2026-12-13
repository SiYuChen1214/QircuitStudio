"""Regression checks for actual canvas and toolbox gestures."""

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QDrag, QDropEvent, QMouseEvent
from PySide6.QtWidgets import QGraphicsSimpleTextItem, QInputDialog

from qcs.app.edits import AddOperation
from qcs.gui.canvas.scene import column_x, wire_y

pytestmark = pytest.mark.gui


def palette(gui):
    return gui.window.docking.docks["gates.palette"].widget()


def make_bell_gate(gui, monkeypatch):
    gui.ctx.run_command("template.load.bell.phi_plus")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("bellpair", True))
    gui.ctx.run_command("circuit.select_all")
    assert gui.ctx.run_command("gate.make_custom")


def test_custom_tile_click_and_recent_use_document_definition(gui, monkeypatch):
    make_bell_gate(gui, monkeypatch)
    errors = []
    monkeypatch.setattr(gui.ctx, "report_error", lambda where, exc: errors.append(str(exc)))
    pal = palette(gui)
    tile = next(t for t in pal.tiles if t.spec.id == "custom:bellpair")
    tile.click()
    assert errors == []
    recent = pal._recent_tiles[0]
    assert recent.text() == tile.text()
    assert recent.property("qcsPicked") and recent.property("qcsUsed")
    recent.click()
    assert [op.qubits for op in gui.ctx.document.model.operations] == [(0, 1)] * 3
    assert gui.ctx.document.undo()
    assert len(gui.ctx.document.model.operations) == 2


def test_filter_survives_custom_gate_undo(gui, monkeypatch):
    make_bell_gate(gui, monkeypatch)
    pal = palette(gui)
    pal.search.setText("bellpair")
    assert gui.ctx.document.undo()
    assert pal.search.text() == "bellpair"
    assert not any(t.isVisibleTo(pal) for t in pal.tiles)
    assert pal.no_match.isVisibleTo(pal)
    assert gui.ctx.document.redo()
    assert [t.spec.id for t in pal.tiles if t.isVisibleTo(pal)] == ["custom:bellpair"]


def test_empty_canvas_only_labels_qubits(gui):
    model = gui.ctx.document.model
    assert not model.operations
    view = gui.ctx.services["canvas_view"]
    for lang in ("zh_TW", "en"):
        gui.ctx.catalog.load(lang)
        view.rebuild()
        labels = [
            item.text() for item in view.scene_.items() if isinstance(item, QGraphicsSimpleTextItem)
        ]
        assert sorted(labels) == sorted(model.qubit_label(q) for q in range(model.num_qubits))


def test_zoom_refits_wires_without_a_resize(gui):
    view = gui.ctx.services["canvas_view"]
    view.set_zoom(0.4)
    width = view.viewport().width() / view.zoom
    assert view.scene_.sceneRect().width() >= width
    assert view.scene_._wires[0].line().x2() * view.zoom < view.viewport().width()


def dispatch_drag(widget, start, end):
    for kind, pos, button in (
        (QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton),
        (QEvent.Type.MouseMove, end, Qt.MouseButton.NoButton),
    ):
        event = QMouseEvent(
            kind,
            QPointF(pos),
            QPointF(widget.mapToGlobal(pos)),
            button,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        if kind == QEvent.Type.MouseButtonPress:
            widget.mousePressEvent(event)
        else:
            widget.mouseMoveEvent(event)


def drop_at(view, drag, action, end):
    event = QDropEvent(
        QPointF(end),
        action,
        drag.mimeData(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    view.dropEvent(event)
    assert event.isAccepted()
    return event.dropAction()


@pytest.mark.parametrize("wire", [0, 2])
def test_horizontal_drag_preserves_nonadjacent_control_and_target(gui, monkeypatch, wire):
    view = gui.ctx.services["canvas_view"]
    assert gui.ctx.run_command("circuit.add_qubit")
    gui.ctx.document.execute(AddOperation("cx", (0, 2)))
    start = view.mapFromScene(column_x(0), wire_y(wire))
    end = view.mapFromScene(column_x(3), wire_y(wire))
    monkeypatch.setattr(QDrag, "exec", lambda drag, action: drop_at(view, drag, action, end))
    dispatch_drag(view, start, end)
    op = gui.ctx.document.model.operations[0]
    assert op.column == 3
    assert op.qubits == (0, 2)
    assert gui.ctx.document.undo()
    assert gui.ctx.document.model.operations[0].column == 0
    assert gui.ctx.document.redo()
    assert gui.ctx.document.model.operations[0].qubits == (0, 2)


def test_only_successful_palette_drag_updates_recent(gui, monkeypatch):
    view = gui.ctx.services["canvas_view"]
    pal = palette(gui)
    tile = next(t for t in pal.tiles if t.spec.id == "h")
    start = tile.rect().center()
    end = view.mapFromScene(column_x(3), wire_y(1))
    monkeypatch.setattr(QDrag, "exec", lambda drag, action: Qt.DropAction.IgnoreAction)
    dispatch_drag(tile, start, end)
    assert not tile.isDown() and not pal.recent
    monkeypatch.setattr(QDrag, "exec", lambda drag, action: drop_at(view, drag, action, end))
    dispatch_drag(tile, start, end)
    assert not tile.isDown()
    assert pal.recent == ["h"]
    assert pal._recent_tiles[0].property("qcsPicked")
    assert gui.ctx.document.undo()
    assert not pal._recent_tiles[0].property("qcsUsed")
