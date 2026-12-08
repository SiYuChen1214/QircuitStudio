"""Bloch 球底列：視角下拉、「顯示」選單、重設三顆控制項同高、同一條線上，「顯示」的 ▾ 不被切掉。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from qcs.gui.panels.results import BlochPanel

pytestmark = pytest.mark.gui


def _bloch(gui) -> BlochPanel:
    dock = gui.window.docking.docks["results.bloch"]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    widget = dock.widget()
    return widget if isinstance(widget, BlochPanel) else widget.findChild(BlochPanel)


def test_bloch_bottom_controls_share_one_height_and_baseline(gui) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    panel = _bloch(gui)
    controls = (panel.view_combo, panel.display_button, panel.reset_button)
    assert len({w.height() for w in controls}) == 1, [w.height() for w in controls]
    assert len({w.geometry().bottom() for w in controls}) == 1


def test_display_button_is_a_menu_push_button_wide_enough_for_its_arrow(gui) -> None:
    panel = _bloch(gui)
    button = panel.display_button
    assert isinstance(button, QPushButton) and button.menu() is not None
    assert button.property("qcsHasMenu") is True
    text = button.fontMetrics().horizontalAdvance(button.text())
    assert button.width() >= text + 30 + 12  # 文字＋右側留給 ▾ 的內距＋左內距
