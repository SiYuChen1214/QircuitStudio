"""結果區要多高：第一次有結果時，至少給到直方圖需要的高度；使用者自己調過的比例永遠優先。

程式自己設的比例和使用者選的比例要分得開：切換工作區、重新啟動之後都要記得是誰設的，
不然「第一次有結果就拉大」會失效，直方圖一直是還沒有結果時的那一小塊。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from qcs.gui.metrics import RESULTS_FIGURE_MIN_HEIGHT
from qcs.gui.panels.results import HistogramPanel
from tests.gui.conftest import make_gui
from tests.gui.test_histogram_panel import accept
from tests.gui.test_layout_presets import _drag

pytestmark = pytest.mark.gui


def settle(rounds: int = 4) -> None:
    for _ in range(rounds):
        QApplication.processEvents()


def small(gui) -> tuple:
    """保證可用的最小視窗。"""
    gui.window.resize(1280, 720)
    settle()
    return gui.window.workspaces, gui.window.docking


def first_result(gui) -> None:
    accept(gui.ctx, 2)
    settle()


def histogram(gui) -> HistogramPanel:
    return gui.window.docking.docks["results.histogram"].widget()


def shown_height(gui) -> int:
    """不用捲動就看得到的高度。"""
    return histogram(gui).parentWidget().height()


def assert_the_chart_has_room(gui) -> None:
    assert histogram(gui).isVisible()
    assert shown_height(gui) >= HistogramPanel.PREFERRED_HEIGHT


def drag_to(gui, ratio: float) -> None:
    splitter, _ = gui.window.docking._center_splitter()
    total = sum(splitter.sizes())
    top = round(total * ratio)
    _drag(splitter, [top, total - top])
    settle()


# ── 第一次有結果 ─────────────────────────────────────────────
def test_the_first_result_gets_the_height_the_chart_asks_for(gui) -> None:
    _ws, docking = small(gui)
    before = docking.canvas_ratio()
    first_result(gui)
    assert_the_chart_has_room(gui)
    assert docking.canvas_ratio() < before
    canvas = docking.docks["circuit.canvas"].widget()  # 量子線也不能被擠到看不見
    assert canvas.parentWidget().height() >= canvas.minimumSizeHint().height()


@pytest.mark.parametrize("through", ["builtin.edit", "builtin.code"])
def test_switching_workspaces_before_the_first_run_does_not_freeze_the_size(gui, through) -> None:
    """切換工作區時記下的比例是程式自己設的，不能變成「使用者選的」。"""
    ws, _docking = small(gui)
    ws.switch(through)
    ws.switch("builtin.all")
    settle()
    first_result(gui)
    assert_the_chart_has_room(gui)


def test_a_first_run_where_no_results_are_shown_still_makes_room_later(gui) -> None:
    """「程式碼」工作區沒有結果區：在那裡按執行，切回來時一樣要把結果區拉大。"""
    ws, _docking = small(gui)
    ws.switch("builtin.code")
    settle()
    first_result(gui)
    ws.switch("builtin.all")
    settle()
    assert_the_chart_has_room(gui)


@pytest.mark.parametrize("font_size", [14, 17])
def test_opening_the_histogram_by_hand_makes_room_too(gui, font_size) -> None:
    """「編輯」工作區沒有結果區：執行後自己從選單打開直方圖。

    剛打開時分頁列還沒長到字要的高度。字比較高時（大字級，或 Windows 的字型）照那時候量，
    圖會少幾個像素。"""
    gui.ctx.settings.set("appearance.font_size", font_size)
    ws, _docking = small(gui)
    ws.switch("builtin.edit")
    settle()
    first_result(gui)
    assert gui.ctx.run_command("view.show_panel.results.histogram")
    settle()
    assert_the_chart_has_room(gui)


@pytest.mark.parametrize("n", [3, 4, 5, 6])
def test_the_whole_chart_is_visible_with_more_qubits(gui, n) -> None:
    """量子位元多，畫布想要的高度也多；圖還是要整張看得到，不用捲動。"""
    _ws, docking = small(gui)
    accept(gui.ctx, n)
    settle()
    assert shown_height(gui) >= HistogramPanel.MIN_HEIGHT
    # 位元再多，兩邊就不可能都放得下：畫布可以捲動，但至少留下三條量子線左右的高度
    assert docking.docks["circuit.canvas"].widget().parentWidget().height() >= 180


def test_the_spheres_keep_a_readable_height(gui) -> None:
    """布洛赫球不必先執行就會畫。1280×720 時原本被壓到 70 px，只看得到名稱那一行。"""
    small(gui)
    gui.window.docking.show_panel("results.bloch")
    settle()
    panel = gui.window.docking.docks["results.bloch"].widget()
    assert panel.figure.height() >= RESULTS_FIGURE_MIN_HEIGHT
    first_result(gui)
    assert panel.height() <= panel.parentWidget().height()  # 有結果之後不用捲動


def test_resetting_the_layout_keeps_the_chart_readable(gui) -> None:
    ws, docking = small(gui)
    first_result(gui)
    drag_to(gui, 0.7)
    assert gui.ctx.run_command("view.reset_layout")
    settle()
    assert ws.current == "builtin.all" and docking.ratio_is_automatic()
    assert_the_chart_has_room(gui)


def test_changing_tabs_does_not_move_the_divider(gui) -> None:
    """結果區已經開著時，用命令換到需要更高的分頁，畫布和結果的分界不能跟著跳。"""
    _ws, docking = small(gui)
    first_result(gui)
    before = docking.canvas_ratio()
    for panel_id in ("results.steps", "results.numbers", "results.histogram"):
        assert gui.ctx.run_command(f"view.show_panel.{panel_id}")
        settle()
        assert docking.canvas_ratio() == pytest.approx(before, abs=0.005)


def test_the_first_result_never_takes_height_away(gui) -> None:
    """「分析」本來就給結果六成；第一次有結果不能反而縮成五成。"""
    ws, docking = small(gui)
    gui.window.resize(1500, 950)
    ws.switch("builtin.analysis")
    settle()
    before = docking.canvas_ratio()
    first_result(gui)
    assert docking.canvas_ratio() <= before + 0.01


# ── 還沒執行模擬，就切到別的結果 ──────────────────────────────
def click_tab(gui, qtbot, panel_id: str) -> None:
    tab = gui.window.docking.docks[panel_id].tabWidget()
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton)
    settle()


def assert_there_is_room(docking) -> None:
    assert docking.canvas_ratio() <= docking.RESULT_RATIO + 0.02
    assert docking.ratio_is_automatic()


@pytest.mark.parametrize(
    "panel_id", ["results.statevector", "results.bloch", "results.scan", "physics.model"]
)
def test_picking_a_tab_before_the_first_run_makes_room_for_it(gui, qtbot, panel_id) -> None:
    """狀態向量、布洛赫球不用執行就有圖，掃描、模型有自己的計算。只有兩成高的話幾乎看不到圖。"""
    _ws, docking = small(gui)
    assert docking.canvas_ratio() > 0.7
    click_tab(gui, qtbot, panel_id)
    assert_there_is_room(docking)


def test_opening_a_tab_with_a_command_before_the_first_run_makes_room_for_it(gui) -> None:
    _ws, docking = small(gui)
    assert gui.ctx.run_command("view.show_panel.results.bloch")
    settle()
    assert_there_is_room(docking)
    figure = docking.docks["results.bloch"].widget().figure
    assert figure.visibleRegion().boundingRect().height() >= RESULTS_FIGURE_MIN_HEIGHT


def test_picking_a_tab_keeps_the_size_the_user_chose(gui, qtbot) -> None:
    _ws, docking = small(gui)
    drag_to(gui, 0.66)
    chosen = docking.canvas_ratio()
    click_tab(gui, qtbot, "results.bloch")
    assert docking.canvas_ratio() == pytest.approx(chosen, abs=0.005)


def test_the_divider_waits_until_the_tab_is_released(gui, qtbot) -> None:
    """按著分頁可能是要拖曳：這時分頁列不能從滑鼠底下移走。"""
    _ws, docking = small(gui)
    before = docking.canvas_ratio()
    tab = docking.docks["results.bloch"].tabWidget()
    qtbot.mousePress(tab, Qt.MouseButton.LeftButton)
    settle()
    assert docking.canvas_ratio() == pytest.approx(before, abs=0.005)
    qtbot.mouseRelease(tab, Qt.MouseButton.LeftButton)
    settle()
    assert_there_is_room(docking)


def test_holding_a_tab_stops_the_divider_until_it_is_released(gui, qtbot) -> None:
    """結果區還在拉高時就按住分頁拖曳：分頁列要停在滑鼠底下，才放得到想要的位置。"""
    _ws, docking = small(gui)
    gui.ctx.settings.set("appearance.motion", "on")
    tab = docking.docks["results.bloch"].tabWidget()
    start = docking.canvas_ratio()
    qtbot.mouseClick(tab, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: docking.canvas_ratio() < start - 0.02, timeout=5000)
    qtbot.mousePress(tab, Qt.MouseButton.LeftButton)
    held = docking.canvas_ratio()
    assert held > docking.RESULT_RATIO + 0.02  # 還沒拉到底
    qtbot.wait(150)
    assert docking.canvas_ratio() == held
    qtbot.mouseRelease(tab, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: docking.canvas_ratio() <= docking.RESULT_RATIO + 0.02, timeout=5000)


def test_opening_a_side_panel_does_not_move_the_divider(gui) -> None:
    _ws, docking = small(gui)
    before = docking.canvas_ratio()
    assert gui.ctx.run_command("view.show_panel.gate.inspector")
    settle()
    assert docking.canvas_ratio() == pytest.approx(before, abs=0.005)


# ── 使用者調過的比例 ──────────────────────────────────────────
def test_a_size_the_user_dragged_is_kept_across_workspaces_and_the_first_result(gui) -> None:
    ws, docking = small(gui)
    gui.window.resize(1500, 950)
    settle()
    drag_to(gui, 0.66)
    chosen = docking.canvas_ratio()
    ws.switch("builtin.code")
    ws.switch("builtin.all")
    settle()
    first_result(gui)
    assert docking.canvas_ratio() == pytest.approx(chosen, abs=0.02)


@pytest.mark.parametrize("dragged", [False, True])
def test_a_restart_remembers_who_chose_the_size(qapp, qtbot, paths, dragged) -> None:
    """上次還沒執行就關掉：重開後第一次有結果照樣拉大。上次自己調過的就不動。"""
    first = make_gui(qapp, qtbot, paths)
    first.window.resize(1500, 950)
    settle()
    if dragged:
        drag_to(first, 0.66)
    chosen = first.window.docking.canvas_ratio()
    first.window.close()
    settle()
    again = make_gui(qapp, qtbot, paths)
    again.window.resize(1500, 950)
    settle()
    docking = again.window.docking
    assert docking.canvas_ratio() == pytest.approx(chosen, abs=0.03)
    first_result(again)
    if dragged:
        assert docking.canvas_ratio() == pytest.approx(chosen, abs=0.03)
    else:
        assert docking.canvas_ratio() <= docking.RESULT_RATIO + 0.02


# ── 「報告」工作區 ───────────────────────────────────────────
def test_the_report_workspace_shows_the_whole_chart(gui) -> None:
    """以前結果區只占兩成，1280×720 時圖只露出上緣 16 像素。"""
    ws, docking = small(gui)
    first_result(gui)
    ws.switch("builtin.report")
    settle()
    assert docking.canvas_ratio() == pytest.approx(0.40, abs=0.03)
    panel = histogram(gui)
    assert shown_height(gui) >= panel.height() - 1  # 不用捲動
    assert panel.figure.height() >= 250


def test_an_old_remembered_report_layout_gets_the_new_size_once(gui) -> None:
    """舊版記下的比例沒有寫是誰設的，而舊的預設幾乎看不到圖：改用新的，之後調過就照使用者的。"""
    ws, docking = small(gui)
    folder = gui.ctx.paths.workspaces_dir / "_builtin"
    folder.mkdir(parents=True, exist_ok=True)
    old = {"canvas_ratio": 0.78, "results_tab": "results.histogram"}
    (folder / "builtin.report.json").write_text(json.dumps(old), encoding="utf-8")
    ws.switch("builtin.report")
    settle()
    assert docking.canvas_ratio() == pytest.approx(0.40, abs=0.03)
    drag_to(gui, 0.6)
    ws.switch("builtin.all")
    ws.switch("builtin.report")
    settle()
    assert docking.canvas_ratio() == pytest.approx(0.6, abs=0.03)
