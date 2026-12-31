"""進階圖表面板：六種圖、理想／含雜訊的切換、規模限制的說明、複製 LaTeX、面板的註冊。"""

from __future__ import annotations

import warnings

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation, AddQubit
from qcs.gui.metrics import RESULTS_FIGURE_MIN_HEIGHT
from qcs.gui.panels.advanced_figures import KINDS
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui

PANEL = "results.advanced"


def panel_of(gui):
    dock = gui.window.docking.docks[PANEL]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def wait_state(gui, qtbot) -> None:
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision, timeout=30000
    )


def drawn(panel) -> bool:
    return panel.stack.currentWidget() is panel.figure and panel.figure.figure is not None


def test_the_panel_is_registered_in_the_analysis_workspace_with_a_show_command(gui) -> None:
    from qcs.app.workspaces import BUILTINS

    assert PANEL in gui.window.docking.docks
    assert gui.ctx.commands.get(f"view.show_panel.{PANEL}") is not None
    analysis = next(b for b in BUILTINS if b.id == "builtin.analysis")
    assert PANEL in analysis.panels
    assert gui.ctx.panel_title(gui.ctx.panels.get(PANEL)) == "進階圖表"


def test_before_any_state_it_explains_what_will_appear(gui) -> None:
    panel = panel_of(gui)
    gui.ctx.results.statevector = None
    panel.refresh()
    assert panel.stack.currentWidget() is panel.empty
    assert "自動更新" in panel.empty.body_label.text() or "狀態" in panel.empty.body_label.text()


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_draws_a_bell_circuit(gui, qtbot, kind) -> None:
    bell(gui)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.set_kind(kind)
    assert drawn(panel), (kind, panel.empty.body_label.text())
    assert panel.note.text() and "results.adv" not in panel.note.text()  # 有說明，而且是翻譯過的
    assert panel.figure.figure.axes


def test_each_kind_shows_the_right_controls(gui, qtbot) -> None:
    bell(gui)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    for kind in KINDS:
        panel.set_kind(kind)
        assert panel.source.isHidden() == (kind not in ("city", "hinton", "paulivec")), kind
        assert panel.style.isHidden() == (kind != "unitary"), kind
        assert panel.copy_button.isHidden() == (kind not in ("ket", "unitary")), kind


def test_the_figures_update_by_themselves_when_the_circuit_changes(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.set_kind("hinton")
    before = len(panel.figure.figure.axes[0].patches)  # |+⟩⊗|0⟩：4 個非零元素
    gui.ctx.document.execute(AddOperation("h", (1,)))
    wait_state(gui, qtbot)
    after = len(panel.figure.figure.axes[0].patches)  # |++⟩：16 個
    assert (before, after) == (4, 16)


# ── 含雜訊 ───────────────────────────────────────────
def run_noisy(gui, qtbot) -> None:
    ctx = gui.ctx
    apply_bell_noise_preset(ctx)
    ctx.settings.set("sim.noise_enabled", True)
    assert ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: ctx.results.result is not None, timeout=120000)


def paulivec_heights(panel) -> np.ndarray:
    return np.array([p.get_height() for p in panel.figure.figure.axes[0].patches])


def test_the_noisy_density_matrix_can_be_chosen_and_is_visibly_noisier(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.set_kind("paulivec")
    assert not panel.source._buttons["noisy"].isEnabled()  # 還沒執行：沒有含雜訊的結果
    ideal = paulivec_heights(panel)
    run_noisy(gui, qtbot)
    panel.refresh()
    assert panel.source._buttons["noisy"].isEnabled()
    panel.source.set_value("noisy")
    panel.refresh()
    noisy = paulivec_heights(panel)
    assert np.abs(ideal).max() == pytest.approx(1.0, abs=1e-9)
    # 去極化讓非單位的 Pauli 期望值變小：最大的是 ⟨ZZ⟩ = 0.95（作業的 1 − p₂），⟨XX⟩ = 0.9405
    assert 0.94 < np.abs(noisy[1:]).max() < 0.96
    assert noisy[0] == pytest.approx(1.0, abs=1e-9)  # ⟨II⟩ = 1


@pytest.mark.parametrize("kind", ["qsphere", "city", "hinton", "paulivec", "unitary"])
def test_every_drawing_keeps_a_readable_height_in_a_short_panel(gui, qtbot, kind) -> None:
    """壓到 90 px 時，刻度與標籤就把整張圖用完了，matplotlib 連排版都套不上。"""
    gui.window.resize(1280, 720)
    bell(gui)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    docking = gui.window.docking
    docking.set_canvas_ratio(docking.CANVAS_RATIOS["circuit"])
    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        panel.set_kind(kind)
        QApplication.processEvents()
    assert panel.figure.height() == RESULTS_FIGURE_MIN_HEIGHT


def test_choosing_noisy_without_a_result_falls_back_to_ideal_and_says_why(gui, qtbot) -> None:
    bell(gui)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.set_kind("city")
    panel.source.set_value("noisy")
    panel.refresh()
    assert panel.source.value == "ideal" and drawn(panel)
    assert "還沒有含雜訊的結果" in panel.note.text()


# ── 規模限制與不能畫的情況 ───────────────────────────
def test_too_many_qubits_gets_a_plain_message_not_a_blank_or_a_crash(gui, qtbot) -> None:
    for _ in range(4):  # 2 → 6 位元
        gui.ctx.document.execute(AddQubit())
    gui.ctx.document.execute(AddOperation("h", (0,)))
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    for kind, limit in (("city", 4), ("hinton", 5), ("paulivec", 5), ("unitary", 5)):
        panel.set_kind(kind)
        assert panel.stack.currentWidget() is panel.empty, kind
        assert f"最多畫 {limit} 個量子位元" in panel.empty.body_label.text(), kind
        assert panel.empty.title_label.text() == "這張圖畫不出來"
    panel.set_kind("qsphere")  # 6 位元剛好在 Q-sphere 的上限
    assert drawn(panel)


def test_a_mid_circuit_measurement_explains_there_is_no_single_state(gui, qtbot) -> None:
    ctx = gui.ctx
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("measure", (0,), clbits=(0,)))
    ctx.document.execute(AddOperation("h", (0,)))
    panel = panel_of(gui)
    panel.set_kind("qsphere")
    assert panel.stack.currentWidget() is panel.empty
    assert "中途有測量" in panel.empty.body_label.text()
    panel.set_kind("unitary")  # 么正矩陣也是：有中途測量就不是么正過程
    assert panel.stack.currentWidget() is panel.empty
    assert "中途測量" in panel.empty.body_label.text()


# ── 么正矩陣與 LaTeX ─────────────────────────────────
def test_the_unitary_can_be_shown_as_rectangular_or_polar_and_copied_as_latex(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.set_kind("unitary")
    rect = [t.get_text() for t in panel.figure.figure.axes[0].texts]
    assert "0.707" in rect and not any("∠" in t for t in rect)
    panel.style.set_value("polar")
    panel.refresh()
    polar = [t.get_text() for t in panel.figure.figure.axes[0].texts]
    assert any("∠" in t for t in polar)
    QApplication.clipboard().clear()
    assert panel.copy_button.isEnabled()
    panel.copy_button.click()
    text = QApplication.clipboard().text()
    assert text.startswith(r"\begin{pmatrix}") and r"\frac{1}{\sqrt{2}}" in text


def test_matrix_hover_follows_the_displayed_basis_order_and_style(gui) -> None:
    from types import SimpleNamespace

    gui.ctx.document.execute(AddOperation("h", (0,)))
    panel = panel_of(gui)
    panel.set_kind("unitary")

    def tip(x, y, axis=0):
        event = SimpleNamespace(inaxes=panel.figure.figure.axes[axis], xdata=x, ydata=y)
        return panel.matrix_tip(event)

    assert tip(0, 2) == ("⟨10|U|00⟩", "0.707")
    assert tip(0, 1) == ("⟨01|U|00⟩", "0")
    assert tip(2, 2) == ("⟨10|U|10⟩", "-0.707")
    assert all(tip(x, y) is None for x, y in [(None, 1), (-0.6, 0), (0, 3.5)])
    assert tip(0, 0, 1) is None
    panel.style.set_value("polar")
    panel.refresh()
    assert tip(0.1, 2.1) == ("⟨10|U|00⟩", "0.707∠0°")
    panel.set_kind("ket")
    assert tip(0, 0) is None


def test_the_state_latex_is_copied_for_the_ket_view(gui, qtbot) -> None:
    bell(gui)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.set_kind("ket")
    QApplication.clipboard().clear()
    panel.copy_button.click()
    assert QApplication.clipboard().text() == (
        r"|\psi\rangle = \frac{1}{\sqrt{2}}|00\rangle + \frac{1}{\sqrt{2}}|11\rangle"
    )


def test_dense_state_limits_only_the_ket_preview(gui, qtbot) -> None:
    from qcs.core.viz import quantum_plots as plots

    for _ in range(4):
        gui.ctx.document.execute(AddQubit())
    for qubit in range(6):
        gui.ctx.document.execute(AddOperation("h", (qubit,)))
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.set_kind("ket")
    panel.figure.canvas.draw()
    fig = panel.figure.figure
    assert panel._latex.count("|") == 65
    assert fig._qcs_ket_note.get_visible()
    assert sum(t.get_text().count("|") for t in fig.axes[0].texts) <= 1 + plots.KET_PREVIEW_TERMS


def test_a_big_unitary_is_drawn_without_latex_and_the_copy_button_is_disabled(gui, qtbot) -> None:
    for _ in range(2):  # 4 位元
        gui.ctx.document.execute(AddQubit())
    gui.ctx.document.execute(AddOperation("h", (0,)))
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.set_kind("unitary")
    assert drawn(panel) and not panel.copy_button.isEnabled()


# ── 版面 ─────────────────────────────────────────────
def test_a_layout_saved_before_the_panel_existed_still_restores(gui) -> None:
    """版本更新多了新面板：舊版面（沒有它）要照樣還原，不能因此把使用者排好的版面整個重設。"""
    docking = gui.window.docking
    saved = docking.save_state()
    saved["all_panels"] = [p for p in saved["all_panels"] if p != PANEL]
    assert docking.restore_state(saved)
    saved["all_panels"].append("panel.that.no.longer.exists")  # 反過來：存檔裡有現在沒有的面板
    assert not docking.restore_state(saved)
