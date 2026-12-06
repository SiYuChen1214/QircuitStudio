"""重新啟動：關閉視窗（有未存變更會先問），並在鎖放掉後由 app.run() 開新行程。"""

from __future__ import annotations

import sys

from qcs.app.edits import AddOperation
from qcs.gui import restart


def test_restart_command_closes_the_window_and_sets_the_flag(gui) -> None:
    window = gui.window
    window.show()
    assert gui.ctx.commands.get("app.restart") is not None
    gui.ctx.run_command("app.restart")
    assert window.restart_requested is True
    assert not window.isVisible()


def test_restart_closes_an_active_step_inspector(gui, qtbot, monkeypatch) -> None:
    ctx, window = gui.ctx, gui.window
    ctx.settings.set("appearance.motion", "on")
    ctx.document.execute(AddOperation("h", (0,)))
    window.docking.show_panel("results.steps")
    view = ctx.services["canvas_view"]
    qtbot.waitUntil(lambda: view.scene_._step_marker is not None, timeout=10000)
    ctx.run_command("inspect.step_next")
    monkeypatch.setattr(window.files, "confirm_discard", lambda: True)

    ctx.run_command("app.restart")

    assert not window.isVisible()
    assert window.restart_requested
    assert view.scene_._step_marker is None


def test_cancelling_the_unsaved_prompt_cancels_the_restart(gui, monkeypatch) -> None:
    window = gui.window
    window.show()
    monkeypatch.setattr(window.files, "confirm_discard", lambda: False)
    gui.ctx.run_command("app.restart")
    assert window.restart_requested is False
    assert window.isVisible()


def test_source_launch_command_runs_main_py_from_the_project() -> None:
    command, cwd = restart.launch_command()
    assert command[-1].endswith("main.py") and cwd == restart.PROJECT_ROOT
    assert (restart.PROJECT_ROOT / "main.py").exists()


def test_frozen_launch_command_reuses_the_exe(monkeypatch, tmp_path) -> None:
    exe = tmp_path / "QircuitStudio.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert restart.launch_command() == ([str(exe)], tmp_path)


def test_spawn_reports_failure_instead_of_raising(monkeypatch) -> None:
    def boom(*_a, **_k):
        raise OSError("no")

    monkeypatch.setattr(restart.subprocess, "Popen", boom)
    assert restart.spawn_new_instance() is False
