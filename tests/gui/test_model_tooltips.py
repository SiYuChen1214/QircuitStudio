"""模型命令的懸停說明：包括重新綁定快捷鍵、切換功能區及停用的面板按鈕。"""

import json

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication, QToolButton

from qcs.app.settings import SETTINGS_FORMAT_VERSION
from qcs.gui.widgets import rounded_tip
from tests.gui.conftest import make_gui


def _hover_text(button) -> str:
    pos = button.rect().center()
    event = QHelpEvent(QEvent.Type.ToolTip, pos, button.mapToGlobal(pos))
    try:
        QApplication.sendEvent(button, event)
        assert rounded_tip.tip_visible()
        return rounded_tip._tip.body_label.text()
    finally:
        QApplication.sendEvent(button, QEvent(QEvent.Type.Leave))
        assert not rounded_tip.tip_visible()


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_model_actions_explain_their_effect_on_hover(qapp, qtbot, paths, language):
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps(
            {"format_version": SETTINGS_FORMAT_VERSION, "values": {"ui.language": language}}
        ),
        encoding="utf-8",
    )
    gui = make_gui(qapp, qtbot, paths)
    gui.ctx.keymap.set_keys("physics.circuit", ["Ctrl+Alt+7"])
    gui.window.docking.show_panel("physics.model")
    panel = gui.window.docking.docks["physics.model"].widget()
    assert not panel.buttons["circuit"].isEnabled()  # 預設為精確演化
    assert not panel.buttons["export"].isEnabled()
    assert not panel.buttons["cancel"].isEnabled()
    for mode in ("compact", "full"):
        gui.ctx.settings.set("ribbon.mode", mode)
        ribbon = gui.window.toolbar.ribbon
        ribbon.select("home", expand=True)
        QApplication.processEvents()
        seen = set()
        for button in ribbon.findChildren(QToolButton, "RibbonButton"):
            cid = button.property("commandId") or ""
            if not cid.startswith("physics."):
                continue
            name = cid.removeprefix("physics.")
            seen.add(name)
            key = f"physics.action.{name}.tip"
            description = gui.ctx.tr(key)
            action = button.defaultAction()
            title = action.text().replace("&", "")
            assert description not in ("", key, title)
            if name == "circuit":
                assert action.shortcut().toString() == "Ctrl+Alt+7"
                title += " (Ctrl+Alt+7)"
                for phrase in (
                    ("取代目前電路", "復原")
                    if language == "zh_TW"
                    else ("replaces the current circuit", "Undo")
                ):
                    assert phrase in description
            assert _hover_text(button) == f"{title}\n{description}"
            assert _hover_text(panel.buttons[name]) == description
        assert seen == {"ground", "scan", "entropy", "circuit", "export", "cancel"}
