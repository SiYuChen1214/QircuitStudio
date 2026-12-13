"""逐步檢視擴充（階段 5f 第 1 批）：固定基準（任意兩步比較）與「糾纏」頁。"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from qiskit.quantum_info import DensityMatrix, state_fidelity

from qcs.app.edits import AddOperation, AddQubit, RemoveLastQubit
from qcs.app.step_inspector import MODE_BEFORE_AFTER, MODE_PINNED
from qcs.core.inspector import IDEAL, NOISY
from qcs.core.inspector.entanglement import ENTROPY, NEGATIVITY
from qcs.gui.widgets.step_track import MIN_TRACK_WIDTH
from tests.gui.test_step_inspector import bell, panel_of, wait_ready
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui


def wait_curve(panel, qtbot) -> None:
    qtbot.waitUntil(lambda: panel.insp.curve_ready(), timeout=60000)
    QApplication.processEvents()


def show_entangle(panel) -> None:
    panel.page_control.set_value("entangle")
    panel._page_changed("entangle")
    QApplication.processEvents()


def test_new_commands_and_setting_are_registered(gui) -> None:
    for cid in (
        "inspect.mode_pinned",
        "inspect.pin_base",
        "inspect.curve_entropy",
        "inspect.curve_negativity",
        "inspect.pinned_ideal",
        "inspect.pinned_noisy",
    ):
        assert gui.ctx.commands.get(cid) is not None, cid
    assert gui.ctx.settings.get("inspect.curve_measure") == ENTROPY


def test_pin_base_compares_any_two_steps(gui, qtbot) -> None:
    bell(gui)
    gui.ctx.document.execute(AddOperation("x", (1,)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    gui.ctx.run_command("inspect.step_next")  # 第 1 步：H 之後
    gui.ctx.run_command("inspect.pin_base")
    assert insp.mode == MODE_PINNED and insp.base_step == 1
    assert panel.mode_control.value == MODE_PINNED
    gui.ctx.run_command("inspect.step_end")  # 第 3 步
    pair = insp.pair()
    assert pair.left.step == 1 and pair.right.step == 3
    tl = insp.timeline
    want = state_fidelity(tl.state(1), tl.state(3))
    assert abs(pair.delta.fidelity - want) < 1e-10
    # 表頭標出是哪兩步；步驟條上畫基準
    panel._render_page("metrics")
    headers = [panel.metrics.horizontalHeaderItem(c).text() for c in range(4)]
    assert "基準 · 第 1 步" in headers and "游標 · 第 3 步" in headers
    assert panel.slider.base() == 1
    # 兩顆球的標題也帶步驟（不能出現沒代換的 {step}）
    names = [sphere.name.get_text() for sphere in panel.figure.figure._qcs_bloch]
    assert names[0].startswith("基準 · 第 1 步") and names[1].startswith("游標 · 第 3 步")
    assert not any("{" in name for name in names)
    assert "第 1 步" in panel.status_label.full_text()
    # 換回前／後模式：步驟條上不再畫基準
    gui.ctx.run_command("inspect.mode_before_after")
    assert panel.slider.base() is None


def test_pinned_base_can_compare_the_noisy_states(gui, qtbot) -> None:
    apply_bell_noise_preset(gui.ctx)
    panel = panel_of(gui)
    qtbot.waitUntil(
        lambda: panel.insp.timeline is not None and panel.insp.timeline.has_noisy, timeout=60000
    )
    wait_ready(panel, qtbot)
    insp = panel.insp
    box = panel.pinned_kind_box
    assert not box.isVisibleTo(panel)  # 前／後模式：沒有這個選單
    gui.ctx.run_command("inspect.step_next")
    gui.ctx.run_command("inspect.pin_base")
    assert box.isVisibleTo(panel) and box.currentData() == IDEAL
    assert box.model().item(1).isEnabled()
    gui.ctx.run_command("inspect.pinned_noisy")
    assert insp.pinned_kind == NOISY and insp.pinned_effective_kind == NOISY
    assert box.currentData() == NOISY
    gui.ctx.run_command("inspect.step_end")
    pair = insp.pair()
    tl = insp.timeline
    want = state_fidelity(DensityMatrix(tl.state(1, NOISY)), DensityMatrix(tl.state(2, NOISY)))
    assert abs(pair.delta.fidelity - want) < 1e-9
    assert pair.delta.fidelity != tl.compare_steps(1, 2).fidelity  # 真的換成雜訊態了
    panel._render_page("metrics")
    headers = [panel.metrics.horizontalHeaderItem(c).text() for c in range(4)]
    assert "基準（雜訊）· 第 1 步" in headers and "游標（雜訊）· 第 2 步" in headers
    names = [sphere.name.get_text() for sphere in panel.figure.figure._qcs_bloch]
    assert names[0].startswith("基準（雜訊）· 第 1 步")
    # 在選單上選回理想：同一組步驟改比理想態
    box.setCurrentIndex(0)
    assert insp.pinned_kind == IDEAL and insp.pair().left_label == "inspect.side.base"
    gui.ctx.run_command("inspect.mode_before_after")
    assert insp.mode == MODE_BEFORE_AFTER and not box.isVisibleTo(panel)


def test_pinned_noisy_falls_back_to_ideal_when_noise_is_off(gui, qtbot) -> None:
    gui.ctx.settings.set("sim.noise_enabled", False)  # 預設是開的
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    assert not insp.timeline.has_noisy
    gui.ctx.run_command("inspect.pinned_noisy")  # 也會切到固定基準模式
    assert insp.mode == MODE_PINNED and insp.pinned_kind == NOISY
    assert insp.pinned_effective_kind == IDEAL
    pair = insp.pair()
    assert pair.left_label == "inspect.side.base" and pair.delta is not None
    box = panel.pinned_kind_box
    assert box.currentData() == IDEAL and not box.model().item(1).isEnabled()
    assert "雜訊是關閉的" in panel.status_label.full_text()


def test_step_track_is_wide_enough_to_read_as_a_slider(gui, qtbot) -> None:
    """使用者回報：停靠時步驟條只剩約 50 px，白色圓鈕蓋滿軌道，看起來像開關。"""
    gui.window.resize(1280, 720)
    gui.ctx.run_command("workspace.switch_2")  # 分析工作區：逐步檢視停靠在結果區
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    for _ in range(5):
        QApplication.processEvents()
    assert panel.slider.width() >= MIN_TRACK_WIDTH
    # 寬度和文字長短無關：移動游標時步驟條不會忽寬忽窄
    before = panel.slider.width()
    gui.ctx.run_command("inspect.step_end")
    QApplication.processEvents()
    assert panel.slider.width() == before


def test_base_ring_stays_legible_when_the_thumb_covers_it(gui, qtbot) -> None:
    from qcs.app.style.contrast import contrast_ratio

    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    track = panel.slider
    gui.ctx.run_command("inspect.pin_base")  # 基準＝游標＝第 0 步：圈在藍色圓鈕上
    track._head.jump(float(track.value()))
    assert track.base() == 0 and track.base_ring_color_key() == "slider.thumb.on"
    tokens = gui.theme.tokens
    assert contrast_ratio(tokens[track.base_ring_color_key()], tokens["slider.thumb"]) >= 4.5
    gui.ctx.run_command("inspect.step_end")
    track._head.jump(float(track.value()))  # 不等彈簧動畫
    assert track.base_ring_color_key() == "color.text"


def test_pinned_probability_chart_keeps_both_series_when_base_equals_cursor(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    gui.ctx.run_command("inspect.step_end")
    gui.ctx.run_command("inspect.pin_base")  # 基準＝游標＝第 2 步
    panel._render_page("prob")
    fig = panel.prob_view.figure
    labels = fig.axes[0].get_legend_handles_labels()[1]
    assert any("基準" in s for s in labels) and any("游標" in s for s in labels)


def test_base_step_is_clamped_after_the_circuit_gets_shorter(gui, qtbot) -> None:
    bell(gui)
    gui.ctx.document.execute(AddOperation("x", (1,)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    gui.ctx.run_command("inspect.step_end")
    gui.ctx.run_command("inspect.pin_base")
    assert panel.insp.base_step == 3
    gui.ctx.run_command("edit.undo")  # 少了 X：只剩 2 步
    wait_ready(panel, qtbot)
    assert panel.insp.base_step <= 2 and panel.insp.pair() is not None


def test_entangle_page_draws_the_curve_and_follows_the_cursor(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    show_entangle(panel)
    wait_curve(panel, qtbot)
    assert panel.curve_stack.currentIndex() == 1
    data = panel.insp.curve
    assert np.allclose(data.ideal.entropy, [0, 0, 1], atol=1e-10)
    fig = panel.curve_view.figure
    line = fig._qcs_curve[1]
    assert list(line.get_xdata()) == [0, 0]
    gui.ctx.run_command("inspect.step_end")
    assert panel.curve_view.figure is fig  # 只移動游標，不整張重畫
    assert list(line.get_xdata()) == [2, 2]
    assert "第 2 步" in panel.curve_note.text() and "1.0000" in panel.curve_note.text()
    assert panel.partition_button.text() == "A：q[0] ｜ B：q[1]"


def test_switching_the_measure_redraws_without_a_new_job(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    show_entangle(panel)
    wait_curve(panel, qtbot)
    job = panel.runner._curve_job
    old = panel.curve_view.figure
    gui.ctx.run_command("inspect.curve_negativity")
    assert gui.ctx.settings.get("inspect.curve_measure") == NEGATIVITY
    assert panel.measure_control.value == NEGATIVITY
    assert panel.runner._curve_job is job  # 兩種量一次算好：切換只重畫
    assert panel.curve_view.figure is not old
    assert "E_N" in panel.curve_view.figure.axes[0].get_ylabel()
    assert "E_N" in panel.curve_note.text()


def test_changing_the_bipartition_recomputes_and_rejects_an_empty_side(gui, qtbot) -> None:
    doc = gui.ctx.document  # 3 個位元的 GHZ
    while doc.model.num_qubits < 3:
        doc.execute(AddQubit())
    doc.execute(AddOperation("h", (0,)))
    doc.execute(AddOperation("cx", (0, 1)))
    doc.execute(AddOperation("cx", (1, 2)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    show_entangle(panel)
    wait_curve(panel, qtbot)
    insp = panel.insp
    assert insp.partition == (0,)
    assert insp.set_partition((0, 1))
    assert not insp.curve_ready()  # 新的二分：要重算
    wait_curve(panel, qtbot)
    assert insp.curve.subsystem == (0, 1)
    assert abs(insp.curve.ideal.entropy[-1] - 1) < 1e-10  # GHZ：任何切法都是 1 位元
    # 選單：把 A 的位元全部取消（A 變空的）不會生效
    panel._fill_partition_menu()
    actions = {a.objectName(): a for a in panel.partition_menu.actions()}
    actions["InspectPartition_0"].setChecked(False)
    assert insp.partition == (1,)
    actions["InspectPartition_1"].setChecked(False)
    assert insp.partition == (1,)  # 取消最後一個：不合法，維持原狀
    actions["InspectPartitionReset"].trigger()
    assert insp.partition == (0,)


def test_one_qubit_explains_why_there_is_no_curve(gui, qtbot) -> None:
    doc = gui.ctx.document
    while doc.model.num_qubits > 1:
        doc.execute(RemoveLastQubit())
    doc.execute(AddOperation("h", (0,)))
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    show_entangle(panel)
    assert panel.curve_stack.currentIndex() == 0
    assert "1 個量子位元" in panel.curve_empty.title_label.text()
    assert not panel.partition_button.isEnabled()


def test_clicking_the_chart_moves_the_cursor(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    show_entangle(panel)
    wait_curve(panel, qtbot)
    panel._curve_clicked(SimpleNamespace(inaxes=object(), xdata=1.2))
    assert panel.insp.step == 1
    panel._curve_clicked(SimpleNamespace(inaxes=None, xdata=2.0))  # 點在座標軸外：不動
    assert panel.insp.step == 1


def test_noisy_curve_is_drawn_and_mixed_states_are_explained(gui, qtbot) -> None:
    apply_bell_noise_preset(gui.ctx)
    panel = panel_of(gui)
    qtbot.waitUntil(
        lambda: panel.insp.timeline is not None and panel.insp.timeline.has_noisy, timeout=60000
    )
    wait_ready(panel, qtbot)
    show_entangle(panel)
    wait_curve(panel, qtbot)
    data = panel.insp.curve
    assert data.noisy is not None and not data.noisy.pure[1:].any()
    assert "混態" in panel.curve_note.text()
    labels = panel.curve_view.figure.axes[0].get_legend_handles_labels()[1]
    assert "含雜訊" in labels


def test_a_stale_curve_result_is_dropped(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    insp = panel.insp
    old_key = insp.curve_key()
    gui.ctx.document.execute(AddOperation("x", (1,)))
    wait_ready(panel, qtbot)
    assert insp.curve_key() != old_key
    assert not insp.accept_curve(old_key, None, "boom")
    assert not insp.curve_failed()
