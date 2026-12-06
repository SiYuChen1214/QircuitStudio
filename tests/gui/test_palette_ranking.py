"""命令面板：搜某個功能的名字，「開啟那個功能」要排在它的子操作前面。
實測：搜「逐步檢視」，第一個結果是「上一步」。"""

from __future__ import annotations

import pytest

from qcs.gui.commands.palette import rank_commands

pytestmark = pytest.mark.gui


def top(gui, query: str, n: int = 1) -> list[str]:
    return [c.id for c in rank_commands(gui.ctx, query)[:n]]


def with_steps(gui) -> None:
    """逐步檢視的子操作要有電路才可用（when=ready）：放兩個閘，它們才會進候選。"""
    from qcs.app.edits import AddOperation

    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def test_searching_the_step_inspector_opens_it_first_not_previous_step(gui) -> None:
    with_steps(gui)
    ranked = rank_commands(gui.ctx, "逐步檢視")
    assert ranked[0].id == "view.show_panel.results.steps"
    # 子操作仍然都在，只是排在後面
    ids = [c.id for c in ranked]
    assert "inspect.step_prev" in ids and ids.index("inspect.step_prev") > 0


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("狀態向量", "view.show_panel.results.statevector"),
        ("布洛赫球", "view.show_panel.results.bloch"),
        ("機率直方圖", "view.show_panel.results.histogram"),
        ("掃描", "view.show_panel.results.scan"),
        ("轉譯", "view.show_panel.results.transpile"),
        ("量子資訊", "view.show_panel.results.info"),
        ("閘清單", "view.show_panel.gates.palette"),
    ],
)
def test_a_panel_name_finds_its_show_command_first(gui, query, expected) -> None:
    with_steps(gui)
    assert top(gui, query) == [expected]


def test_the_name_match_ignores_case_and_spaces_in_english(gui) -> None:
    from qcs.app.i18n import Catalog

    gui.ctx.catalog.load("en")
    try:
        with_steps(gui)
        assert top(gui, "step inspector") == ["view.show_panel.results.steps"]
        assert top(gui, "StepInspector") == ["view.show_panel.results.steps"]
    finally:
        gui.ctx.catalog.load("zh_TW")
    assert Catalog("en").has("cmd.view.show_panel.results.steps")


def test_partial_queries_and_other_commands_are_not_pushed_around(gui) -> None:
    with_steps(gui)
    # 查詢只是名字的開頭：小幅加分，不會壓過明確的子操作
    assert top(gui, "逐步檢視 上一步")[0] == "inspect.step_prev"
    assert top(gui, "下一步")[0] == "inspect.step_next"
    assert "edit.undo" in top(gui, "復原", 3)
