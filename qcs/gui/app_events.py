"""整個程式共用的一個全域事件過濾器。

裝在 QApplication 上的 Python 過濾器，每一個 Qt 事件都要先替物件和事件各建一個 Python 包裝再呼叫進來，
就算什麼都不做也要幾微秒。開一次主視窗有四萬多個事件（樣式、配色、建立子元件…），原本三個功能各裝一個，
光是「看一眼就放行」就占掉開窗時間的一半。這裡只裝一個：事件種類沒有人要就立刻放行，有人要才轉給它。

用法：物件照平常寫 `eventFilter`，改用 `listen_app_events(self, 種類)` 登記，不要自己裝到 QApplication 上。
物件銷毀後自動停止。背景執行緒的事件一律不轉（碰 Qt 元件會讓整個程式當掉）。
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QThread


class _AppEvents(QObject):
    def __init__(self, app: QCoreApplication) -> None:
        super().__init__(app)
        self._listeners: dict[QEvent.Type, tuple[QObject, ...]] = {}
        app.installEventFilter(self)

    def add(self, listener: QObject, kinds: Iterable[QEvent.Type]) -> None:
        for kind in kinds:
            # 新的排前面：和 Qt 一樣，後裝的過濾器先收到。用 tuple，轉送途中有人登記或離開也不影響這一輪
            self._listeners[kind] = (listener, *self._listeners.get(kind, ()))
        key = id(listener)
        listener.destroyed.connect(lambda *_args: self._remove(key))

    def _remove(self, key: int) -> None:
        for kind, listeners in list(self._listeners.items()):
            kept = tuple(item for item in listeners if id(item) != key)
            if kept:
                self._listeners[kind] = kept
            else:
                del self._listeners[kind]

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        listeners = self._listeners.get(event.type())
        if listeners is None or not QThread.isMainThread():
            return False
        return any(listener.eventFilter(obj, event) for listener in listeners)


def _hub(app: QCoreApplication) -> _AppEvents | None:
    return app.findChild(_AppEvents, options=Qt.FindChildOption.FindDirectChildrenOnly)


def listen_app_events(listener: QObject, kinds: Iterable[QEvent.Type]) -> None:
    """讓 listener.eventFilter 收到整個程式裡這幾種事件，直到 listener 銷毀。"""
    app = QCoreApplication.instance()
    if app is None:
        raise RuntimeError("還沒有 QApplication，不能監聽全域事件")
    (_hub(app) or _AppEvents(app)).add(listener, kinds)


@contextmanager
def app_events_paused(app: QCoreApplication) -> Iterator[None]:
    """這段期間不轉送全域事件。給「整個介面換樣式表」用：一次六萬多個事件，沒有一個是監聽者要處理的。"""
    hub = _hub(app)
    if hub is not None:
        app.removeEventFilter(hub)
    try:
        yield
    finally:
        if hub is not None:
            app.installEventFilter(hub)
