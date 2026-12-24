"""讀取錯誤緩解的介面：開關、直方圖多一組、數值多一行、雜訊面板的狀態、過期與錯誤。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui


def panel(gui, panel_id):
    dock = gui.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def run_and_wait(gui, qtbot) -> None:
    before = gui.ctx.results.result
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(
        lambda: (
            gui.ctx.results.result is not None
            and gui.ctx.results.result is not before
            and not gui.ctx.results.running
            and not gui.window.runner.job.isRunning()  # 執行緒完全結束前，不接受再執行
        ),
        timeout=120000,
    )


def bell_with_homework_noise(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    apply_bell_noise_preset(gui.ctx)


def wait_mitigation(gui, qtbot) -> None:
    qtbot.waitUntil(lambda: gui.ctx.results.current_mitigation() is not None, timeout=60000)


def legend_labels(hist) -> list[str]:
    ax = hist.figure.figure.axes[0]
    legend = ax.get_legend()
    return [t.get_text() for t in legend.get_texts()] if legend is not None else []


def test_the_setting_and_command_exist(gui) -> None:
    assert gui.ctx.settings.get("sim.mitigate_readout") is False
    command = gui.ctx.commands.get("noise.toggle_mitigation")
    assert command is not None
    gui.ctx.run_command("noise.toggle_mitigation")
    assert gui.ctx.settings.get("sim.mitigate_readout") is True
    gui.ctx.run_command("noise.toggle_mitigation")
    assert gui.ctx.settings.get("sim.mitigate_readout") is False


def test_nothing_changes_while_the_switch_is_off(gui, qtbot) -> None:
    bell_with_homework_noise(gui)
    run_and_wait(gui, qtbot)
    hist = panel(gui, "results.histogram")
    assert not hist.show_mitigated.isVisibleTo(hist)
    assert len(legend_labels(hist)) == 2
    assert gui.ctx.results.mitigation is None
    assert "緩解後" not in panel(gui, "results.numbers").subtitles["zz"].text()


def test_turning_it_on_adds_a_series_and_a_line_to_the_numbers(gui, qtbot) -> None:
    bell_with_homework_noise(gui)
    run_and_wait(gui, qtbot)
    gui.ctx.settings.set("sim.mitigate_readout", True)
    wait_mitigation(gui, qtbot)
    hist, numbers, noise = (
        panel(gui, "results.histogram"),
        panel(gui, "results.numbers"),
        panel(gui, "noise.editor"),
    )
    assert hist.show_mitigated.isVisibleTo(hist)
    assert gui.ctx.tr("results.mitigated") in legend_labels(hist)
    assert "緩解後" in hist.error_ratio.text()
    assert "緩解後" in numbers.subtitles["zz"].text()
    mitigated = gui.ctx.results.current_mitigation().bases["Z"].parity
    assert f"{mitigated:+.3f}" in numbers.subtitles["zz"].text()
    assert mitigated == pytest.approx(0.95, abs=0.02)  # 驗收：回到約 1 − p₂
    assert "校正完成" in noise.mitigation_status.text() and "q0" in noise.mitigation_status.text()
    assert noise.mitigate.isChecked()


def test_the_series_can_be_hidden_and_turning_the_switch_off_removes_it(gui, qtbot) -> None:
    bell_with_homework_noise(gui)
    run_and_wait(gui, qtbot)
    gui.ctx.settings.set("sim.mitigate_readout", True)
    wait_mitigation(gui, qtbot)
    hist = panel(gui, "results.histogram")
    hist.show_mitigated.setChecked(False)
    assert gui.ctx.tr("results.mitigated") not in legend_labels(hist)
    gui.ctx.settings.set("sim.mitigate_readout", False)
    assert gui.ctx.results.mitigation is None
    assert not hist.show_mitigated.isVisibleTo(hist)
    assert "緩解後" not in panel(gui, "results.numbers").subtitles["zz"].text()


def test_a_new_run_recomputes_the_mitigation_for_the_new_result(gui, qtbot) -> None:
    bell_with_homework_noise(gui)
    gui.ctx.settings.set("sim.mitigate_readout", True)
    run_and_wait(gui, qtbot)  # 開著開關跑：結果出來後自動緩解
    wait_mitigation(gui, qtbot)
    first = gui.ctx.results.current_mitigation()
    gui.ctx.settings.set("sim.seed", 7)
    run_and_wait(gui, qtbot)
    wait_mitigation(gui, qtbot)
    second = gui.ctx.results.current_mitigation()
    assert second is not first and second.result_stamp == gui.ctx.results.result.finished_at


def test_a_stale_mitigation_is_not_shown_for_a_different_result(gui, qtbot) -> None:
    bell_with_homework_noise(gui)
    run_and_wait(gui, qtbot)
    gui.ctx.settings.set("sim.mitigate_readout", True)
    wait_mitigation(gui, qtbot)
    outcome = gui.ctx.results.mitigation
    gui.ctx.results.result.finished_at += 1.0  # 結果換了一份
    assert gui.ctx.results.current_mitigation() is None
    gui.ctx.results.result.finished_at -= 1.0
    assert gui.ctx.results.current_mitigation() is outcome


def test_it_explains_why_it_cannot_run(gui, qtbot) -> None:
    bell_with_homework_noise(gui)
    gui.ctx.settings.set("sim.noise_enabled", False)
    gui.ctx.settings.set("sim.mitigate_readout", True)
    run_and_wait(gui, qtbot)
    noise = panel(gui, "noise.editor")
    qtbot.waitUntil(lambda: gui.ctx.results.mitigation_error is not None, timeout=30000)
    assert gui.ctx.results.mitigation_error[0] == "noise_off"
    assert "沒有讀取錯誤" in noise.mitigation_status.text()
    assert not panel(gui, "results.histogram").show_mitigated.isVisibleTo(
        panel(gui, "results.histogram")
    )


def test_before_any_run_the_panel_says_what_will_happen(gui) -> None:
    gui.ctx.settings.set("sim.mitigate_readout", True)
    assert "F5" in panel(gui, "noise.editor").mitigation_status.text()
