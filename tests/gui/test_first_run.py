"""首次啟動、舊版升級與救援模式共用正式啟動路徑。"""

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from qcs import __version__
from qcs.app.paths import resolve_paths
from qcs.gui.dialogs.first_run import FirstRunDialog
from tests.gui.conftest import make_gui
from tests.gui.test_autosave import RESTORE, run_startup


def test_first_run_uses_the_registered_command_and_remembers_the_choice(
    qapp, qtbot, paths, monkeypatch
) -> None:
    window, _ = run_startup(qapp, qtbot, paths, monkeypatch, RESTORE)
    dialog = window.findChild(FirstRunDialog)
    assert dialog is not None and dialog.isVisible()
    button = dialog.findChild(QPushButton, "FirstRun_beginner")
    assert button.accessibleDescription() == window.ctx.tr("first_run.beginner")
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert window.workspaces.current == "builtin.beginner"
    assert window.toolbar.ui_mode_control.value == "beginner"
    assert json.loads(paths.settings_file.read_text("utf-8"))["values"]["ui.mode"] == "beginner"
    window.close()
    again = resolve_paths(program=paths.program)
    window, _ = run_startup(qapp, qtbot, again, monkeypatch, RESTORE)
    assert window.findChild(FirstRunDialog) is None
    assert window.ctx.settings.get("ui.mode") == "beginner"
    assert window.workspaces.current == "builtin.beginner"


@pytest.mark.parametrize("dismiss", [True, False], ids=["escape", "full"])
def test_dismissing_or_choosing_full_leaves_circuit_and_layout_alone(gui, qtbot, dismiss):
    window = gui.window
    gui.ctx.run_command("template.load.bell.phi_plus")
    snapshot = gui.ctx.document.model.snapshot()
    dialog = FirstRunDialog(gui.ctx, window)
    dialog.open()
    if dismiss:
        qtbot.keyClick(dialog, Qt.Key.Key_Escape)
    else:
        qtbot.mouseClick(
            dialog.findChild(QPushButton, "FirstRun_research"), Qt.MouseButton.LeftButton
        )
    assert not dialog.isVisible()
    assert window.workspaces.current == "builtin.all"
    assert gui.ctx.settings.get("ui.mode") == "research"
    assert gui.ctx.document.model.snapshot() == snapshot


def test_upgrade_keeps_existing_workspace_and_preferences(qapp, qtbot, paths, monkeypatch):
    old = make_gui(qapp, qtbot, paths)
    old.window.workspaces.switch("builtin.edit")
    old.ctx.settings.set("sim.shots", 733)
    old.window.save_layout()
    old.window.close()
    upgraded = resolve_paths(program=paths.program)
    window, _ = run_startup(qapp, qtbot, upgraded, monkeypatch, RESTORE)
    assert window.findChild(FirstRunDialog) is None
    assert window.ctx.settings.get("sim.shots") == 733
    assert window.workspaces.current == "builtin.edit"
    assert window.ctx.settings.get("ui.mode") == "research"
    assert window.whatsnew_button.isVisibleTo(window.statusBar())  # 升級的人才提示新版內容


def test_fresh_install_does_not_announce_an_upgrade(qapp, qtbot, paths, monkeypatch):
    window, _ = run_startup(qapp, qtbot, paths, monkeypatch, RESTORE)
    assert window.findChild(FirstRunDialog) is not None
    assert not window.whatsnew_button.isVisibleTo(window.statusBar())
    assert window.ctx.settings.get("whatsnew.seen") == __version__


def test_existing_directory_without_settings_never_prompts(qapp, qtbot, paths, monkeypatch):
    existing = resolve_paths(program=paths.program)
    assert not existing.settings_file.exists()
    window, _ = run_startup(qapp, qtbot, existing, monkeypatch, RESTORE)
    assert window.findChild(FirstRunDialog) is None


def test_safe_mode_skips_the_first_run_dialog(qapp, qtbot, paths, monkeypatch):
    window, _ = run_startup(qapp, qtbot, paths, monkeypatch, RESTORE, safe_mode=True)
    assert window.findChild(FirstRunDialog) is None


def test_beginner_setting_without_saved_layout_opens_the_right_panels(qapp, qtbot, paths):
    paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"ui.mode": "beginner"}}), encoding="utf-8"
    )
    gui = make_gui(qapp, qtbot, paths)
    assert gui.window.workspaces.current == "builtin.beginner"
    assert "noise.editor" not in gui.window.docking.open_panel_ids()
    gui.window.workspaces.switch("builtin.analysis")
    gui.window.save_layout()
    gui.window.close()
    again = make_gui(qapp, qtbot, paths)
    assert again.window.workspaces.current == "builtin.analysis"
    assert again.ctx.settings.get("ui.mode") == "beginner"


def test_starting_in_beginner_mode_without_a_layout_leaves_no_blank_column(qapp, qtbot, paths):
    """上次的版面還原失敗，或選完模式還沒存版面就當掉：下次啟動時右邊三分之一是空白。"""
    paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"ui.mode": "beginner"}}), encoding="utf-8"
    )
    gui = make_gui(qapp, qtbot, paths)
    gui.window.resize(1280, 720)
    canvas = gui.window.docking.docks["circuit.canvas"]
    toolbar = gui.window.docking.docks["app.toolbar"]  # 橫跨整個視窗，拿來比右緣

    def right_edge(widget) -> int:
        return widget.mapTo(gui.window, widget.rect().topRight()).x()

    qtbot.waitUntil(lambda: right_edge(toolbar) > 1200)
    assert right_edge(canvas) >= right_edge(toolbar) - 2
    # 切回完整模式，右邊的程式碼與實驗設定要回來
    gui.ctx.run_command("ui.mode.research")
    code = gui.window.docking.docks["code.view"]
    assert code.isVisible() and code.width() > 200


def test_switching_back_after_restart_uses_the_previous_full_workspace(qapp, qtbot, paths):
    gui = make_gui(qapp, qtbot, paths)
    gui.window.workspaces.switch("builtin.edit")
    gui.ctx.run_command("ui.mode.beginner")
    gui.window.close()
    again = make_gui(qapp, qtbot, paths)
    assert again.window.workspaces.current == "builtin.beginner"
    again.ctx.run_command("ui.mode.research")
    assert again.window.workspaces.current == "builtin.edit"
