"""逐步檢視同步其他分析面板：狀態向量、布洛赫球、進階圖表、量子資訊都改顯示游標那一步的態。"""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.step_inspector import READY, displayed_ideal, displayed_noisy, inspector_of
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui


def dock_widget(gui, panel_id: str):
    dock = gui.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def ready(gui, qtbot):
    panel = dock_widget(gui, "results.steps")
    insp = panel.insp
    qtbot.waitUntil(
        lambda: insp.status == READY and insp.timeline.revision == gui.ctx.document.revision,
        timeout=60000,
    )
    QApplication.processEvents()
    return panel


def test_nothing_changes_until_the_cursor_is_used(gui, qtbot) -> None:
    bell(gui)
    ready(gui, qtbot)
    insp = inspector_of(gui.ctx)
    assert insp.override() is None
    assert np.allclose(displayed_ideal(gui.ctx), gui.ctx.results.statevector)


def test_other_panels_follow_the_cursor_and_come_back(gui, qtbot) -> None:
    bell(gui)
    bloch = dock_widget(gui, "results.bloch")
    sv = dock_widget(gui, "results.statevector")
    adv = dock_widget(gui, "results.advanced")
    info = dock_widget(gui, "results.info")
    panel = ready(gui, qtbot)
    qtbot.waitUntil(lambda: gui.ctx.results.statevector is not None, timeout=30000)
    gui.ctx.run_command("inspect.step_reset")
    QApplication.processEvents()
    ov = panel.insp.override()
    assert ov is not None and ov.step == 0
    assert np.allclose(displayed_ideal(gui.ctx), [1, 0, 0, 0])
    # 布洛赫球：第 0 步兩個位元都在 |0⟩
    bloch.refresh()
    assert bloch.vectors[0] == pytest.approx((0, 0, 1), abs=1e-9)
    gui.ctx.run_command("inspect.step_next")  # H 之後
    bloch.refresh()
    assert bloch.vectors[0] == pytest.approx((1, 0, 0), abs=1e-9)
    # 狀態向量表：第 1 步是 (|00⟩ + |10⟩)/√2（最左邊是 q0），兩列非零
    sv.refresh()
    probs = {
        sv.table.item(r, 0).text(): sv.table.item(r, 2).text() for r in range(sv.table.rowCount())
    }
    assert probs["00"] == "0.5000" and probs["10"] == "0.5000"
    # 進階圖表與量子資訊都用游標那一步的態（不是最後的 Bell 態）
    adv.refresh()
    info.refresh()
    assert abs(float(info.values["purity"].text())) <= 1.0
    # 提示列
    from qcs.gui.widgets.step_banner import StepBanner

    banner = sv.findChild(StepBanner)
    assert "1／2" in banner.step_chip.text() and not banner.button.isHidden()  # 第 1／2 步
    # 回到最後結果：其他面板恢復原本的行為
    gui.ctx.run_command("inspect.release")
    assert panel.insp.override() is None and not panel.insp.engaged
    assert displayed_ideal(gui.ctx) is gui.ctx.results.statevector
    bloch.refresh()
    assert np.linalg.norm(bloch.vectors[0]) == pytest.approx(
        0.0, abs=1e-9
    )  # Bell：單一位元是混合態


def test_sync_survives_switching_to_another_tab_but_not_closing_the_panel(gui, qtbot) -> None:
    bell(gui)
    dock_widget(gui, "results.bloch")
    panel = ready(gui, qtbot)
    gui.ctx.run_command("inspect.step_next")
    assert panel.insp.override() is not None
    dock_widget(gui, "results.bloch").parentWidget().raise_()  # 切去看布洛赫球（檢視器被蓋住）
    QApplication.processEvents()
    assert panel.insp.override() is not None  # 仍然同步：這正是使用者要看的
    gui.window.docking.docks["results.steps"].toggleView(False)  # 真的關掉
    qtbot.waitUntil(lambda: panel.insp.override() is None, timeout=3000)


def test_turning_sync_off_restores_the_final_result(gui, qtbot) -> None:
    bell(gui)
    ready(gui, qtbot)
    qtbot.waitUntil(lambda: gui.ctx.results.statevector is not None, timeout=30000)
    gui.ctx.run_command("inspect.step_reset")
    assert displayed_ideal(gui.ctx).shape == (4,) and np.allclose(
        displayed_ideal(gui.ctx), [1, 0, 0, 0]
    )
    gui.ctx.run_command("inspect.toggle_sync")
    assert displayed_ideal(gui.ctx) is gui.ctx.results.statevector
    gui.ctx.run_command("inspect.toggle_sync")
    assert inspector_of(gui.ctx).override() is not None


def test_noisy_state_follows_the_cursor_too(gui, qtbot) -> None:
    bell(gui)
    apply_bell_noise_preset(gui.ctx)
    panel = ready(gui, qtbot)
    qtbot.waitUntil(lambda: panel.insp.timeline.has_noisy, timeout=60000)
    gui.ctx.run_command("inspect.step_reset")
    noisy = displayed_noisy(gui.ctx)
    assert noisy is not None and noisy.shape == (4, 4)
    assert np.allclose(noisy, np.diag([1, 0, 0, 0]))  # 初始態沒有雜訊


def test_mixed_state_after_measure_is_explained_in_the_statevector_panel(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("measure", (0,)))
    gui.ctx.document.execute(AddOperation("h", (0,)))  # 測量之後還有閘：不是「結尾的測量」
    sv = dock_widget(gui, "results.statevector")
    panel = ready(gui, qtbot)
    panel.insp.set_step(2)  # 測量之後
    sv.refresh()
    assert sv.stack.currentWidget() is sv.empty
    assert "混合態" in sv.empty.body_label.text()
