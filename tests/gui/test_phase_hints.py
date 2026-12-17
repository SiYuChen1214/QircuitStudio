"""相位的數值提示（色環、狀態向量長條）、步驟性質標示、取樣結果與解析機率的區分。"""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.step_inspector import READY, inspector_of
from qcs.gui.widgets.phase_wheel import SIZE, PhaseWheel

pytestmark = pytest.mark.gui


def dock_widget(gui, panel_id: str):
    dock = gui.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def ready(gui, qtbot):
    panel = dock_widget(gui, "results.steps")
    insp = panel.insp
    qtbot.waitUntil(
        lambda: insp.status == READY and insp.timeline.revision == gui.ctx.document.revision,
        timeout=60000,
    )
    QApplication.processEvents()
    return panel


# ── 色環 ───────────────────────────────────────────────
def test_phase_wheel_reports_the_phase_under_the_mouse(qapp) -> None:
    wheel = PhaseWheel()
    c = SIZE / 2
    assert wheel.phase_at(c + 15, c) == pytest.approx(0.0)  # 右邊 = 0
    assert wheel.phase_at(c, c - 15) == pytest.approx(math.pi / 2)  # 上方 = π/2（畫面 y 向下）
    assert wheel.phase_at(c - 15, c) == pytest.approx(math.pi)
    assert wheel.phase_at(c, c + 15) == pytest.approx(3 * math.pi / 2)
    assert wheel.phase_at(c, c) is None  # 中心（「相位」兩個字）不是環
    assert wheel.phase_at(0, 0) is None  # 圓角外面


def test_phase_wheel_tip_uses_the_angle_unit_and_shows_the_other_one(qapp) -> None:
    wheel = PhaseWheel()
    assert wheel.tip_text(math.pi / 2) == "相位 0.5000π（90.00°）"
    wheel.unit = lambda: "deg"
    assert wheel.tip_text(math.pi / 2) == "相位 90.00°（0.5000π）"


def test_bloch_panel_wheel_follows_the_angle_setting(gui) -> None:
    bloch = dock_widget(gui, "results.bloch")
    gui.ctx.settings.set("edit.angle_unit", "deg")
    assert bloch.wheel.unit() == "deg"


# ── 狀態向量長條 ───────────────────────────────────────
def hover(panel, x: float, y: float):
    fig = panel.figure.figure
    return SimpleNamespace(inaxes=fig.axes[0], xdata=x, ydata=y)


def test_statevector_bar_tip_shows_state_amplitude_probability_phase(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("z", (0,)))
    sv = dock_widget(gui, "results.statevector")
    qtbot.waitUntil(lambda: gui.ctx.results.statevector is not None, timeout=30000)
    sv.refresh()
    # 橫軸依介面順序（最左邊是 q0）：q0 做 H 然後 Z，|10⟩ 是第 3 根長條（x = 2）
    tip = sv.bar_tip(hover(sv, 2, 0.3))  # |10⟩：振幅 −1/√2
    assert tip is not None
    assert "|10⟩" in tip and "-0.7071" in tip and "0.5000" in tip and "1.0000π" in tip
    zero = sv.bar_tip(hover(sv, 1, 0.01))  # |01⟩ 振幅 0：相位 N/A，不是 0
    assert zero is not None and "N/A" in zero
    assert sv.bar_tip(hover(sv, 2, 0.9)) is None  # 長條上方的空白
    assert sv.bar_tip(hover(sv, 9, 0.1)) is None  # 沒有這根長條
    gui.ctx.settings.set("edit.angle_unit", "deg")
    assert "180.00°" in sv.bar_tip(hover(sv, 2, 0.3))


# ── 步驟的性質 ─────────────────────────────────────────
def test_stage_distinguishes_intermediate_final_and_measured_states(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("measure", (0,)))
    gui.ctx.document.execute(AddOperation("h", (0,)))
    panel = ready(gui, qtbot)
    insp = panel.insp
    assert [insp.stage(k) for k in range(4)] == ["initial", "intermediate", "ensemble", "ensemble"]
    gui.ctx.run_command("inspect.step_reset")
    assert "初始態" in panel.step_label.full_text()
    insp.set_step(1)
    assert "中間態" in panel.step_label.full_text()
    insp.set_step(2)
    assert "整體態" in panel.step_label.full_text()


def test_final_state_is_labelled_and_not_confused_with_a_sampled_output(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    panel = ready(gui, qtbot)
    insp = panel.insp
    insp.set_step(2)
    assert insp.stage() == "final" and "最終態" in panel.step_label.full_text()
    # 還沒執行：機率頁只有解析機率（兩個態），沒有取樣結果
    panel.page_control.set_value("prob")
    panel._page_changed("prob")
    legend = [t.get_text() for t in panel.prob_view.figure.axes[0].get_legend().get_texts()]
    assert not any("取樣" in t for t in legend)
    # 執行後：最後一步多一組「取樣結果（shots，估計值）」；中間的步驟沒有
    gui.ctx.settings.set("sim.shots", 512)
    gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.result_state() == "valid", timeout=120000)
    panel._render_page("prob")
    legend = [t.get_text() for t in panel.prob_view.figure.axes[0].get_legend().get_texts()]
    assert any("取樣結果" in t and "512" in t for t in legend)
    insp.set_step(1)
    panel._render_page("prob")
    legend = [t.get_text() for t in panel.prob_view.figure.axes[0].get_legend().get_texts()]
    assert not any("取樣" in t for t in legend)


def test_sampled_series_is_close_to_the_exact_probabilities(gui, qtbot) -> None:
    """取樣是估計：和解析機率差在 5σ 以內，但兩者在圖上是不同的系列。"""
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    gui.ctx.settings.set("sim.noise_enabled", False)
    gui.ctx.settings.set("sim.shots", 4096)
    panel = ready(gui, qtbot)
    panel.insp.set_step(2)
    gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.result_state() == "valid", timeout=120000)
    counts, shots = panel._sampled_counts(panel.insp.pair())
    exact = panel.insp.pair().right.probabilities
    for i, p in enumerate(exact):
        sigma = max(math.sqrt(p * (1 - p) / shots), 1e-9)
        assert abs(counts.get(format(i, "02b"), 0) / shots - p) < 5 * sigma + 1e-9
    assert np.isclose(exact.sum(), 1.0) and inspector_of(gui.ctx) is panel.insp
