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

import pytest
from PySide6.QtWidgets import QApplication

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
    before = gc.get_freeze_count()
    early = EarlyStart(paths, qapp, Instance(), None, False)
    assert app_module.run(early=early) == 0
    window = early.shown[0]
    qtbot.addWidget(window)
    window.files.prompt_unsaved = lambda: "discard"
    assert gc.get_freeze_count() - before > 100_000
