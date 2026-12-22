"""另存 .py：存出去的腳本在別的行程裡跑，要得到畫面上那一筆結果。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from qcs.app.experiment import experiment_from_settings
from qcs.core.sim.backends import MPS_BACKEND
from qcs.core.sim.service import SimRequest, run_simulation
from tests.core.test_script_backends import assert_same_counts, run_script
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui


def code_panel(gui):
    return gui.window.docking.docks["code.view"].widget()


def accept(gui, seed: int) -> None:
    """不開背景工作，直接放進一筆「用別的種子跑出來」的有效結果。"""
    ctx = gui.ctx
    experiment = replace(experiment_from_settings(ctx.settings), seed=seed)
    request = SimRequest(ctx.document.model.snapshot(), experiment, ctx.document.revision)
    result = run_simulation(request)
    result.config_hash = ctx.current_config_hash()
    assert ctx.results.accept_result(result, ctx.document.revision)


def test_saved_script_reproduces_the_result_on_screen(gui, qtbot, tmp_path) -> None:
    """最容易對不上的組合：隨機種子＋不是預設的取樣後端＋雜訊。"""
    ctx = gui.ctx
    gui.window.show_engine_versions()
    apply_bell_noise_preset(ctx)
    ctx.settings.set("sim.shots", 512)
    ctx.settings.set("sim.random_seed", True)
    ctx.settings.set("sim.backend", MPS_BACKEND)
    assert ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: ctx.result_state() == "valid", timeout=60000)
    path = tmp_path / "bell_qiskit.py"
    gui.window.files.pick_save_path = lambda *_a, **_k: path
    assert ctx.run_command("file.export_script")

    text = path.read_text(encoding="utf-8")
    result = ctx.results.result
    assert result.seed != 42 and f"# seed：{result.seed}\n" in text
    produced, _ = run_script(text, tmp_path)
    assert_same_counts(produced, result)


def test_saving_becomes_available_as_soon_as_qiskit_is_loaded(gui) -> None:
    """腳本要向 Aer 查支援的閘，Qiskit 載入完才產生得出來；載入完按鈕就要亮，不必等下一次編輯。"""
    action = gui.window.actions.actions["file.export_script"]
    assert not gui.ctx.qiskit_ready and not action.isEnabled()
    gui.window.show_engine_versions()
    assert action.isEnabled()


def test_suggested_name_cannot_shadow_an_imported_module(gui, tmp_path) -> None:
    """專案叫 qiskit 時存成 qiskit.py，腳本裡的 import qiskit 會匯入它自己。"""
    gui.window.show_engine_versions()
    gui.ctx.project_path = tmp_path / "qiskit.qcs"
    asked = []
    gui.window.files.pick_save_path = lambda *args, **kwargs: asked.append((args, kwargs))
    gui.ctx.run_command("file.export_script")
    (args, kwargs) = asked[0]
    assert args[2] == "qiskit_script.py" and kwargs == {"export": True}


def test_failed_save_is_reported_in_plain_words(gui, tmp_path) -> None:
    gui.window.show_engine_versions()
    gui.window.files.pick_save_path = lambda *_a, **_k: tmp_path  # 是資料夾，寫不進去
    gui.ctx.last_error = None
    gui.ctx.run_command("file.export_script")
    assert gui.ctx.last_error is not None


def test_save_button_belongs_to_the_full_script_tab(gui, monkeypatch) -> None:
    panel = code_panel(gui)
    gui.window.show_engine_versions()
    panel.tabs.setCurrentWidget(panel.qasm_edit)
    assert panel.save_button.isHidden()  # QASM 有自己的匯出命令，放這裡會以為存的是眼前這份
    panel.tabs.setCurrentWidget(panel.qiskit_edit)
    assert not panel.save_button.isHidden() and panel.save_button.isEnabled()
    ran = []
    monkeypatch.setattr(gui.ctx, "run_command", ran.append)
    panel.save_button.click()
    assert ran == ["file.export_script"]


def test_full_script_shows_the_seed_of_the_random_run_on_screen(gui) -> None:
    gui.window.show_engine_versions()
    apply_bell_noise_preset(gui.ctx)
    gui.ctx.settings.set("sim.random_seed", True)
    panel = code_panel(gui)
    assert "SEED = 42\n" in panel.qiskit_edit.toPlainText()
    accept(gui, 987654)
    assert "SEED = 987654\n" in panel.qiskit_edit.toPlainText()


def test_new_random_seed_does_not_scroll_the_script_back_to_the_top(gui) -> None:
    gui.window.show_engine_versions()
    apply_bell_noise_preset(gui.ctx)
    gui.ctx.settings.set("sim.random_seed", True)
    panel = code_panel(gui)
    panel.tabs.setCurrentWidget(panel.qiskit_edit)
    bars = (panel.qiskit_edit.verticalScrollBar(), panel.qiskit_edit.horizontalScrollBar())
    for bar in bars:
        bar.setValue(40)
    assert [bar.value() for bar in bars] == [40, 40]
    accept(gui, 987654)
    assert [bar.value() for bar in bars] == [40, 40]


def test_new_result_does_not_move_the_cursor_while_typing_qasm(gui) -> None:
    """背景模擬隨時可能算完：只能更新完整腳本那一格，不能把正在打字的游標拉到選取的閘。"""
    gui.window.show_engine_versions()
    apply_bell_noise_preset(gui.ctx)
    gui.ctx.settings.set("sim.random_seed", True)
    gui.ctx.selection.set({gui.ctx.document.model.operations[0].id})
    panel = code_panel(gui)
    cursor = panel.qasm_edit.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    panel.qasm_edit.setTextCursor(cursor)
    before = cursor.position()
    accept(gui, 987654)
    assert "SEED = 987654\n" in panel.qiskit_edit.toPlainText()
    assert panel.qasm_edit.textCursor().position() == before
    assert panel.qiskit_edit.extraSelections()  # 完整腳本裡，選取的閘照樣標著
