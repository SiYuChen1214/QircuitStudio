"""「比較」面板：選設定、執行、並排結果、上限、過期、工作區狀態。"""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation, AddQubit
from qcs.app.settings import SETTINGS_FORMAT_VERSION
from qcs.core.model import NoiseProfile
from qcs.gui.metrics import RESULTS_FIGURE_MIN_HEIGHT
from qcs.gui.panels import compare_panel
from qcs.gui.panels.compare_panel import ComparePanel
from tests.gui.conftest import make_gui
from tests.gui.test_mitigation_in_process import ghz
from tests.preset import apply_bell_noise_preset, apply_noise_preset

pytestmark = pytest.mark.gui

PANEL = "results.compare"


@pytest.fixture(autouse=True)
def threads_not_processes(monkeypatch):
    """大部分測試用執行緒算（快）；行程版有自己的測試。"""
    monkeypatch.setattr(ComparePanel, "USE_PROCESS", False)


def panel_of(gui):
    dock = gui.window.docking.docks[PANEL]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    apply_bell_noise_preset(gui.ctx)


def run_and_wait(panel, qtbot) -> None:
    before = panel._result
    assert panel.run()
    qtbot.waitUntil(lambda: not panel.running and panel._result is not before, timeout=120000)


def legend(panel) -> list[str]:
    legend_ = panel.figure.figure.axes[0].get_legend()
    return [t.get_text() for t in legend_.get_texts()] if legend_ is not None else []


def test_the_panel_is_registered_and_starts_empty(gui) -> None:
    from qcs.app.workspaces import ALL_PANELS, BUILTINS

    assert PANEL in gui.window.docking.docks and PANEL in ALL_PANELS
    assert gui.ctx.commands.get(f"view.show_panel.{PANEL}") is not None
    assert gui.ctx.commands.get("compare.run") is not None
    assert PANEL in next(b for b in BUILTINS if b.id == "builtin.analysis").panels
    panel = panel_of(gui)
    assert panel.stack.currentWidget() is panel.empty
    assert panel.checked_keys() == {"current"} and panel.run_button.isEnabled()


def test_running_shows_ideal_plus_the_chosen_settings_side_by_side(gui, qtbot) -> None:
    bell(gui)
    gui.ctx.noise_profiles.save(NoiseProfile(True, 0.0, 0.2, 0.0), "強去極化")
    panel = panel_of(gui)
    panel.set_checked({"current", "profile:強去極化"})
    run_and_wait(panel, qtbot)
    result = panel._result
    assert [r.label for r in result.rows] == ["理想", "目前的雜訊設定", "強去極化"]
    assert panel.table.rowCount() == 3 and panel.table.item(0, 0).text() == "理想"
    assert panel.table.item(0, 1).text() == "1.0000"
    assert float(panel.table.item(1, 1).text()) > float(panel.table.item(2, 1).text())
    assert legend(panel) == ["理想", "目前的雜訊設定", "強去極化"]
    assert panel.stack.currentWidget() is not panel.empty
    # 換基底與單位：只換顯示，不重新計算
    panel._set_basis("X")
    panel._set_mode("counts")
    assert panel._basis == "X" and panel._mode == "counts" and panel._result is result


def test_the_chart_leaves_the_height_to_the_bars(gui, qtbot) -> None:
    """以前標題、圖例、軸名稱各占一排，5 個位元的標籤又是斜的，長條只剩圖高的四成。"""
    gui.ctx.document.load(ghz(5).snapshot())
    apply_noise_preset(gui.ctx.settings)
    panel = panel_of(gui)
    run_and_wait(panel, qtbot)
    figure = panel.figure.figure
    figure.set_size_inches(7.2, 2.0)
    figure.canvas.draw()
    ax = figure.axes[0]
    assert ax.bbox.height >= 0.6 * figure.bbox.height
    assert {label.get_rotation() for label in ax.get_xticklabels()} == {0.0}


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_whole_chart_is_on_screen_in_the_small_window(qapp, qtbot, paths, language) -> None:
    """1280×720 比較完，不用捲動就看得到整張圖，包含橫軸的狀態名稱。"""
    paths.data.mkdir(parents=True, exist_ok=True)
    values = {"ui.language": language}
    paths.settings_file.write_text(
        json.dumps({"format_version": SETTINGS_FORMAT_VERSION, "values": values}), encoding="utf-8"
    )
    gui = make_gui(qapp, qtbot, paths)
    gui.window.resize(1280, 720)
    QApplication.processEvents()  # 啟動時的版面比例在第一輪事件才套用
    bell(gui)
    assert gui.ctx.run_command(f"view.show_panel.{PANEL}")
    panel = gui.window.docking.docks[PANEL].widget()
    run_and_wait(panel, qtbot)
    qtbot.wait(300)  # 版面排好；提早量的話，圖還是打開面板前的大小
    shown = panel.figure.visibleRegion().boundingRect()
    assert shown == panel.figure.rect()
    assert shown.height() >= RESULTS_FIGURE_MIN_HEIGHT


def test_pointing_at_a_bar_shows_the_value_of_every_setting(gui, qtbot) -> None:
    """位元多時橫軸不會標出每一個結果。只翻轉 q0：內部是 01，介面上 q0 在最左邊，是 10。"""
    gui.ctx.document.execute(AddOperation("x", (0,)))
    apply_noise_preset(gui.ctx.settings)
    panel = panel_of(gui)
    run_and_wait(panel, qtbot)
    ideal, noisy = (row.counts["Z"].get("01", 0) for row in panel._result.rows)
    assert ideal == 4096 and noisy < 4096
    for mode in ("prob", "counts"):  # 縱軸換了單位，說明一樣兩個都寫
        panel._set_mode(mode)
        figure = panel.figure.figure
        figure.canvas.draw()
        over = SimpleNamespace(inaxes=figure.axes[0], xdata=int("10", 2), ydata=1e-6)
        title, body = panel.bar_tip(over)
        assert title == "10"
        assert body.splitlines() == [
            f"理想：{ideal:,}（{ideal / 4096:.2%}）",
            f"目前的雜訊設定：{noisy:,}（{noisy / 4096:.2%}）",
        ]
    assert panel.bar_tip(SimpleNamespace(inaxes=None, xdata=None, ydata=None)) is None


def test_at_most_three_settings_can_be_compared(gui) -> None:
    for name in ("甲", "乙", "丙"):
        gui.ctx.noise_profiles.save(NoiseProfile(True, 0.01, 0.01, 0.0), name)
    panel = panel_of(gui)
    panel.set_checked({"current", "profile:甲", "profile:乙"})
    panel.entry_boxes["profile:丙"].setChecked(True)  # 第 4 個：退回
    assert panel.checked_keys() == {"current", "profile:甲", "profile:乙"}
    assert "最多同時比較 3" in panel.note.text()


def test_nothing_checked_is_explained(gui) -> None:
    panel = panel_of(gui)
    panel.set_checked(set())
    assert not panel.run_button.isEnabled()
    assert panel.run() is False and "勾選" in panel.note.text()


def test_a_fake_backend_can_be_added_and_compared(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    panel.add_fake_backend("FakeManilaV2")
    assert "backend:FakeManilaV2" in panel.checked_keys()
    panel.set_checked({"backend:FakeManilaV2"})
    run_and_wait(panel, qtbot)
    assert [r.label for r in panel._result.rows][1] == "假後端：FakeManilaV2"
    assert 0.9 < panel._result.rows[1].fidelity < 1.0


def test_results_go_stale_when_the_circuit_or_settings_change(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    run_and_wait(panel, qtbot)
    assert not panel.is_stale()
    gui.ctx.settings.set("sim.shots", 512)
    assert panel.is_stale() and "舊的結果" in panel.note.text()
    gui.ctx.settings.set("sim.shots", gui.ctx.settings.get("sim.shots"))
    gui.ctx.document.execute(AddOperation("x", (0,)))
    assert panel.is_stale()
    run_and_wait(panel, qtbot)
    assert not panel.is_stale() and panel.note.text() == ""


def test_changing_the_shots_while_comparing_marks_the_result_as_old(
    gui, qtbot, monkeypatch
) -> None:
    """結果送到時執行緒常常還沒結束，要等它真的結束才能把說明換成「舊的結果」。"""
    compute, delivered = compare_panel.CompareJob.run, threading.Event()

    def finish_after_delivery(job) -> None:
        compute(job)
        delivered.wait(60)

    monkeypatch.setattr(compare_panel.CompareJob, "run", finish_after_delivery)
    bell(gui)
    panel = panel_of(gui)
    assert panel.run()
    gui.ctx.settings.set("sim.shots", 512)
    qtbot.waitUntil(lambda: panel._result is not None, timeout=120000)
    delivered.set()
    qtbot.waitUntil(lambda: not panel.running, timeout=120000)
    QApplication.processEvents()
    assert panel.is_stale() and "舊的結果" in panel.note.text()


def test_changing_the_noise_profile_does_not_make_the_comparison_stale(gui, qtbot) -> None:
    """比較自己指定要用哪些雜訊設定，主設定裡的雜訊改了不影響已經算好的比較。"""
    bell(gui)
    panel = panel_of(gui)
    panel.set_checked({"profile_does_not_exist"})
    panel.set_checked({"current"})
    run_and_wait(panel, qtbot)
    gui.ctx.settings.set("sim.p2", 0.2)
    assert not panel.is_stale()


def test_state_round_trips_through_the_workspace(gui) -> None:
    gui.ctx.noise_profiles.save(NoiseProfile(True, 0.01, 0.01, 0.0), "甲")
    panel = panel_of(gui)
    panel.add_fake_backend("FakeLimaV2")
    panel.set_checked({"profile:甲", "backend:FakeLimaV2"})
    panel._set_basis("X")
    state = panel.save_state()
    panel.set_checked(set())
    panel._backends.clear()
    panel._set_basis("Z")
    panel.restore_state(state)
    assert panel._basis == "X" and panel._backends == ["FakeLimaV2"]
    assert panel.checked_keys() == {"profile:甲", "backend:FakeLimaV2"}


def test_chart_and_table_are_two_views_of_the_same_result(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    run_and_wait(panel, qtbot)
    assert panel.result_stack.currentWidget() is panel.figure and panel.mode_control.isVisibleTo(
        panel
    )
    panel._set_view("table")
    assert panel.result_stack.currentWidget() is panel.table
    assert not panel.mode_control.isVisibleTo(panel)  # 表沒有「計數／機率」
    panel._set_view("chart")
    assert panel.result_stack.currentWidget() is panel.figure


def test_ctrl_c_copies_the_clicked_row_of_the_table(gui, qtbot) -> None:
    """這張表不能選取，點一列只有藍色外框。以前電路上有選取閘時，Ctrl+C 複製到的是閘。"""
    bell(gui)
    panel = panel_of(gui)
    run_and_wait(panel, qtbot)
    panel._set_view("table")
    QApplication.processEvents()
    table = panel.table
    gui.window.activateWindow()
    cell = table.visualItemRect(table.item(1, 1)).center()
    qtbot.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=cell)
    qtbot.waitUntil(table.hasFocus)
    gui.ctx.selection.set({gui.ctx.document.model.operations[0].id})
    QApplication.clipboard().clear()
    qtbot.keyClick(table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    row = [table.item(1, column).text() for column in range(table.columnCount())]
    assert QApplication.clipboard().text() == "\t".join(row)
    assert gui.ctx.clipboard == []


def test_the_comparison_runs_in_the_resident_worker_process(gui, qtbot, monkeypatch) -> None:
    """用獨立行程算：不和介面搶 GIL（介面不會被擋住），取消就是結束行程。"""
    monkeypatch.setattr(ComparePanel, "USE_PROCESS", True)
    bell(gui)
    panel = panel_of(gui)
    qtbot.waitUntil(lambda: panel._worker is not None and panel._worker.alive, timeout=30000)
    pid = panel._worker._proc.pid  # showEvent 已經先把行程開好
    run_and_wait(panel, qtbot)
    assert panel._worker._proc.pid == pid  # 沿用同一個行程
    assert [r.label for r in panel._result.rows] == ["理想", "目前的雜訊設定"]
    run_and_wait(panel, qtbot)  # 第二次也行（行程是常駐的）
    panel._worker.stop()


def test_cancelling_kills_the_worker_and_the_next_run_starts_a_new_one(
    gui, qtbot, monkeypatch
) -> None:
    monkeypatch.setattr(ComparePanel, "USE_PROCESS", True)
    bell(gui)
    panel = panel_of(gui)
    panel.add_fake_backend("FakeSherbrooke")  # 夠大，一定來得及取消
    panel.set_checked({"backend:FakeSherbrooke"})
    assert panel.run()
    qtbot.waitUntil(lambda: panel.cancel_button.isVisibleTo(panel), timeout=5000)
    panel.cancel()
    # 執行緒結束時，它送出的訊號可能還沒處理，文字還是舊的；要等訊號都處理完
    qtbot.waitUntil(lambda: not compare_panel._JOBS, timeout=30000)
    assert panel.note.text() == gui.ctx.tr("compare.cancelled") and panel._result is None
    panel.set_checked({"current"})
    run_and_wait(panel, qtbot)  # 行程被結束後，下一次自動重開
    assert panel._result is not None
    panel._worker.stop()


def test_if_the_worker_cannot_start_the_comparison_still_runs_in_a_thread(
    gui, qtbot, monkeypatch
) -> None:
    from qcs.core.sim.worker import WorkerProcess

    def broken(self):
        raise RuntimeError("An attempt has been made to start a new process before ...")

    monkeypatch.setattr(WorkerProcess, "start", broken)
    monkeypatch.setattr(ComparePanel, "USE_PROCESS", True)
    bell(gui)
    panel = panel_of(gui)
    run_and_wait(panel, qtbot)
    assert [r.label for r in panel._result.rows] == ["理想", "目前的雜訊設定"]


def test_a_circuit_too_wide_is_refused_before_the_job_starts(gui) -> None:
    for _ in range(4):
        gui.ctx.document.execute(AddQubit())
    panel = panel_of(gui)
    panel.add_fake_backend("FakeManilaV2")  # 5 位元，電路 6 位元
    assert not panel.run()
    assert panel._job is None and "FakeManilaV2" in panel.note.text()


def test_changing_the_backend_marks_the_result_stale(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    run_and_wait(panel, qtbot)
    assert not panel.is_stale()
    gui.ctx.settings.set("sim.backend", "aer_mps")
    assert panel.is_stale()
