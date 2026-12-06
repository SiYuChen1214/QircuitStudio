"""選取連動與無效拖放的回饋。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QMimeData
from PySide6.QtGui import QColor

from qcs.app.edits import AddOperation
from qcs.gui.canvas.view import MIME_GATE

pytestmark = pytest.mark.gui


def test_selecting_a_gate_pulses_its_outline_and_inspector_title(gui, qtbot) -> None:
    ctx = gui.ctx
    ctx.settings.set("appearance.motion", "on")
    view = ctx.services["canvas_view"]
    inspector = gui.window.docking.docks["gate.inspector"].widget()
    ctx.document.execute(AddOperation("h", (0,)))
    op_id = ctx.document.model.operations[-1].id

    ctx.selection.set({op_id})
    assert view._selection_pulse is not None
    assert view._pulse_fade.running
    assert inspector._animated_op_id == op_id
    qtbot.waitUntil(lambda: view._selection_pulse is None, timeout=4000)


def test_reduced_motion_skips_the_selection_pulse(gui) -> None:
    ctx = gui.ctx
    ctx.settings.set("appearance.motion", "reduced")
    view = ctx.services["canvas_view"]
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.selection.set({ctx.document.model.operations[-1].id})
    assert view._selection_pulse is None


def test_invalid_gate_drop_uses_warning_color_and_keeps_a_reason(gui) -> None:
    view = gui.ctx.services["canvas_view"]
    mime = QMimeData()
    mime.setData(MIME_GATE, b"ccx")
    assert view._drop_issue(mime, 0)
    view.scene_.show_drop_hint(0, 0, view.tokens, valid=False)
    assert view.scene_.drop_hint.pen().color() == QColor(view.tokens["color.error"])
    view._hide_drop_hint()
