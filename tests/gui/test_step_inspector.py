"""「逐步檢視」面板：步驟選取、單步、播放、前後／理想雜訊比較、雙球同步、過期結果丟棄。"""

from __future__ import annotations

import math

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation, RemoveOperations
from qcs.app.step_inspector import READY, inspector_of
from qcs.app.style.contrast import contrast_ratio
from qcs.app.style.oklch import hex_to_oklch, rgb_to_hex
from qcs.app.style.themes import BUILTIN_THEMES
from qcs.app.style.tokens import build_tokens, solid_color
from qcs.core.model import NoiseProfile
from qcs.core.viz import phase_base, phase_color
from qcs.gui.panels.step_inspector import (
    NA,
    basis_label,
    format_angle,
    phase_rows,
    phase_text_color,
)
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui

PANEL = "results.steps"


def panel_of(gui):
    dock = gui.window.docking.docks[PANEL]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def wait_ready(panel, qtbot) -> None:
    insp = panel.insp
    qtbot.waitUntil(
        lambda: (
            insp.status == READY
            and insp.timeline is not None
            and insp.timeline.revision == panel.ctx.document.revision
        ),
        timeout=60000,
    )
    QApplication.processEvents()


def test_registered_with_commands_and_in_analysis_workspace(gui) -> None:
    from qcs.app.workspaces import ALL_PANELS, BUILTINS

    assert PANEL in gui.window.docking.docks and PANEL in ALL_PANELS
    assert PANEL in next(b for b in BUILTINS if b.id == "builtin.analysis").panels
    for cid in (
        "inspect.step_next",
        "inspect.step_prev",
        "inspect.step_reset",
        "inspect.step_end",
        "inspect.play_toggle",
        "inspect.mode_before_after",
        "inspect.mode_ideal_noisy",
        "inspect.speed_up",
        "inspect.speed_down",
        f"view.show_panel.{PANEL}",
    ):
        assert gui.ctx.commands.get(cid) is not None, cid
    assert gui.ctx.settings.get("inspect.speed") == "1"


def test_empty_circuit_shows_empty_state(gui) -> None:
    panel = panel_of(gui)
    assert panel.stack.currentIndex() == 0
    assert not panel.buttons["next"].isEnabled()
    assert not gui.ctx.commands.is_enabled("inspect.step_next", gui.ctx.command_context)


def test_stepping_updates_every_view_in_sync(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    assert panel.stack.currentIndex() == 1
    # 預設停在第 0 步：沒有「作用前」，只有一顆球
    assert insp.step == 0 and len(panel.figure.figure._qcs_bloch) == 1
    gui.ctx.run_command("inspect.step_next")
    assert insp.step == 1 and panel.slider.value() == 1
    assert len(panel.figure.figure._qcs_bloch) == 2  # 前、後兩顆球
    assert "H" in panel.step_label.text() or "1" in panel.step_label.text()
    # H 之後 q0 在 +x：右球的向量
    pair = insp.pair()
    assert np.allclose(pair.right.bloch[0], (1, 0, 0), atol=1e-9)
    assert np.allclose(pair.left.bloch[0], (0, 0, 1), atol=1e-9)
    gui.ctx.run_command("inspect.step_next")
    pair = insp.pair()
    assert np.allclose(pair.right.bloch[0], (0, 0, 0), atol=1e-9)  # 糾纏：|r| = 0
    gui.ctx.run_command("inspect.step_reset")
    assert insp.step == 0 and not panel.buttons["prev"].isEnabled()
    gui.ctx.run_command("inspect.step_end")
    assert insp.step == 2 and not panel.buttons["next"].isEnabled()
    # 指標表的內容跟著步驟走
    panel._render_page("metrics")
    names = [panel.metrics.item(r, 0).text() for r in range(panel.metrics.rowCount())]
    assert any("純度" in n for n in names)


@pytest.mark.parametrize(("width", "axis"), [(320, 0), (150, 1)], ids=["side-by-side", "stacked"])
def test_first_step_slides_the_bloch_sphere_from_center_into_place(gui, qtbot, width, axis) -> None:
    """寬的時候左右排，又窄又高的時候上下排。兩種都從原本那顆球的位置滑過去，不直接跳。"""
    bell(gui)
    panel = panel_of(gui)
    if axis == 1:  # 球的高度跟著結果區：結果區高的時候才會上下排
        gui.window.resize(1280, 1100)
        gui.window.docking.set_canvas_ratio(gui.window.docking.CANVAS_RATIOS["results"])
    panel.figure.setFixedWidth(width)
    wait_ready(panel, qtbot)
    gui.ctx.settings.set("appearance.motion", "on")
    start = panel.figure.figure.axes[0].get_position(original=True).bounds

    gui.ctx.run_command("inspect.step_next")
    panel._spring_timer.stop()  # 先停在起點，等新的圖變成面板裡的大小
    fig = panel.figure.figure
    qtbot.waitUntil(lambda: fig.get_size_inches()[0] * fig.dpi < width + 1)

    def centers() -> list[float]:
        boxes = [ax.get_position(original=True).bounds for ax in fig.axes]
        return [box[axis] + box[axis + 2] / 2 for box in boxes]

    center = start[axis] + start[axis + 2] / 2
    assert centers() == pytest.approx([center, center])
    targets = [box[axis] + box[axis + 2] / 2 for box in fig._qcs_split_targets]
    # 「前」在左邊；上下排的時候在上面（圖的 y 往上增加）
    assert targets[0] < center < targets[1] if axis == 0 else targets[0] > center > targets[1]
    panel._springs[0].step(0.08)
    panel._apply_springs()
    for now, target in zip(centers(), targets, strict=True):
        assert min(center, target) < now < max(center, target)
    panel._spring_timer.start()
    qtbot.waitUntil(lambda: centers() == pytest.approx(targets), timeout=3000)


def test_slider_and_selection_follow_each_other(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    panel.slider.setValue(2)
    assert panel.insp.step == 2
    first = gui.ctx.document.model.operations[0].id
    gui.ctx.selection.set({first})  # 在畫布上點第一個閘
    assert panel.insp.step == 1
    gui.ctx.selection.set(
        {gui.ctx.document.model.operations[0].id, gui.ctx.document.model.operations[1].id}
    )
    assert panel.insp.step == 1  # 多選不移動游標


def test_canvas_marker_follows_cursor_and_click_moves_it(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    view = gui.ctx.services["canvas_view"]
    gui.ctx.run_command("inspect.step_next")
    assert view.scene_._step_marker is not None
    x1 = view.scene_._step_marker.line().x1()
    gui.ctx.run_command("inspect.step_next")
    assert view.scene_._step_marker.line().x1() > x1
    gui.ctx.run_command("inspect.step_reset")
    assert view.scene_._step_marker is not None  # 第 0 步：標線在最左邊
    view.rebuild()  # 重畫場景後標線還在
    assert view.scene_._step_marker is not None
    panel.hide()
    QApplication.processEvents()
    assert view.scene_._step_marker is None


def test_play_advances_and_stops_at_end(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    gui.ctx.settings.set("inspect.speed", "4")
    assert insp.interval_ms == 200
    gui.ctx.run_command("inspect.play_toggle")
    assert insp.playing and panel.buttons["play"].text() == "⏸"
    qtbot.waitUntil(lambda: not insp.playing, timeout=5000)
    assert insp.step == insp.last_step == 2
    assert panel.buttons["play"].text() == "⏵"
    # 在最後一步再按播放：從頭來過
    gui.ctx.run_command("inspect.play_toggle")
    assert insp.playing and insp.step == 0
    gui.ctx.run_command("inspect.play_toggle")
    assert not insp.playing


def test_manual_step_stops_playback(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    gui.ctx.run_command("inspect.play_toggle")
    assert insp.playing
    gui.ctx.run_command("inspect.step_prev")
    assert not insp.playing


def test_playback_does_not_resimulate(gui, qtbot, monkeypatch) -> None:
    """播放只是查表：途中不該再呼叫任何模擬。"""
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    import qcs.gui.jobs.inspector_job as job_mod

    calls: list[int] = []
    monkeypatch.setattr(job_mod, "build_timeline", lambda *a, **k: calls.append(1))
    gui.ctx.settings.set("inspect.speed", "4")
    gui.ctx.run_command("inspect.play_toggle")
    qtbot.waitUntil(lambda: not panel.insp.playing, timeout=5000)
    assert calls == []


def test_editing_invalidates_and_stale_results_are_dropped(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    old_rev = insp.timeline.revision
    gui.ctx.document.execute(AddOperation("x", (1,)))
    assert insp.status != READY  # 編輯後馬上標為計算中
    # 舊版本的結果晚到：丟棄
    assert insp.accept(old_rev, insp.timeline) is False
    wait_ready(panel, qtbot)
    assert insp.timeline.revision == gui.ctx.document.revision
    assert insp.timeline.num_steps == 3
    # 刪掉閘：游標不會超出範圍
    insp.set_step(3)
    last = gui.ctx.document.model.operations[-1].id
    gui.ctx.document.execute(RemoveOperations({last}))
    assert insp.step <= 2
    wait_ready(panel, qtbot)


def test_rapid_edits_converge_to_latest_revision(gui, qtbot) -> None:
    panel = panel_of(gui)
    for _ in range(8):
        gui.ctx.document.execute(AddOperation("h", (0,)))
    wait_ready(panel, qtbot)
    assert panel.insp.timeline.num_steps == 8
    # 8 個 H：偶數個，回到 |0⟩
    assert np.allclose(panel.insp.timeline.state(8), [1, 0, 0, 0], atol=1e-12)


def test_ideal_noisy_mode_needs_noise(gui, qtbot) -> None:
    bell(gui)
    gui.ctx.settings.set("sim.noise_enabled", False)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    gui.ctx.run_command("inspect.mode_ideal_noisy")
    pair = panel.insp.pair()
    assert pair.right is None and pair.reason == "off"
    assert "雜訊" in panel.status_label.text()
    assert len(panel.figure.figure._qcs_bloch) == 1  # 沒有雜訊態：只有理想那顆球


def test_ideal_noisy_mode_with_noise(gui, qtbot) -> None:
    bell(gui)
    apply_bell_noise_preset(gui.ctx)  # 雜訊開、p1=0.01、p2=0.05
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    assert insp.timeline.has_noisy
    gui.ctx.run_command("inspect.mode_ideal_noisy")
    gui.ctx.run_command("inspect.step_end")
    pair = insp.pair()
    assert pair.left is not None and pair.right is not None
    assert pair.right.purity < pair.left.purity
    assert 0.9 < pair.delta.fidelity < 1.0
    assert len(panel.figure.figure._qcs_bloch) == 2
    # 兩顆球永遠同一個視角
    panel.figure.set_view(10.0, 80.0, 0.0)
    elevs = {round(ax.elev, 6) for ax in panel.figure.figure.axes}
    assert elevs == {10.0}
    # 保真度與 run_simulation 一致
    from qcs.app.experiment import experiment_from_settings
    from qcs.core.sim import SimRequest, run_simulation

    exp = experiment_from_settings(gui.ctx.settings)
    res = run_simulation(SimRequest(gui.ctx.document.model.snapshot(), exp))
    assert pair.delta.fidelity == pytest.approx(res.fidelity, abs=1e-12)


def test_reset_view_button_restores_both_spheres_and_zoom(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    gui.ctx.run_command("inspect.step_next")
    gui.ctx.settings.set("appearance.motion", "off")
    panel.figure.set_view(10.0, 80.0, 25.0)
    panel.figure.set_zoom(1.5)

    panel.reset_view_button.click()

    assert panel.figure.current_view() == pytest.approx((30.0, 40.0))
    assert panel.figure.current_roll() == pytest.approx(0.0)
    assert panel.figure.zoom() == pytest.approx(1.0)
    assert len(panel.figure.figure._qcs_bloch) == 2


def test_noise_setting_change_rebuilds_timeline(gui, qtbot) -> None:
    bell(gui)
    gui.ctx.settings.set("sim.noise_enabled", False)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    assert not panel.insp.timeline.has_noisy
    apply_bell_noise_preset(gui.ctx)
    qtbot.waitUntil(
        lambda: panel.insp.timeline is not None and panel.insp.timeline.has_noisy, timeout=60000
    )


def test_qubit_selector_changes_sphere(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("x", (1,)))
    gui.ctx.document.execute(AddOperation("h", (0,)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    panel.insp.set_step(2)
    panel.insp.set_qubit(1)
    QApplication.processEvents()
    vec = panel.figure.figure._qcs_bloch[-1].info
    assert (vec.x, vec.y, vec.z) == pytest.approx((0, 0, -1), abs=1e-9)  # q1 = |1⟩
    assert "q[1]" in panel.figure.figure._qcs_bloch[-1].name.get_text()


def test_phase_page_highlights_z_on_plus(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("z", (0,)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    panel.insp.set_step(2)
    panel.page_control.set_value("phase")
    panel._page_changed("phase")
    table = panel.phase_table
    assert table.rowCount() == 4  # 預設 2 個位元：|00⟩ |01⟩ |10⟩ |11⟩
    assert table.item(0, 5).text() == "0.0000π"
    # 最左邊是 q0：第 2 列是 |10⟩（q0 = 1）
    assert table.item(2, 5).text() == "1.0000π"  # H 之後 Z：q0 = 1 的相位翻 π
    assert table.item(1, 5).text() == NA  # 振幅 0 的基底態：相位未定義，不是 0
    assert table.item(2, 5).background().color().alpha() > 0  # 相位差高亮
    table.selectRow(2)
    assert panel._phase_row == 2  # 批次填表後恢復選取訊號
    gui.ctx.settings.set("edit.angle_unit", "deg")
    panel._render_page("phase")
    assert table.item(2, 5).text() == "180.00°"
    assert table.selectionModel().selectedRows()[0].row() == 2
    assert not table.signalsBlocked()
    for column in range(6):  # 欄寬跟著內容，數字不會被截斷
        assert table.columnWidth(column) >= table.sizeHintForColumn(column)
    panel.insp.set_step(1)
    assert table.item(2, 5).text() == NA  # 不能留下上一步的內容與高亮
    assert table.item(2, 5).background().style() == Qt.BrushStyle.NoBrush


def test_phase_is_na_for_mixed_and_undefined(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("x", (0,)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    panel.insp.set_step(1)
    panel._page_changed("phase")
    table = panel.phase_table
    assert all(
        table.item(r, 5).text() == NA for r in range(table.rowCount())
    )  # X|0⟩ = |1⟩：沒有共同基底態
    assert panel.dial.shown_after() == pytest.approx(0.0) or panel.dial.shown_after() is None


def test_condition_is_supported_by_branching(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("measure", (0,)))
    gui.ctx.document.execute(AddOperation("x", (1,), condition=(0, 1)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    assert insp.last_step == 3 and insp.timeline.blocked_reason is None
    insp.end()
    assert insp.step == 3
    pair = insp.pair()
    assert np.allclose(np.real(np.diag(pair.right.state)), [0.5, 0, 0, 0.5])
    assert "整體態" in panel.status_label.text()  # 測量之後顯示的是整體態


def test_too_many_classical_bits_blocks_cursor_with_a_reason(gui, qtbot) -> None:
    from qcs.core.inspector.branching import MAX_BRANCH_CLBITS

    gui.ctx.document.execute(AddOperation("h", (0,)))
    for c in range(MAX_BRANCH_CLBITS + 1):
        gui.ctx.document.execute(AddOperation("measure", (0,), clbits=(c,)))
    gui.ctx.document.execute(AddOperation("x", (0,), condition=(0, 1)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    assert insp.last_step == MAX_BRANCH_CLBITS + 2
    insp.end()
    assert insp.step == insp.last_step
    assert "條件" in panel.status_label.full_text()


def test_too_many_qubits_shows_message(gui, qtbot) -> None:
    from qcs.app.edits import AddQubit

    gui.ctx.document.execute(AddOperation("h", (0,)))
    for _ in range(15):  # 預設 2 個位元 → 17 個
        gui.ctx.document.execute(AddQubit())
    panel = panel_of(gui)
    qtbot.waitUntil(lambda: panel.insp.status == "toolarge", timeout=30000)
    assert panel.stack.currentIndex() == 0
    assert "16" in panel.empty.body_label.text()


def test_keyboard_navigation(gui, qtbot) -> None:
    from PySide6.QtCore import Qt

    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    qtbot.keyClick(panel, Qt.Key.Key_Right)
    assert panel.insp.step == 1
    qtbot.keyClick(panel, Qt.Key.Key_End)
    assert panel.insp.step == 2
    qtbot.keyClick(panel, Qt.Key.Key_Left)
    assert panel.insp.step == 1
    qtbot.keyClick(panel, Qt.Key.Key_Home)
    assert panel.insp.step == 0


def test_format_helpers() -> None:
    assert format_angle(None) == NA
    assert format_angle(np.pi / 2) == "0.5000π"
    assert format_angle(np.pi, "deg") == "180.00°"
    assert basis_label(5, 3) == "|101⟩"
    assert basis_label(1, 3) == "|100⟩"  # Qiskit 索引 1 是 q0 = 1；介面最左邊是 q0
    assert phase_rows(None, None) == []


def test_phase_text_is_readable_and_keeps_its_hue_in_every_theme() -> None:
    for name, spec in BUILTIN_THEMES.items():
        tokens = build_tokens(
            spec.mode, contrast=spec.contrast, surface=spec.surface, overrides=dict(spec.overrides)
        )
        background = solid_color(tokens, "glass.fill-strong")
        needed = 7.0 if spec.contrast == "high" else 4.5
        for degrees in range(-180, 181, 15):
            text = phase_text_color(math.radians(degrees), tokens)
            assert contrast_ratio(text, background) >= needed, (name, degrees, text)
            _lightness, chroma, hue = hex_to_oklch(text)
            wheel = rgb_to_hex(phase_color(math.radians(degrees), phase_base(tokens)))
            apart = abs(hue - hex_to_oklch(wheel)[2]) % 360
            assert chroma < 0.04 or min(apart, 360 - apart) < 25, (name, degrees, text)


def test_inspector_state_shared_by_context(gui) -> None:
    assert inspector_of(gui.ctx) is inspector_of(gui.ctx)
    assert NoiseProfile().enabled in (True, False)


def test_clicking_blank_canvas_moves_cursor_to_that_column(gui, qtbot) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from qcs.gui.canvas.scene import COL_W, LEFT, wire_y

    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    view = gui.ctx.services["canvas_view"]
    view.show()
    # 第 4 欄（沒有任何閘）的空白處 = 全部都執行完
    pos = view.mapFromScene(LEFT + 4 * COL_W + COL_W / 2, wire_y(0) + 20)
    assert view.op_at(pos) is None
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert panel.insp.step == 2
    # 第 0 欄、q1 那一條線（H 只在 q0）= 只執行完第 0 欄
    pos0 = view.mapFromScene(LEFT + 0 * COL_W + COL_W / 2, wire_y(1) + 20)
    assert view.op_at(pos0) is None
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos0)
    assert panel.insp.step == 1
    # 面板只是被蓋住（使用者還在用）：點空白處照樣移動游標
    panel.hide()
    QApplication.processEvents()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert panel.insp.step == 2
    # 放開（回到最後結果）之後，點空白處不再動游標
    panel.insp.release()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=pos0)
    assert panel.insp.step == 2


def test_step_marker_does_not_become_selectable(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    view = gui.ctx.services["canvas_view"]
    gui.ctx.run_command("inspect.step_next")
    marker = view.scene_._step_marker
    assert marker is not None and marker.data(0) is None  # 沒有 OP_ID：框選、點擊都碰不到


def test_marker_is_dotted_through_the_column_when_the_column_is_only_partly_done(
    gui, qtbot
) -> None:
    """同一欄有兩個閘（互不相關的位元）：只執行了第一個時，標線不能暗示整欄都做完了。"""
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("h", (1,)))  # 和上一個同在第 0 欄
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    view = gui.ctx.services["canvas_view"]
    insp = panel.insp
    insp.set_step(1)
    assert insp.marker_is_partial()
    marker = view.scene_._step_marker
    assert marker is not None and marker.pen().style() == Qt.PenStyle.DotLine
    insp.set_step(2)
    assert not insp.marker_is_partial()
    assert view.scene_._step_marker.pen().style() == Qt.PenStyle.DashLine


def test_noise_change_during_first_build_is_not_lost(gui, qtbot) -> None:
    """第一次計算還沒回來時雜訊設定又改了：最後留下的要是新設定算的。"""
    bell(gui)
    gui.ctx.settings.set("sim.noise_enabled", False)
    panel = panel_of(gui)
    runner = panel.runner
    insp = panel.insp
    gui.ctx.settings.set("sim.noise_enabled", True)  # 可能剛好在第一次計算途中
    wait_ready(panel, qtbot)
    qtbot.waitUntil(lambda: insp.timeline is not None and insp.timeline.has_noisy, timeout=60000)
    assert runner._noise_key == repr(runner._noise())


def test_shutdown_is_wired_to_the_main_window_not_to_the_panel(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    runner = gui.ctx.services["inspector_runner"]
    calls: list[int] = []
    runner.shutdown = lambda: calls.append(1)
    gui.window.close()
    assert calls == [1]


def test_step_change_cost_is_reasonable_at_large_n(gui, qtbot) -> None:
    """16 位元：切一步（組 pair＋算快照與差異）不能卡住介面（這裡只擋「秒級」的退步）。"""
    import time

    from qcs.app.edits import AddQubit

    for _ in range(14):
        gui.ctx.document.execute(AddQubit())
    for q in range(16):
        gui.ctx.document.execute(AddOperation("h", (q,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 15)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    started = time.perf_counter()
    for step in (5, 9, 14, 17):
        insp.set_step(step)
        QApplication.processEvents()
    per_step = (time.perf_counter() - started) / 4
    assert per_step < 2.0, per_step


def test_stepping_between_two_spheres_keeps_the_drawn_sphere_bodies(
    gui, qtbot, monkeypatch
) -> None:
    """換步驟只重畫箭頭與文字：3D 球面每步重畫會讓 Windows 的記憶體越用越多（issue #73）。"""
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    gui.ctx.settings.set("appearance.motion", "off")
    insp.set_step(1)  # 一顆球變兩顆：換一張圖
    canvas = panel.figure.canvas
    qtbot.waitExposed(canvas)
    qtbot.wait(100)
    insp.set_step(2)  # 版面沒變的第一步：順便留下底圖
    qtbot.waitUntil(lambda: canvas._backdrop is not None)
    assert len(panel.figure.figure._qcs_bloch) == 2
    body = panel.figure.figure.axes[0].collections[0]
    drawn: list[int] = []
    draw = body.draw
    monkeypatch.setattr(body, "draw", lambda renderer: drawn.append(1) or draw(renderer))

    insp.set_step(1)
    qtbot.wait(100)

    assert panel.figure.canvas is canvas
    assert not drawn
    shown = np.asarray(canvas.buffer_rgba()).copy()
    canvas.draw()
    full = np.asarray(canvas.buffer_rgba())
    np.testing.assert_array_equal(shown, full)
