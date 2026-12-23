"""視窗測試用的外掛：把程式做到哪裡寫成一行一筆的 JSON，給外面的 drive.py 對時間。

只接收程式本來就會發出的訊號，不改電路，也不參與計算。沒有環境變數 QCS_WINDOW_TEST_LOG
就什麼都不做。時間用 perf_counter：Windows 與 Linux 上都是整台電腦共用的時鐘，兩個行程可以直接比。
"""

from __future__ import annotations

import json
import os
import time

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

SIZE = (1280, 720)
_alive = []


def register(api) -> None:
    path = os.environ.get("QCS_WINDOW_TEST_LOG")
    if path:
        _alive.append(Recorder(api._ctx, path))


class Recorder:
    def __init__(self, ctx, path: str) -> None:
        self.ctx = ctx
        # 開到程式結束為止
        self.out = open(path, "a", encoding="utf-8")  # noqa: SIM115
        self.last: dict[str, dict] = {}
        ctx.document.changed.connect(lambda *_a: self.document())
        ctx.results.run_state_changed.connect(self.run_state)
        ctx.results.mitigation_changed.connect(self.mitigation)
        self.timer = QTimer()
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.find_window)
        self.timer.start()

    def write(self, event: str, **data) -> None:
        if self.last.get(event) == data:  # 進度訊號很多，內容一樣就不重複記
            return
        self.last[event] = data
        self.out.write(json.dumps({"t": time.perf_counter(), "event": event, **data}) + "\n")
        self.out.flush()

    # ── 程式的狀態 ─────────────────────────────────────
    def document(self) -> None:
        doc = self.ctx.document
        self.write(
            "document",
            qubits=doc.model.num_qubits,
            ops=len(doc.model.operations),
            dirty=doc.dirty,
        )

    def run_state(self) -> None:
        results = self.ctx.results
        self.write(
            "run",
            running=results.running,
            message=results.message_key,
            result=str(results.result.finished_at) if results.result else None,
        )

    def mitigation(self) -> None:
        results = self.ctx.results
        self.write(
            "mitigation",
            running=results.mitigation_running,
            done=results.current_mitigation() is not None,
            error=results.mitigation_error,
            result=str(results.result.finished_at) if results.result else None,
        )

    # ── 視窗：固定大小與位置，告訴 drive.py 要按哪裡 ─────
    def find_window(self) -> None:
        window = next((w for w in QApplication.topLevelWidgets() if hasattr(w, "title_bar")), None)
        if window is None or not window.isVisible():
            return
        self.timer.stop()
        # 放在螢幕中央，螢幕比較小（或縮放比例高）就縮小，拖曳時才不會跑到螢幕外
        room = window.screen().availableGeometry()
        window.resize(min(SIZE[0], room.width() - 40), min(SIZE[1], room.height() - 40))
        window.move(
            room.x() + (room.width() - window.width()) // 2,
            room.y() + (room.height() - window.height()) // 2,
        )
        dock = window.docking.docks["noise.editor"]
        dock.toggleView(True)
        dock.raise_()
        QTimer.singleShot(1500, lambda: self.ready(window, dock.widget()))

    def ready(self, window: QWidget, noise: QWidget) -> None:
        area = noise.mitigation_status.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            area.ensureWidgetVisible(noise.mitigation_status)

        def center(widget: QWidget) -> list[int]:
            point = widget.mapTo(window, widget.rect().center())
            return [point.x(), point.y()]

        self.write(
            "window",
            handle=int(window.winId()),
            pid=os.getpid(),
            scale=window.devicePixelRatioF(),
            size=[window.width(), window.height()],
            close=center(window.title_bar.buttons["close"]),
            gate=center(window.findChild(QWidget, "GateTile_x")),
            drag=blank_spot(window),
        )


def blank_spot(window: QWidget) -> list[int]:
    """分頁列上最寬的空白處：按住拖曳就是移動視窗。分頁容器的空白處也會把滑鼠事件交給分頁列。"""
    row = next(w for w in window.findChildren(QWidget) if type(w).__name__ == "_DragRow")
    y, best, start = row.height() // 2, (0, 0), 0
    for x in range(row.width() + 1):
        spot = window.childAt(row.mapTo(window, QPoint(x, y))) if x < row.width() else None
        if type(spot).__name__ not in ("_DragRow", "_TabBox"):
            best = max(best, (x - start, start))
            start = x + 1
    point = row.mapTo(window, QPoint(best[1] + best[0] // 2, y))
    return [point.x(), point.y()]
