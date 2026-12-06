"""內建工作區記住離開時的樣子：切回去照原樣還原（面板比例、結果分頁、逐步檢視的位置）。

實測：在分析模式調好的比例與結果分頁，切到電路再切回來就全部回到預設。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation

pytestmark = pytest.mark.gui


def shown(gui):
    gui.window.resize(1360, 820)
    gui.window.show()
    QApplication.processEvents()
    return gui.window.workspaces, gui.window.docking


def current_tab(docking) -> str:
    area = docking.docks["results.histogram"].dockAreaWidget()
    return area.currentDockWidget().objectName()


def test_the_results_tab_chosen_in_analysis_is_still_there_after_a_round_trip(gui) -> None:
    ws, docking = shown(gui)
    ws.switch("builtin.analysis")
    docking.docks["results.bloch"].raise_()
    QApplication.processEvents()
    assert current_tab(docking) == "results.bloch"
    ws.switch("builtin.edit")
    ws.switch("builtin.analysis")
    QApplication.processEvents()
    assert current_tab(docking) == "results.bloch"  # 不是被重設回直方圖


def test_the_canvas_ratio_set_by_the_user_is_remembered(gui) -> None:
    ws, docking = shown(gui)
    ws.switch("builtin.analysis")
    docking.set_canvas_ratio(0.30)  # 使用者把結果區拉大
    QApplication.processEvents()
    ratio = docking.canvas_ratio()
    ws.switch("builtin.edit")
    ws.switch("builtin.analysis")
    QApplication.processEvents()
    assert docking.canvas_ratio() == pytest.approx(ratio, abs=0.03)
    assert docking.canvas_ratio() < 0.4


def test_the_column_widths_are_remembered_too(gui) -> None:
    ws, docking = shown(gui)
    ws.switch("builtin.edit")
    QApplication.processEvents()
    columns = docking._find_column_splitter(docking.manager.rootSplitter())
    before = [v / sum(columns.sizes()) for v in columns.sizes()]
    total = sum(columns.sizes())
    columns.setSizes([int(total * 0.40), int(total * 0.35), int(total * 0.25)])  # 使用者拉寬左欄
    QApplication.processEvents()
    adjusted = [v / sum(columns.sizes()) for v in columns.sizes()]
    assert adjusted[0] > before[0] + 0.05
    ws.switch("builtin.analysis")
    ws.switch("builtin.edit")
    QApplication.processEvents()
    columns = docking._find_column_splitter(docking.manager.rootSplitter())
    after = [v / sum(columns.sizes()) for v in columns.sizes()]
    assert after[0] == pytest.approx(adjusted[0], abs=0.04)


def test_the_workspace_still_decides_which_panels_are_open(gui) -> None:
    ws, docking = shown(gui)
    ws.switch("builtin.edit")
    docking.hide_panel("noise.editor")
    ws.switch("builtin.analysis")
    ws.switch("builtin.edit")
    assert docking.is_panel_open("noise.editor")  # 記的是比例與分頁；開哪些面板是工作區自己的定義
    assert docking.is_panel_open("gates.palette") and not docking.is_panel_open("results.histogram")


def test_switching_stays_on_the_fast_path_and_never_restores_a_dock_state(gui, monkeypatch) -> None:
    """restoreState 要 0.8 秒：記憶只放回比例與分頁，不能每次切換都還原整個停靠版面。"""
    ws, docking = shown(gui)
    ws.switch("builtin.analysis")
    ws.switch("builtin.edit")
    calls: list[int] = []
    monkeypatch.setattr(
        docking.manager, "restoreState", lambda *a, **k: calls.append(1) or True, raising=False
    )
    for key in ("builtin.analysis", "builtin.edit", "builtin.analysis"):
        ws.switch(key)
    assert calls == []


def test_the_step_position_is_remembered(gui, qtbot) -> None:
    from qcs.app.step_inspector import READY

    for gate, qs in (("h", (0,)), ("cx", (0, 1)), ("t", (1,))):
        gui.ctx.document.execute(AddOperation(gate, qs))
    ws, docking = shown(gui)
    ws.switch("builtin.analysis")
    dock = docking.docks["results.steps"]
    dock.toggleView(True)
    dock.raise_()
    insp = dock.widget().insp
    qtbot.waitUntil(
        lambda: insp.status == READY and insp.timeline.revision == gui.ctx.document.revision,
        timeout=60000,
    )
    insp.set_step(2)
    ws.switch("builtin.edit")
    ws.switch("builtin.analysis")
    QApplication.processEvents()
    assert gui.ctx.services["step_inspector"].step == 2
    ws.switch("builtin.edit")  # 把逐步檢視收起來（標線先收掉，視窗收尾時才不會碰到已刪除的圖形）
    QApplication.processEvents()


def test_the_window_is_not_moved_or_resized_by_switching(gui) -> None:
    ws, _docking = shown(gui)
    ws.switch("builtin.analysis")
    ws.switch("builtin.edit")
    size = gui.window.size()
    ws.switch("builtin.analysis")
    assert gui.window.size() == size


def test_the_memory_is_written_to_a_subfolder_not_listed_as_a_user_workspace(gui) -> None:
    ws, _docking = shown(gui)
    ws.switch("builtin.analysis")
    ws.switch("builtin.edit")
    ws.flush_memory()  # 存檔延後到切換完成才做（防抖動），測試不等計時器
    path = gui.ctx.paths.workspaces_dir / "_builtin" / "builtin.analysis.json"
    assert path.is_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "canvas_ratio" in data and "geometry" not in data
    assert gui.ctx.workspaces.list_user()[0] == []  # 不會出現在使用者的工作區清單


def test_a_new_run_of_the_program_reads_the_remembered_layout(gui) -> None:
    ws, docking = shown(gui)
    ws.switch("builtin.analysis")
    docking.docks["results.bloch"].raise_()
    ws.switch("builtin.edit")
    ws.flush_memory()
    ws._memory.clear()  # 模擬重新開程式：記憶體裡沒有，只剩檔案
    ws.switch("builtin.analysis")
    QApplication.processEvents()
    assert current_tab(docking) == "results.bloch"


def test_reset_layout_forgets_everything(gui) -> None:
    ws, docking = shown(gui)
    ws.switch("builtin.analysis")
    docking.docks["results.bloch"].raise_()
    ws.switch("builtin.edit")
    assert gui.ctx.run_command("view.reset_layout")
    assert not list((gui.ctx.paths.workspaces_dir / "_builtin").glob("*.json"))
    ws.switch("builtin.analysis")
    QApplication.processEvents()
    assert current_tab(docking) == "results.histogram"  # 預設的樣子


def test_broken_memory_is_ignored_item_by_item(gui) -> None:
    ws, docking = shown(gui)
    folder = gui.ctx.paths.workspaces_dir / "_builtin"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "builtin.analysis.json").write_text("{ 壞掉的", encoding="utf-8")
    assert ws.switch("builtin.analysis")  # 整份讀不懂：照預設
    assert docking.is_panel_open("results.histogram")
    ws._memory.clear()
    (folder / "builtin.edit.json").write_text(
        json.dumps({"canvas_ratio": "不是數字", "columns": [1, 2], "results_tab": 5, "step": "x"}),
        encoding="utf-8",
    )
    assert ws.switch("builtin.edit")  # 每一項格式都不對：都略過，不丟錯
    assert docking.is_panel_open("gates.palette")


def test_plugin_panels_are_kept_across_switches_as_before(gui) -> None:
    from PySide6.QtWidgets import QLabel

    from qcs.app.panels import PanelSpec

    ws, docking = shown(gui)
    ws.switch("builtin.analysis")
    ws.switch("builtin.edit")
    gui.ctx.panels.register(
        PanelSpec(
            id="test.mem_plugin",
            title_key="test.mem_plugin",
            title_literal="外掛",
            factory=lambda _c: QLabel("x"),
            default_area="center",
            relative_to="code.view",
        )
    )
    try:
        assert docking.is_panel_open("test.mem_plugin")
        ws.switch("builtin.analysis")
        assert docking.is_panel_open("test.mem_plugin")
    finally:
        gui.ctx.panels.unregister("test.mem_plugin")


# ── 分析模式的結果區高度 ────────────────────────────────────
def test_the_histogram_cannot_be_squashed_below_a_readable_height(gui) -> None:
    from qcs.gui.panels.results import HistogramPanel

    panel = gui.window.docking.docks["results.histogram"].widget()
    assert panel.minimumHeight() >= HistogramPanel.MIN_HEIGHT >= 200


def test_the_analysis_workspace_gives_the_results_about_sixty_percent(gui) -> None:
    ws, docking = shown(gui)
    ws.switch("builtin.analysis")
    QApplication.processEvents()
    ratio = docking.canvas_ratio()
    assert ratio is not None and 0.35 <= ratio <= 0.45
    # 1360×820 時，直方圖面板有足夠的高度（含標題與圖例）
    assert docking.docks["results.histogram"].widget().height() >= 300
