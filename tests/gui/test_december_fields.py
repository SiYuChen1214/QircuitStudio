import pytest
from PySide6.QtWidgets import QLineEdit

from qcs.gui.widgets.field_state import set_field_state


@pytest.mark.parametrize("states", [(), ("invalid",), ("inactive", "invalid")])
def test_field_restores_existing_accessibility_and_hint(qtbot, states):
    edit = QLineEdit()
    qtbot.addWidget(edit)
    edit.setToolTip("Angle in radians")
    edit.setAccessibleDescription("Rotation angle")
    for state in states:
        set_field_state(edit, state, "reason")
        assert edit.accessibleDescription() == "reason"
    set_field_state(edit, None)
    assert edit.toolTip() == "Angle in radians"
    assert edit.accessibleDescription() == "Rotation angle"


@pytest.mark.parametrize("bad", ["#+12345", "#0x1234", "#00_000", "#１２３４５６"])
def test_invalid_color_does_not_enter_theme(ctx, bad):
    key = "appearance.gate.pauli"
    old = ctx.settings.get(key)
    with pytest.raises(ValueError):
        ctx.settings.set(key, bad)
    assert ctx.settings.get(key) == old
