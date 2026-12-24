"""逐步檢視長時間使用的資源：動畫物件不累積、反覆切步驟不漏記憶體、播放時的重繪有節流。"""

from __future__ import annotations

import gc
import math
import time
import tracemalloc

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QVariantAnimation
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.step_inspector import READY

pytestmark = pytest.mark.gui


def ready_panel(gui, qtbot):
    dock = gui.window.docking.docks["results.steps"]
    dock.toggleView(True)
    dock.raise_()
    panel = dock.widget()
    insp = panel.insp
    qtbot.waitUntil(
        lambda: insp.status == READY and insp.timeline.revision == gui.ctx.document.revision,
        timeout=60000,
    )
    QApplication.processEvents()
    return panel


def flush() -> None:
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()


def small_circuit(gui) -> None:
    for gate, qs in [("h", (0,)), ("cx", (0, 1)), ("t", (1,)), ("h", (1,)), ("s", (0,))]:
        gui.ctx.document.execute(AddOperation(gate, qs))


def test_animation_objects_do_not_pile_up(gui, qtbot) -> None:
    """每一步都會建一個動畫（以面板為父物件）：結束後一定要刪掉，不然按幾百次就留下幾百個。"""
    small_circuit(gui)
    gui.ctx.settings.set("appearance.motion", "on")
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    for _ in range(40):
        for step in (1, 2, 3, 4, 5, 3, 1, 0):
            insp.set_step(step)
            QApplication.processEvents()
    qtbot.wait(700)  # 讓最後一個動畫跑完
    flush()
    assert len(panel.findChildren(QVariantAnimation)) <= 2


@pytest.mark.parametrize("speed", ["1", "2", "4"])
def test_the_phase_dial_finishes_before_the_next_step_while_playing(gui, qtbot, speed) -> None:
    """播放 4× 時每步只有 200 毫秒：指針要在下一步來之前轉到，不然每一步都跳一下。"""
    small_circuit(gui)
    gui.ctx.settings.set("appearance.motion", "on")
    gui.ctx.settings.set("inspect.speed", speed)
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    panel.page_control.set_value("phase")
    panel._page_changed("phase")
    insp.set_step(2)
    QApplication.processEvents()
    panel.phase_table.selectRow(panel._phase_basis.index(0b11))  # |00⟩ 是量相位的基準，不會動
    insp.set_playing(True)
    panel._play_timer.stop()  # 下一格由測試自己走，不靠機器多快
    insp.tick()  # 播放的下一格是 T 閘：|11⟩ 的相位轉 45°
    qtbot.waitUntil(lambda: panel._needle is not None, timeout=2000)
    target = panel._needle.target
    panel._needle.angle, panel._needle.velocity = target - math.radians(45), 0.0  # 從頭量一次
    for _ in range(insp.interval_ms // 16):
        panel._spring_clock = time.perf_counter() - 0.016
        panel._spring_tick()
        panel._spring_timer.stop()
    assert abs(math.degrees(panel.dial.shown_after() - target)) < 0.45  # 45° 的 1%
    insp.set_playing(False)


def test_stepping_many_times_does_not_leak_memory(gui, qtbot) -> None:
    small_circuit(gui)
    gui.ctx.settings.set("appearance.motion", "off")
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    panel.page_control.set_value("phase")
    panel._page_changed("phase")

    def cycle(times: int) -> None:
        for _ in range(times):
            for step in (1, 2, 3, 4, 5, 4, 2, 0):
                insp.set_step(step)
                QApplication.processEvents()
        flush()

    cycle(5)  # 暖機：第一次會建快取、字型、圖形
    gc.collect()
    objects_before = len(gc.get_objects())  # tracemalloc 的快照本身是上萬個物件：要在拍快照之前數
    tracemalloc.start()
    before = tracemalloc.take_snapshot()
    figures_before = len(panel.figure.figure.axes)
    cycle(30)
    gc.collect()
    objects_after = len(gc.get_objects())
    after = tracemalloc.take_snapshot()
    tracemalloc.stop()
    growth = sum(stat.size_diff for stat in after.compare_to(before, "filename"))
    assert growth < 8 * 2**20, f"Python 記憶體多了 {growth / 2**20:.1f} MiB"
    assert objects_after - objects_before < 1500, objects_after - objects_before
    assert len(panel.figure.figure.axes) == figures_before  # 球沒有一直重建、疊加
    # 時間軸的快取有上限
    tl = insp.timeline
    assert len(tl._snapshots) <= 64 and len(tl._deltas) <= 32


def test_redraws_are_throttled_while_playing(gui, qtbot) -> None:
    """播放時的重畫有節流：短時間內一大堆通知只畫第一次和最後一次。"""
    small_circuit(gui)
    gui.ctx.settings.set("appearance.motion", "off")
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    calls: list[int] = []
    original = panel.refresh
    panel.refresh = lambda: (calls.append(1), original())[1]  # type: ignore[method-assign]
    insp.playing = True
    insp.step = 2
    for _ in range(60):
        panel._request_refresh()
    assert len(calls) == 1  # 第一個馬上畫
    qtbot.waitUntil(lambda: not panel._cooling, timeout=2000)
    assert len(calls) == 2  # 冷卻期間累積的合併成一次
    insp.playing = False
    for _ in range(5):
        panel._request_refresh()  # 手動單步：不節流，每次都畫
    assert len(calls) == 7


def test_a_destroyed_panel_leaves_no_listeners_behind(gui, qtbot) -> None:
    """面板銷毀後，app 層的事件來源不能還握著它（否則之後的編輯會呼叫已刪除的物件）。"""
    from qcs.gui.panels.step_inspector import StepInspectorPanel

    small_circuit(gui)
    insp = ready_panel(gui, qtbot).insp
    changed_before = len(insp.changed._slots)
    settings_before = len(gui.ctx.settings.changed._slots)
    extra = StepInspectorPanel(gui.ctx)  # 另一個獨立的面板（不放進停靠系統）
    assert len(insp.changed._slots) == changed_before + 1
    extra.deleteLater()
    flush()
    assert len(insp.changed._slots) == changed_before
    assert len(gui.ctx.settings.changed._slots) == settings_before
    gui.ctx.document.execute(AddOperation("x", (0,)))  # 不會因為已刪除的面板而出錯
    insp.set_step(1)
