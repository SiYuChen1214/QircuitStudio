"""循環垃圾只在介面執行緒回收，而且不讓一次完整回收卡住畫面太久。

Python 的循環垃圾回收沒有自己的執行緒，由「剛好碰到配置門檻」的那條執行緒順手做。模擬在背景執行緒配置
大量小物件，實測約三分之二的回收落在背景；這時只要有計時器、動畫或元件等著回收，Qt 物件就在錯的執行緒
被刪除，整個行程當掉（Windows 是 0xC0000005）。所以關掉自動回收，改由介面執行緒的計時器用同樣的門檻做。

另一個好處是可以選時間：啟動時載入的二十幾萬個物件會一直用到程式結束，每次完整回收都走訪它們要停
一百多毫秒，動畫會頓一下。啟動完成後把它們凍結，之後只看新的物件。
"""

from __future__ import annotations

import gc

from PySide6.QtCore import QObject, QTimer


class GuiGarbageCollector(QObject):
    """用 `install()` 裝，一個行程只有一個。"""

    INTERVAL_MS = 1000

    def __init__(self, app: QObject) -> None:
        super().__init__(app)
        self._limits = gc.get_threshold()
        gc.disable()
        self._timer = QTimer(self)
        self._timer.setInterval(self.INTERVAL_MS)
        self._timer.timeout.connect(self.check)
        self._timer.start()

    def check(self) -> None:
        """和自動回收相同的規則：新物件夠多才做，年輕的做幾次之後才往老的做。"""
        young, middle, old = gc.get_count()
        if young > self._limits[0]:
            gc.collect(2 if old > self._limits[2] else 1 if middle > self._limits[1] else 0)

    def settle(self) -> None:
        """啟動完成：清一次垃圾，剩下的（模組、主視窗、面板）之後都不再走訪。

        凍結的物件照樣會在沒有人用時釋放，只是不再檢查循環。會反覆建立的東西都在這之後才出現。"""
        gc.collect()
        gc.freeze()


def install(app: QObject) -> GuiGarbageCollector:
    """把循環垃圾回收交給介面執行緒。重複呼叫沒有影響。"""
    existing = app.findChild(GuiGarbageCollector)
    return existing if existing is not None else GuiGarbageCollector(app)
