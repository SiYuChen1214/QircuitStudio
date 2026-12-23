"""循環垃圾只在介面執行緒回收，而且盡量不讓人看到停頓。

Python 的循環垃圾回收沒有自己的執行緒，由「剛好碰到配置門檻」的那條執行緒順手做。模擬在背景執行緒配置
大量小物件，實測約三分之二的回收落在背景；這時只要有計時器、動畫或元件等著回收，Qt 物件就在錯的執行緒
被刪除，整個行程當掉（Windows 是 0xC0000005）。所以關掉自動回收，改由介面執行緒的計時器做。

另一個好處是可以選時間。完整回收的時間大多花在走訪「還活著」的物件：套件、主視窗和面板有三十幾萬個，
走一遍要停一兩百毫秒，動畫會頓一下。所以把長期存在的物件凍結（不再走訪），分三種情況：

- 忙的時候每 0.2 秒清一小批年輕的，一次幾毫秒。
- 動畫播完的空檔，檢查上次凍結之後的物件（換掉的舊圖表），多半不到 30 毫秒。
- 停下來看結果時才重新整理：凍結的也檢查一次，再連同之後才載入的套件一起凍結，一百多毫秒。
"""

from __future__ import annotations

import gc
import time

from PySide6.QtCore import QAbstractAnimation, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication

FRAME_MS = 50  # 間隔不到這麼長的計時器都是動畫（一格 16～33 毫秒），到位就停


def moving() -> bool:
    """畫面上有動畫在播，或正按著滑鼠拖東西。

    不能只看 CPU 時間：Windows 每 15.6 毫秒才記一次，一格只畫幾毫秒的動畫常常完全沒記到。"""
    if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
        return True
    running = QAbstractAnimation.State.Running
    return any(
        any(t.isActive() and t.interval() <= FRAME_MS for t in window.findChildren(QTimer))
        or any(a.state() == running for a in window.findChildren(QAbstractAnimation))
        for window in QApplication.topLevelWidgets()
        if window.isVisible()
    )


class GuiGarbageCollector(QObject):
    """用 `install()` 裝，一個行程只有一個。"""

    INTERVAL_MS = 200
    IDLE_LOAD = 0.1  # 介面執行緒用不到一成的 CPU 才算閒著
    PAUSE_CHECKS = 2  # 安靜約 0.4 秒：動畫播完了
    BUSY_CHECKS = 50  # 一直沒有空檔（連續播放）：約 10 秒就不等了，不讓舊圖表占的記憶體一直累積
    READING_CHECKS = 15  # 安靜約 3 秒：停下來看結果了
    SETTLE_CHECKS = 150  # 有新東西之後約 30 秒才重新整理，不用每次停下來都做
    CROWD = 50_000  # 留下來的新物件超過這麼多（剛載入 Qiskit 約 11 萬個），下次停下來就整理

    def __init__(self, app: QObject) -> None:
        super().__init__(app)
        self._limit = gc.get_threshold()[0]
        self._cpu = time.thread_time()
        self._quiet = 0  # 連續幾次檢查都閒著：沒有新物件，也沒有動畫在播
        self._waited = 0  # 從第一批還沒收的新物件算起，過了幾次檢查；0＝沒有東西要收
        self._unsettled = 0  # 同上，從上次整理之後的第一批算起
        gc.disable()
        self._timer = QTimer(self)
        self._timer.setInterval(self.INTERVAL_MS)
        self._timer.timeout.connect(self.check)
        self._timer.start()

    def check(self) -> None:
        cpu = time.thread_time()
        busy = (cpu - self._cpu) * 1000 > self.INTERVAL_MS * self.IDLE_LOAD
        self._cpu = cpu
        grown = gc.get_count()[0] > self._limit  # 門檻和自動回收相同
        if grown:
            gc.collect(0)
        if grown or self._waited:
            self._waited += 1
        if grown or self._unsettled:
            self._unsettled += 1
        if not self._unsettled:
            return  # 上次整理之後沒有新東西，不用再看畫面有沒有在動
        self._quiet = 0 if busy or grown or moving() else self._quiet + 1
        if self._unsettled >= self.SETTLE_CHECKS and self._quiet >= self.READING_CHECKS:
            self.settle()
        elif self._waited and (
            self._quiet >= self.PAUSE_CHECKS or self._waited >= self.BUSY_CHECKS
        ):
            gc.collect()
            self._waited = 0
            if len(gc.get_objects()) > self.CROWD:
                self._unsettled = self.SETTLE_CHECKS

    def settle(self) -> None:
        """清一次垃圾，剩下的（模組、主視窗、面板）凍結。啟動完成時也呼叫一次。

        凍結的物件照樣會在沒有人用時釋放，只是不再檢查循環。後來才變成循環垃圾的（換掉的舊圖表）
        會留到下一次整理，所以每次都先解凍。"""
        gc.unfreeze()
        gc.collect()
        gc.freeze()
        self._waited = self._unsettled = 0


def install(app: QObject) -> GuiGarbageCollector:
    """把循環垃圾回收交給介面執行緒。重複呼叫沒有影響。"""
    existing = app.findChild(GuiGarbageCollector)
    return existing if existing is not None else GuiGarbageCollector(app)
