"""開主視窗的固定成本：每個元件只解析一次樣式、全域事件只過濾一次、預設權杖只算一次。

不量時間（機器快慢會變），改數「做了幾次」。這幾件事也決定了整套 GUI 測試要跑多久，因為每個測試都開一次視窗。
"""

from __future__ import annotations

import threading
from collections import Counter

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget
from shiboken6 import getCppPointer

from qcs.gui.app_events import listen_app_events
from qcs.gui.widgets.anim import tokens_of
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui


def test_components_without_a_theme_share_one_read_only_set_of_tokens() -> None:
    tokens = tokens_of(None)
    assert tokens_of(None) is tokens
    with pytest.raises(TypeError):
        tokens["space.2"] = 0


def test_windows_share_one_application_event_filter(qapp, qtbot, paths, monkeypatch) -> None:
    """QApplication 上的 Python 過濾器，每個 Qt 事件都要過一次；多裝一個，開一次視窗就多跑五萬多次。"""
    installed: list[QObject] = []
    install = qapp.installEventFilter

    def spy(target: QObject) -> None:
        installed.append(target)
        install(target)

    monkeypatch.setattr(qapp, "installEventFilter", spy)
    make_gui(qapp, qtbot, paths)
    make_gui(qapp, qtbot, paths)
    assert len(set(installed)) <= 1  # 換樣式時會先卸下、再裝回同一個


class _StyleChanges(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.per_widget: Counter[int] = Counter()

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.StyleChange and isinstance(obj, QWidget):
            self.per_widget[getCppPointer(obj)[0]] += 1
        return False


def test_building_the_window_does_not_resolve_styles_over_and_over(qapp, qtbot, paths) -> None:
    """樣式表生效時，元件每換一次父元件，整棵子樹就重新解析一次樣式。停靠系統會把面板搬好幾次家，
    裝滿內容才搬，量到每個元件平均 4.6 次；先排好空的停靠殼、最後才放內容，平均 3.4 次。"""
    changes = _StyleChanges()
    qapp.installEventFilter(changes)
    try:
        window = make_gui(qapp, qtbot, paths).window
    finally:
        qapp.removeEventFilter(changes)
    widgets = window.findChildren(QWidget)
    average = sum(changes.per_widget[getCppPointer(w)[0]] for w in widgets) / len(widgets)
    assert average < 4.0


def test_panels_are_measured_with_their_final_style(gui) -> None:
    """捲動區會記住第一次量到的內容寬度。建面板時若還沒套樣式表，記住的寬度偏小，文字就被切掉一截。"""
    dock = gui.window.docking.docks["results.compare"]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    entries = dock.widget().findChild(QScrollArea, "CompareEntriesScroll")
    assert entries.viewport().width() >= entries.widget().sizeHint().width()


class _Listener(QObject):
    def __init__(self, name: str, log: list, *, stop: bool = False) -> None:
        super().__init__()
        self.name, self.log, self.stop = name, log, stop

    def eventFilter(self, _obj, event) -> bool:
        self.log.append((self.name, event.type()))
        return self.stop


def send(qapp, kind: QEvent.Type) -> None:
    QCoreApplication.sendEvent(qapp, QEvent(kind))


def test_app_events_deliver_only_the_requested_kinds_newest_first(qapp) -> None:
    log: list = []
    first, second = _Listener("first", log), _Listener("second", log)
    listen_app_events(first, (QEvent.Type.User, QEvent.Type.ToolTip))
    listen_app_events(second, (QEvent.Type.User,))
    send(qapp, QEvent.Type.User)
    send(qapp, QEvent.Type.ToolTip)
    send(qapp, QEvent.Type.Clipboard)  # 沒有人要
    assert log == [
        ("second", QEvent.Type.User),  # 和 Qt 一樣，後裝的先收到
        ("first", QEvent.Type.User),
        ("first", QEvent.Type.ToolTip),
    ]


def test_a_listener_that_handles_an_event_stops_the_older_ones(qapp) -> None:
    log: list = []
    older, newer = _Listener("older", log), _Listener("newer", log, stop=True)
    listen_app_events(older, (QEvent.Type.User,))
    listen_app_events(newer, (QEvent.Type.User,))
    send(qapp, QEvent.Type.User)
    assert log == [("newer", QEvent.Type.User)]


def test_a_destroyed_listener_no_longer_receives_events(qapp) -> None:
    log: list = []
    listener = _Listener("gone", log)
    listen_app_events(listener, (QEvent.Type.User,))
    listener.deleteLater()
    QCoreApplication.sendPostedEvents(listener, QEvent.Type.DeferredDelete)
    send(qapp, QEvent.Type.User)
    assert log == []


def test_events_in_other_threads_never_reach_a_listener(qapp) -> None:
    """全域過濾器在「收到事件的執行緒」裡被呼叫，背景執行緒碰 Qt 元件會讓整個程式當掉。"""
    log: list = []
    listener = _Listener("ui", log)
    listen_app_events(listener, (QEvent.Type.User,))
    target = QObject()
    target.moveToThread(None)

    def run() -> None:
        QCoreApplication.sendEvent(target, QEvent(QEvent.Type.User))

    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    assert log == []
