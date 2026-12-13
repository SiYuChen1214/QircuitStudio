"""結果分頁區：預設停在機率直方圖；在工具分頁按 F5 跑完，帶回直方圖（實測：跑完 Bell 仍停在「轉譯」，
直方圖與狀態向量被擠出分頁列）。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui


def current_result_tab(gui) -> str:
    area = gui.window.docking.docks["results.histogram"].dockAreaWidget()
    return area.currentDockWidget().objectName()


def run_and_wait(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    apply_bell_noise_preset(gui.ctx)
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.result_state() == "valid", timeout=120000)
    QApplication.processEvents()


def test_a_fresh_layout_shows_the_histogram_not_the_last_added_tab(gui) -> None:
    assert current_result_tab(gui) == "results.histogram"


@pytest.mark.parametrize(
    "tool_tab",
    [
        "results.transpile",
        "results.scan",
        "results.compare",
        "results.steps",
        "physics.model",
        "results.vqe",
    ],
)
def test_running_from_a_tool_tab_brings_the_histogram_back(gui, qtbot, tool_tab) -> None:
    gui.window.docking.docks[tool_tab].raise_()
    QApplication.processEvents()
    assert current_result_tab(gui) == tool_tab
    run_and_wait(gui, qtbot)
    assert current_result_tab(gui) == "results.histogram"


@pytest.mark.parametrize("view_tab", ["results.numbers", "results.bloch", "results.statevector"])
def test_running_does_not_move_someone_who_is_looking_at_a_result_view(
    gui, qtbot, view_tab
) -> None:
    gui.window.docking.docks[view_tab].raise_()
    QApplication.processEvents()
    run_and_wait(gui, qtbot)
    assert current_result_tab(gui) == view_tab  # 不打擾


def test_reset_layout_and_workspace_switch_also_land_on_the_histogram(gui) -> None:
    docking = gui.window.docking
    docking.docks["results.transpile"].raise_()
    docking.reset_layout()
    assert current_result_tab(gui) == "results.histogram"
    docking.docks["results.transpile"].raise_()
    gui.window.workspaces.switch("builtin.analysis")
    assert current_result_tab(gui) == "results.histogram"


def test_result_tabs_are_ordered_by_how_often_they_are_used(gui) -> None:
    """最常用的在分頁列最前面；分頁列放不下時，被捲到外面的是最少用的。"""
    area = gui.window.docking.docks["results.histogram"].dockAreaWidget()
    names = [d.objectName() for d in area.dockWidgets()]
    expected = [
        "results.histogram",
        "results.numbers",
        "results.statevector",
        "results.bloch",
        "results.steps",
        "results.advanced",
        "results.info",
        "results.compare",
        "results.scan",
        "results.transpile",
        "physics.model",
        "results.vqe",
    ]
    assert names == expected
