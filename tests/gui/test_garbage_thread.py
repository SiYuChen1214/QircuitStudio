"""循環垃圾只在介面執行緒回收，而且不讓一次完整回收卡住畫面太久。

Python 由「剛好碰到配置門檻」的那條執行緒做垃圾回收。模擬在背景執行時會配置大量物件，回收多半落在
背景執行緒；那時若有計時器、動畫或元件等著回收，Qt 物件就在錯的執行緒被刪除，整個行程當掉。
"""

from __future__ import annotations

import gc
import os
import subprocess
import sys
import threading
import weakref
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, QPointF, Qt, QTimer, QVariantAnimation
from PySide6.QtWidgets import QApplication, QWidget

from qcs.gui import garbage
from qcs.gui.canvas.view import CircuitView

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]


def churn(count: int) -> None:
    """配置很多有循環的小物件：一定會碰到自動回收的門檻。"""
    for _ in range(count):
        loop: list = []
        loop.append(loop)


class Node:
    """自己指著自己：只有垃圾回收清得掉。"""

    def __init__(self) -> None:
        self.me = self


def test_garbage_is_only_collected_on_the_gui_thread(gui, qtbot) -> None:
    collected_by: list[bool] = []
    main = threading.main_thread()

    def note(_phase: str, _info: dict) -> None:
        collected_by.append(threading.current_thread() is main)

    node = weakref.ref(Node())
    gc.callbacks.append(note)
    try:
        worker = threading.Thread(target=churn, args=(100_000,))
        worker.start()
        qtbot.waitUntil(lambda: not worker.is_alive() and node() is None, timeout=15000)
    finally:
        gc.callbacks.remove(note)
        worker.join()
    assert collected_by and all(collected_by)


def test_dropping_a_timer_during_background_work_does_not_crash() -> None:
    """重現當機：一邊丟掉有循環的計時器，一邊讓背景執行緒配置大量物件。要用獨立行程，當掉才不會帶走測試。"""
    code = """
import threading, time
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
app = QApplication([])
from qcs.gui.early import prepare_application
prepare_application()

class Holder:
    pass

busy = True
def work():
    while busy:
        loop = []
        loop.append(loop)

worker = threading.Thread(target=work)
worker.start()
end = time.monotonic() + 2
while time.monotonic() < end:
    holder = Holder()
    holder.me, holder.timer = holder, QTimer()
    holder.timer.start(1)
    app.processEvents()
busy = False
worker.join()
"""
    done = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=ROOT,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    assert done.returncode == 0, (done.returncode, done.stderr[-2000:])
    assert "another thread" not in done.stderr


# ── 什麼時候回收 ───────────────────────────────────────
class Session:
    """假的時鐘與回收器。pass_time(秒, load, new)：這段時間介面用了幾成 CPU、每次檢查前多了幾個物件。"""

    def __init__(self, monkeypatch) -> None:
        self.cpu, self.new, self.log = 0.0, 0, []
        self.alive = 20_000  # 上次凍結之後才有、而且還在用的物件
        fake_gc = SimpleNamespace(
            disable=lambda: None,
            get_threshold=lambda: (700, 10, 10),
            get_count=lambda: (self.new, 0, 0),
            get_objects=lambda: range(self.alive),
            collect=lambda generation=2: self.log.append("full" if generation == 2 else "young"),
            freeze=lambda: self.log.append("freeze"),
            unfreeze=lambda: self.log.append("unfreeze"),
        )
        monkeypatch.setattr(garbage, "gc", fake_gc)
        monkeypatch.setattr(garbage, "time", SimpleNamespace(thread_time=lambda: self.cpu))
        self.owner = QObject()
        self.collector = garbage.GuiGarbageCollector(self.owner)

    def pass_time(self, seconds: float, *, load: float, new: int = 0) -> list[str]:
        """回傳這段時間做了哪些事。"""
        step = self.collector.INTERVAL_MS / 1000
        before = len(self.log)
        for _ in range(round(seconds / step)):
            self.cpu, self.new = self.cpu + step * load, new
            self.collector.check()
        return self.log[before:]

    def animate(self, seconds: float) -> list[str]:
        return self.pass_time(seconds, load=0.6, new=5000)

    def rest(self, seconds: float) -> list[str]:
        return self.pass_time(seconds, load=0.01)


@pytest.fixture
def session(qapp, monkeypatch) -> Session:
    return Session(monkeypatch)


def test_a_full_collection_waits_for_the_end_of_an_animation(session) -> None:
    """完整回收要停幾十毫秒：動畫播到一半做，畫面就會頓一下。"""
    assert set(session.animate(8)) == {"young"}  # 忙的時候照樣清年輕的
    assert session.rest(1) == ["full"]
    assert session.rest(1) == []  # 沒有新東西就不用再做


def test_memory_stays_bounded_when_the_interface_is_never_quiet(session) -> None:
    """一直播放或連續操作時，等不到空檔也要做，否則舊圖表占的記憶體會一直累積。"""
    assert 25 <= session.animate(300).count("full") <= 35


def animation_timer(window: QWidget) -> QTimer:
    """程式裡大部分的動畫：每格一次的計時器，掛在元件底下，到位就停。"""
    timer = QTimer(QWidget(window))
    timer.start(16)
    return timer


def tab_animation(window: QWidget) -> QVariantAnimation:
    """停靠分頁讓位、逐步檢視換步：Qt 自己的動畫類別。"""
    animation = QVariantAnimation(window, startValue=0.0, endValue=1.0, duration=60_000)
    animation.start()
    return animation


@pytest.mark.parametrize("start_animation", [animation_timer, tab_animation])
def test_a_light_animation_is_not_a_quiet_moment(session, qtbot, start_animation) -> None:
    """Windows 每 15.6 毫秒才記一次 CPU 時間，一格只畫幾毫秒的動畫看起來就像完全沒有在忙。"""
    window = QWidget()
    qtbot.addWidget(window)
    window.show()
    animation = start_animation(window)
    session.animate(1)
    assert session.pass_time(5, load=0) == []
    animation.stop()
    assert session.pass_time(1, load=0) == ["full"]


def maximize_canvas(gui) -> None:
    gui.ctx.run_command("view.toggle_canvas_max")


def snap_to_the_next_cell(gui) -> None:
    view = gui.window.docking.docks["circuit.canvas"].widget().findChild(CircuitView)
    view.scene_.show_drop_hint(0, 0, view.tokens)
    view.snap_glide.moved(view.scene_.drop_hint, (0, 0), QPointF(100, 50))
    view.snap_glide.moved(view.scene_.drop_hint, (1, 0), QPointF(164, 50))


def turn_the_bloch_sphere(gui) -> None:
    gui.window.docking.docks["results.bloch"].widget().set_view_preset("x")


@pytest.mark.parametrize("play", [maximize_canvas, snap_to_the_next_cell, turn_the_bloch_sphere])
def test_animations_outside_a_widget_are_recognised_too(gui, qtbot, play) -> None:
    """這三個動畫由小幫手播放，不是元件自己播。計時器沒有掛在元件底下的話就認不出來，
    元件被刪掉之後還會繼續跑。"""
    gui.window.show()
    gui.window.docking.docks["results.bloch"].raise_()
    gui.ctx.settings.set("appearance.motion", "on")
    figure = gui.window.docking.docks["results.bloch"].widget().figure
    qtbot.waitUntil(figure.isVisible, timeout=5000)  # 球還沒畫出來時，轉視角不會有動畫
    qtbot.waitUntil(lambda: not garbage.moving(), timeout=5000)
    play(gui)
    assert garbage.moving()
    qtbot.waitUntil(lambda: not garbage.moving(), timeout=5000)


def test_dragging_is_not_a_quiet_moment(session, monkeypatch) -> None:
    held = [Qt.MouseButton.LeftButton]
    monkeypatch.setattr(garbage.QApplication, "mouseButtons", lambda: held[0])
    session.animate(1)
    assert session.pass_time(5, load=0) == []
    held[0] = Qt.MouseButton.NoButton
    assert session.pass_time(1, load=0) == ["full"]


def test_nothing_keeps_animating_in_an_idle_window(gui, qtbot) -> None:
    """動畫的計時器到位就要停。有一個空轉的話，除了耗電，也永遠等不到空檔。"""
    gui.window.show()
    qtbot.waitUntil(lambda: not garbage.moving(), timeout=5000)
    qtbot.wait(300)
    assert not garbage.moving()


def test_permanent_objects_are_only_examined_while_the_user_reads(session) -> None:
    """重新整理凍結的物件要停一兩百毫秒：只在停下來看結果時做，兩個動作之間的停頓不算。"""
    for _ in range(60):
        session.animate(2)
        session.rest(1)
    assert "unfreeze" not in session.log
    assert session.rest(10) == ["unfreeze", "full", "freeze"]
    session.animate(2)
    assert "unfreeze" not in session.rest(10)  # 剛做過，不用每次停下來都做
    assert session.rest(60).count("unfreeze") == 1


def test_newly_loaded_packages_are_frozen_at_the_next_pause(session) -> None:
    """Qiskit 是視窗出現之後才在背景載入的，多出十一萬個會一直留著的物件。
    等到 30 秒後才凍結的話，這段時間每次回收都要多停一百毫秒。"""
    session.alive = 110_000
    session.animate(2)
    assert session.rest(5) == ["full", "unfreeze", "full", "freeze"]
    session.alive = 20_000
    session.animate(2)
    assert session.rest(5) == ["full"]


def test_background_work_is_not_mistaken_for_a_quiet_moment(session) -> None:
    """背景執行緒一直配置物件、介面只剩忙碌轉圈：太常回收的話，轉圈會一頓一頓的，計算也變慢。"""
    done = session.pass_time(60, load=0.05, new=5000)
    assert "unfreeze" not in done
    assert 1 <= done.count("full") <= 15


def test_objects_that_were_frozen_can_still_be_released(qapp) -> None:
    """凍結的物件後來沒有人用了（換掉的舊圖表），下一次整理要收得掉，不然就是漏記憶體。"""
    collector = garbage.install(qapp)
    node = Node()
    alive = weakref.ref(node)
    collector.settle()
    del node
    gc.collect()
    assert alive() is not None  # 還凍結著
    collector.settle()
    assert alive() is None


def test_a_collection_during_a_test_skips_what_earlier_tests_left_behind(gui) -> None:
    """測試行程會累積上百萬個物件，走一遍要停半秒到一秒多。看時間的測試途中剛好輪到，就會偶爾失敗。"""
    assert gc.get_freeze_count() > 100_000  # 套件、主視窗，以及前面測試留下的
    assert len(gc.get_objects()) < 20_000


def test_startup_leaves_permanent_objects_out_of_later_collections(
    qapp, qtbot, paths, monkeypatch
) -> None:
    """模組和主視窗一直都在，每次完整回收都走訪它們要停一百多毫秒，畫面會頓一下。"""
    from qcs.gui import app as app_module
    from qcs.gui.early import EarlyStart
    from qcs.gui.main_window import MainWindow

    class Instance:
        def release(self) -> None:
            pass

    monkeypatch.setattr(MainWindow, "_update_finder", staticmethod(lambda: ([], False)))
    monkeypatch.setattr(QApplication, "exec", staticmethod(lambda: 0))
    gc.unfreeze()  # 測試一開始就凍結了前面留下的物件（conftest），先還原才量得出啟動凍結了多少
    before = gc.get_freeze_count()
    early = EarlyStart(paths, qapp, Instance(), None, False)
    assert app_module.run(early=early) == 0
    window = early.shown[0]
    qtbot.addWidget(window)
    window.files.prompt_unsaved = lambda: "discard"
    assert gc.get_freeze_count() - before > 100_000
