"""過期的結果：圖表淡化之外，圖的右上角有「上次執行結果」標籤；重新執行後標籤消失。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

pytestmark = pytest.mark.gui


def test_stale_badge_follows_result_state(gui, qtbot) -> None:
    gui.window.resize(1360, 820)
    gui.window.show()
    gui.ctx.settings.set("appearance.motion", "off")
    QApplication.processEvents()
    panel = gui.window.docking.docks["results.histogram"].widget()
    gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.result_state() == "valid", timeout=20000)
    panel._apply_state()
    assert not panel._stale_badge.isVisible()
    gui.ctx.settings.set("sim.shots", gui.ctx.settings.get("sim.shots") + 1)
    qtbot.waitUntil(lambda: gui.ctx.result_state() == "stale", timeout=5000)
    assert panel._stale_badge.isVisible()
    assert panel._stale_badge.text() == gui.ctx.tr("results.stale_badge")
