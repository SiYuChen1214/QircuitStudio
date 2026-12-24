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
    assert docking.expand_results()
    assert docking.canvas_ratio() == pytest.approx(docking.RESULT_RATIO, abs=0.04)
    # 使用者手動調過（或選了預設）之後，不再自動改
    docking.set_canvas_ratio(0.9)  # 非 auto：視為使用者的選擇
    assert not docking.expand_results()
    assert docking.canvas_ratio() == pytest.approx(0.9, abs=0.04)


def _drag(splitter, sizes: list[int]) -> None:
    """像使用者拖分隔線：splitterMoved 只有親手拖才會發出，setSizes 不會。"""
    splitter.setSizes(sizes)
    splitter.splitterMoved.emit(splitter.sizes()[0], 1)


@pytest.mark.parametrize("change", ["preset", "drag", "workspace"])
def test_maximize_works_after_the_size_was_changed_another_way(gui, qapp, change) -> None:
    """放大之後又用別的方式改了大小，就不再是「放大中」：下一次是放大，不是跳回很久以前的比例。"""
    _show(gui, qapp)
    docking = gui.window.docking
    gui.ctx.run_command("view.toggle_canvas_max")
    qapp.processEvents()
    if change == "preset":
        gui.ctx.run_command("view.layout_results")
    elif change == "drag":
        splitter, _ = docking._center_splitter()
        total = sum(splitter.sizes())
        _drag(splitter, [total * 2 // 5, total * 3 // 5])
    else:
        gui.window.workspaces.switch("builtin.analysis")
    qapp.processEvents()
    middle = docking.canvas_ratio()
    assert middle < 0.6
    gui.ctx.run_command("view.toggle_canvas_max")
    qapp.processEvents()
    assert docking.canvas_ratio() > 0.8
    gui.ctx.run_command("view.toggle_canvas_max")  # 再按一次才是還原，回到剛剛的大小
    qapp.processEvents()
    assert docking.canvas_ratio() == pytest.approx(middle, abs=0.04)


def test_results_first_is_one_press_away_and_another_press_goes_back(gui, qapp) -> None:
    """直方圖右上角的放大鈕：切到「結果優先」，再按一次回到原本的比例。"""
    _show(gui, qapp)
    docking = gui.window.docking
    docking.set_canvas_ratio(0.6)
    assert docking.results_zoomed("results.histogram") is False
    assert gui.ctx.run_command("view.toggle_results_max")
    qapp.processEvents()
    assert docking.canvas_ratio() == pytest.approx(docking.CANVAS_RATIOS["results"], abs=0.04)
    assert docking.results_zoomed("results.histogram") is True
    gui.ctx.run_command("view.toggle_results_max")
    qapp.processEvents()
    assert docking.canvas_ratio() == pytest.approx(0.6, abs=0.04)
    assert docking.results_zoomed("results.histogram") is False


@pytest.mark.parametrize("change", ["preset", "drag", "workspace"])
def test_results_first_works_after_the_size_was_changed_another_way(gui, qapp, change) -> None:
    _show(gui, qapp)
    docking = gui.window.docking
    docking.set_canvas_ratio(0.75)
    gui.ctx.run_command("view.toggle_results_max")
    qapp.processEvents()
    if change == "preset":
        gui.ctx.run_command("view.layout_balanced")
    elif change == "drag":
        splitter, _ = docking._center_splitter()
        total = sum(splitter.sizes())
        _drag(splitter, [total // 2, total - total // 2])
    else:
        gui.window.workspaces.switch("builtin.analysis")
    qapp.processEvents()
    middle = docking.canvas_ratio()
    assert 0.35 < middle < 0.6 and docking.results_zoomed("results.histogram") is False
    gui.ctx.run_command("view.toggle_results_max")
    qapp.processEvents()
    assert docking.canvas_ratio() < 0.33
    gui.ctx.run_command("view.toggle_results_max")
    qapp.processEvents()
    assert docking.canvas_ratio() == pytest.approx(middle, abs=0.04)


def test_a_layout_that_starts_with_results_first_can_be_undone(gui, qapp) -> None:
    """自己選了「結果優先」或上次就停在這裡：沒有「原本的比例」，按了回到平均分配。"""
    _show(gui, qapp)
    docking = gui.window.docking
    gui.ctx.run_command("view.layout_results")
    qapp.processEvents()
    assert docking.results_zoomed("results.histogram") is True
    gui.ctx.run_command("view.toggle_results_max")
    qapp.processEvents()
    assert docking.canvas_ratio() == pytest.approx(docking.CANVAS_RATIOS["balanced"], abs=0.04)


def test_results_first_counts_as_reached_when_the_canvas_cannot_shrink_further(gui, qapp) -> None:
    """視窗矮、量子位元多：畫布有最小高度，到不了 0.28。再按一次一樣要能回去。"""
    from qcs.app.edits import AddQubit

    for _ in range(6):
        gui.ctx.document.execute(AddQubit())
    gui.window.resize(1280, 720)
    gui.window.show()
    qapp.processEvents()
    docking = gui.window.docking
    docking.set_canvas_ratio(0.6)
    before = docking.canvas_ratio()
    gui.ctx.run_command("view.toggle_results_max")
    qapp.processEvents()
    assert docking.results_zoomed("results.histogram") is True
    gui.ctx.run_command("view.toggle_results_max")
    qapp.processEvents()
    assert docking.canvas_ratio() == pytest.approx(before, abs=0.02)


def test_results_zoom_only_applies_to_panels_under_the_canvas(gui, qapp) -> None:
    _show(gui, qapp)
    docking = gui.window.docking
    assert docking.results_zoomed("results.numbers") is False  # 同一格的其他分頁也算
    assert docking.results_zoomed("code.view") is None
    docking.docks["results.histogram"].setFloating()
    qapp.processEvents()
    assert docking.results_zoomed("results.histogram") is None


@pytest.mark.parametrize("change", ["drag", "workspace"])
def test_expanding_the_code_works_after_the_size_was_changed_another_way(gui, qapp, change) -> None:
    from PySide6.QtWidgets import QSplitter

    _show(gui, qapp)
    docking = gui.window.docking

    def code_area():
        area = docking.docks["code.view"].dockAreaWidget()
        splitter = area.parentWidget()
        while not isinstance(splitter, QSplitter):
            splitter = splitter.parentWidget()
        return area, splitter

    before = code_area()[0].height()
    assert docking.toggle_panel_maximized("code.view")
    qapp.processEvents()
    if change == "drag":
        area, splitter = code_area()
        total, index = sum(splitter.sizes()), splitter.indexOf(area)
        small = [(total - before) // (splitter.count() - 1)] * splitter.count()
        small[index] = before
        _drag(splitter, small)
    else:
        gui.window.workspaces.switch("builtin.report")
        gui.window.workspaces.switch("builtin.all")
    qapp.processEvents()
    middle = code_area()[0].height()
    assert docking.toggle_panel_maximized("code.view")
    qapp.processEvents()
    assert code_area()[0].height() > middle * 1.3


def test_maximizing_is_not_carried_into_another_workspace(gui, qapp) -> None:
    """放大是暫時的：換工作區就還原，回來也不會卡在放大的樣子、按了「還原」又沒反應。"""
    _show(gui, qapp)
    docking, workspaces = gui.window.docking, gui.window.workspaces
    workspaces.switch("builtin.all")
    before, code = docking.canvas_ratio(), docking.docks["code.view"]
    code_height = code.dockAreaWidget().height()
    gui.ctx.run_command("view.toggle_canvas_max")
    docking.toggle_panel_maximized("code.view")
    qapp.processEvents()
    assert docking.canvas_ratio() > before + 0.05
    workspaces.switch("builtin.analysis")
    qapp.processEvents()
    workspaces.switch("builtin.all")
    qapp.processEvents()
    assert docking.canvas_ratio() == pytest.approx(before, abs=0.02)
    assert abs(code.dockAreaWidget().height() - code_height) < 8


def test_a_layout_that_starts_maximized_can_still_be_restored(gui, qapp) -> None:
    """上次關閉時畫布是放大的：重開之後沒有「原本的比例」可以還原，就回到平均分配。"""
    _show(gui, qapp)
    docking = gui.window.docking
    gui.ctx.run_command("view.toggle_canvas_max")
    qapp.processEvents()
    assert docking.restore_state(docking.save_state())
    qapp.processEvents()
    assert docking.canvas_ratio() > 0.85
    gui.ctx.run_command("view.toggle_canvas_max")
    qapp.processEvents()
    assert docking.canvas_ratio() == pytest.approx(docking.CANVAS_RATIOS["balanced"], abs=0.04)


@pytest.mark.parametrize("key", ["circuit", "balanced", "results"])
def test_layout_presets_slide_like_maximizing_does(gui, qapp, qtbot, key) -> None:
    """三種版面比例和「畫布最大化」用同一種滑動，不是一下子換成新的大小。"""
    _show(gui, qapp)
    docking = gui.window.docking
    docking.set_canvas_ratio(0.4)
    gui.ctx.settings.set("appearance.motion", "on")
    assert gui.ctx.run_command(f"view.layout_{key}")
    assert docking.canvas_ratio() == pytest.approx(0.4, abs=0.02)  # 剛按下去：還在原本的大小
    glides = docking._glides.values()
    assert any(glide.gliding() for glide in glides)
    qtbot.waitUntil(lambda: not any(glide.gliding() for glide in glides), timeout=4000)
    assert docking.canvas_ratio() == pytest.approx(docking.CANVAS_RATIOS[key], abs=0.04)


def test_choosing_a_size_stops_a_running_glide(gui, qapp, qtbot) -> None:
    """畫布正滑向放大時選了別的比例：以後面的為準，不會又被動畫拉走。"""
    _show(gui, qapp)
    docking = gui.window.docking
    gui.ctx.settings.set("appearance.motion", "on")
    gui.ctx.run_command("view.toggle_canvas_max")
    assert any(glide.gliding() for glide in docking._glides.values())
    docking.set_canvas_ratio(0.4)
    qtbot.wait(700)
    assert docking.canvas_ratio() == pytest.approx(0.4, abs=0.04)
