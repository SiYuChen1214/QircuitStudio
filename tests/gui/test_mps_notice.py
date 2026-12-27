"""MPS 截斷後的取樣可能失真：直方圖與數值分頁的上方要直接說出來。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QLabel

from qcs.core.sim.backends import MPS_BACKEND
from qcs.core.sim.service import BasisResult, SimResult
from qcs.core.sim.truncation import MpsFidelity
from qcs.gui.panels.experiment_card import stage_text
from tests.gui.test_lazy_result_panels import show
from tests.gui.test_results_round10 import give_result
from tests.gui.test_small_window import settle

pytestmark = pytest.mark.gui

PANELS = ("results.histogram", "results.numbers")
DISTORTED = MpsFidelity(1, 0.1834)


@pytest.mark.parametrize("panel_id", PANELS)
def test_distorted_result_shows_a_warning_with_the_estimate(gui, panel_id) -> None:
    panel = show(gui, panel_id)
    assert not panel.mps_notice.isVisible()
    give_result(gui, mps_fidelity=DISTORTED)
    notice = panel.mps_notice
    assert notice.isVisible() and notice.tone() == "warning"
    assert "可能失真" in notice.title() and "截斷" in notice.title()
    assert "理想約 1.000、含雜訊約 0.18" in notice.text()
    assert "Aer 重新執行" in notice.text()
    assert "0.99" in notice.toolTip()  # 說得出什麼時候會提示


@pytest.mark.parametrize("panel_id", PANELS)
@pytest.mark.parametrize("fidelity", [MpsFidelity(1, 0.995), MpsFidelity(0.99, None), None])
def test_warning_goes_away_with_a_result_that_is_fine(gui, panel_id, fidelity) -> None:
    panel = show(gui, panel_id)
    give_result(gui, mps_fidelity=DISTORTED)
    give_result(gui, mps_fidelity=fidelity)
    assert not panel.mps_notice.isVisible()


def test_warning_belongs_to_the_result_on_screen_not_to_the_chosen_backend(gui) -> None:
    gui.ctx.settings.set("sim.backend", MPS_BACKEND)
    panel = show(gui, "results.histogram")
    give_result(gui, mps_fidelity=DISTORTED)
    gui.ctx.settings.set("sim.backend", "aer")
    assert gui.ctx.result_state() == "stale" and panel.mps_notice.isVisible()


def test_beginner_mode_shows_the_warning_too(gui, qtbot) -> None:
    gui.ctx.run_command("ui.mode.beginner")
    give_result(gui, mps_fidelity=DISTORTED)
    panel = show(gui, "results.histogram")
    settle(qtbot, 3)
    assert panel.mps_notice.isVisible()


@pytest.mark.parametrize("mode", ["research", "beginner"])
def test_warning_does_not_squash_the_histogram(gui, qtbot, mode) -> None:
    gui.window.resize(1280, 720)
    gui.ctx.run_command(f"ui.mode.{mode}")
    panel = show(gui, "results.histogram")
    give_result(gui, mps_fidelity=None)
    settle(qtbot)
    before = panel.figure.height()
    give_result(gui, mps_fidelity=DISTORTED)
    settle(qtbot)
    assert panel.figure.height() >= min(before, 200)  # 再矮，標題、圖例與長條上的數字會疊在一起
    for label in panel.mps_notice.findChildren(QLabel):  # 換行後的文字沒有被切掉
        assert label.height() >= label.heightForWidth(label.width()) or not label.text()


def test_long_measurement_labels_leave_room_for_bars_below_the_warning(gui, qtbot) -> None:
    """畫布本身夠高時，傾斜的 14 位元標籤仍可能把繪圖區擠成一條線。"""
    gui.window.resize(1280, 720)
    gui.ctx.run_command("ui.mode.beginner")
    panel = show(gui, "results.histogram")
    counts = {f"{i:014b}": 1 for i in range(200)}
    revision = gui.ctx.document.revision
    result = SimResult(
        revision=revision,
        num_qubits=14,
        shots=200,
        seed=42,
        noise_enabled=False,
        statevector=None,
        fidelity=None,
        bases={"Z": BasisResult("Z", counts, None, 0.0, None, None)},
        backend=MPS_BACKEND,
        mps_fidelity=MpsFidelity(0.91, None),
    )
    assert gui.ctx.results.accept_result(result, revision)
    settle(qtbot, 3)
    assert panel.mps_notice.isVisible()
    panel.figure.canvas.draw()
    fig = panel.figure.figure
    ax = fig.axes[0]
    assert len(ax.collections[0].get_paths()) == len(counts)
    assert ax.bbox.height >= 0.30 * fig.bbox.height


def test_checking_stage_has_a_name(ctx) -> None:
    assert stage_text(ctx, "truncation") == "檢查 MPS 截斷…"
