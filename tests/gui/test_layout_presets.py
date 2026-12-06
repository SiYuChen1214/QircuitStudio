"""版面比例預設與電路畫布最大化。"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.gui


def _show(gui, qapp) -> None:
    gui.window.resize(1400, 900)
    gui.window.show()
    qapp.processEvents()
    gui.window.docking.apply_default_sizes()
    qapp.processEvents()


def test_layout_presets_set_canvas_share_of_center_column(gui, qapp) -> None:
    _show(gui, qapp)
    for command, expected in (
        ("view.layout_circuit", 0.80),
        ("view.layout_results", 0.28),
        ("view.layout_balanced", 0.52),
    ):
        assert gui.ctx.run_command(command)
        qapp.processEvents()
        assert gui.window.docking.canvas_ratio() == pytest.approx(expected, abs=0.04)


def test_toggle_canvas_maximized_and_restore(gui, qapp) -> None:
    _show(gui, qapp)
    docking = gui.window.docking
    before = docking.canvas_ratio()
    gui.ctx.run_command("view.toggle_canvas_max")
    qapp.processEvents()
    assert docking.canvas_ratio() > 0.9
    gui.ctx.run_command("view.toggle_canvas_max")
    qapp.processEvents()
    assert docking.canvas_ratio() == pytest.approx(before, abs=0.04)


def test_results_area_grows_once_on_first_result_but_respects_manual_resize(gui, qapp) -> None:
    _show(gui, qapp)
    docking = gui.window.docking
    start = docking.canvas_ratio()
    assert start > 0.7  # 還沒有結果：結果區小一點
    assert docking.expand_results_once()
    assert docking.canvas_ratio() == pytest.approx(docking.RESULT_RATIO, abs=0.04)
    # 使用者手動調過（或選了預設）之後，不再自動改
    docking.set_canvas_ratio(0.9)  # 非 auto：視為使用者的選擇
    assert not docking.expand_results_once()
    assert docking.canvas_ratio() == pytest.approx(0.9, abs=0.04)
