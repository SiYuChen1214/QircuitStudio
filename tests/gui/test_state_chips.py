"""結果面板上方的狀態標籤：永遠標明這張圖看的是哪個狀態（實測：跑完電路打開狀態向量，
看到的還是逐步檢視第 1 步的態，沒人注意到頂端的提示，以為結果是錯的）。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.step_inspector import READY
from qcs.gui.widgets.step_banner import StepBanner
from tests.gui.test_histogram_panel import accept

pytestmark = pytest.mark.gui


def panel(gui, panel_id: str):
    dock = gui.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def chips(widget) -> dict[str, str]:
    bar = widget.findChild(StepBanner)
    return {
        "step": bar.step_chip.text(),
        "source": bar.source_chip.text() if not bar.source_chip.isHidden() else "",
        "button": "yes" if not bar.button.isHidden() else "",
    }


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def test_statevector_and_bloch_say_ideal_and_final_by_default(gui) -> None:
    bell(gui)
    for pid in ("results.statevector", "results.bloch"):
        got = chips(panel(gui, pid))
        assert got == {"step": "最後結果", "source": "理想", "button": ""}, pid


def test_the_step_chip_turns_into_step_n_of_total_when_the_inspector_is_synced(gui, qtbot) -> None:
    bell(gui)
    steps = panel(gui, "results.steps")
    qtbot.waitUntil(
        lambda: (
            steps.insp.status == READY and steps.insp.timeline.revision == gui.ctx.document.revision
        ),
        timeout=60000,
    )
    sv = panel(gui, "results.statevector")
    gui.ctx.run_command("inspect.step_reset")
    gui.ctx.run_command("inspect.step_next")
    got = chips(sv)
    assert got["step"] == "逐步檢視 第 1／2 步" and got["button"] == "yes"
    bar = sv.findChild(StepBanner)
    assert bar.step_chip.property("qcsKind") == "step"  # 醒目的底色
    gui.ctx.run_command("inspect.release")
    got = chips(sv)
    assert got["step"] == "最後結果" and got["button"] == ""
    assert bar.step_chip.property("qcsKind") in ("", None)


def test_histogram_says_sampled_and_follows_the_basis(gui) -> None:
    """直方圖一定是取樣結果，沒有「第幾步」：取樣和基底直接寫在圖的標題。"""
    gui.window.resize(1700, 900)
    accept(gui.ctx, 2)
    hist = panel(gui, "results.histogram")
    assert hist.findChild(StepBanner) is None

    def title() -> str:
        hist.figure.canvas.draw()
        return hist.figure.figure.axes[0].get_title(loc="left")

    assert "Z 基底" in title() and "次取樣" in title()
    hist.basis_control._buttons["X"].click()
    assert "X 基底" in title() and "次取樣" in title()


def test_advanced_and_info_chips_follow_their_own_source_choice(gui) -> None:
    import numpy as np

    bell(gui)
    accept(gui.ctx, 2, noisy=True)
    gui.ctx.results.result.density_matrix = np.eye(4, dtype=complex) / 4.0
    adv = panel(gui, "results.advanced")
    adv.set_kind("city")
    assert chips(adv)["source"] == "理想"
    adv.source._buttons["noisy"].click()
    QApplication.processEvents()
    assert chips(adv)["source"] == "含雜訊"
    bar = adv.findChild(StepBanner)
    assert bar.source_chip.property("qcsKind") == "noisy"
    # 么正矩陣只看電路，和「哪個態」無關：不標理想／含雜訊
    adv.kind_box.setCurrentIndex(adv.kind_box.findData("unitary"))
    QApplication.processEvents()
    assert chips(adv)["source"] == ""
    info = panel(gui, "results.info")
    assert chips(info)["source"] == "理想"
    info.source._buttons["noisy"].click()
    QApplication.processEvents()
    assert chips(info)["source"] in ("理想", "含雜訊")  # 沒有雜訊結果時會退回理想並說明


def test_chips_exist_in_english_too(gui) -> None:
    from qcs.app.i18n import Catalog

    en = Catalog("en")
    for key in (
        "state.step.final",
        "state.source.ideal",
        "state.source.noisy",
        "results.title.z",
        "results.title.shots",
        "results.sampled_prob",
    ):
        assert en.has(key) and not any(ord(c) > 0x2E80 for c in en.tr(key))
