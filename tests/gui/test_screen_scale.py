"""螢幕縮放：視窗搬到縮放不同的螢幕、或在系統設定改縮放時，字型與圖要跟著換，不然會糊。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QFontDatabase, QMoveEvent
from PySide6.QtWidgets import QApplication

from qcs.gui.app import make_splash
from qcs.gui.theme.engine import ThemeEngine
from tests.gui.test_autosave import DISCARD, run_startup

pytestmark = pytest.mark.gui

NOTO, CRISP = "Noto Sans TC", "Microsoft JhengHei UI"


@pytest.fixture
def chinese_fonts(monkeypatch) -> None:
    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda *_: [NOTO, CRISP]))


def move_to_screen(window, monkeypatch, scale: float) -> None:
    """離屏平台只有一個螢幕：假裝視窗搬到縮放是 scale 的螢幕，送出 Qt 會送的事件。"""
    monkeypatch.setattr(window, "devicePixelRatioF", lambda: scale)
    QApplication.sendEvent(window, QEvent(QEvent.Type.DevicePixelRatioChange))


def test_moving_to_a_screen_with_another_scale_picks_the_matching_font(
    gui, qtbot, monkeypatch, chinese_fonts
) -> None:
    move_to_screen(gui.window, monkeypatch, 1.75)
    qtbot.waitUntil(lambda: gui.theme.tokens["font.cjk"] == NOTO, timeout=3000)
    move_to_screen(gui.window, monkeypatch, 1.0)
    qtbot.waitUntil(lambda: gui.theme.tokens["font.cjk"] == CRISP, timeout=3000)
    assert QApplication.font().families()[0] == CRISP


def test_the_font_waits_until_the_window_stops_moving(
    gui, qtbot, monkeypatch, chinese_fonts
) -> None:
    """換字型要重排整個介面（約一秒）。還在拖的時候就換，視窗會卡在半路。"""
    move_to_screen(gui.window, monkeypatch, 1.75)
    qtbot.waitUntil(lambda: gui.theme.tokens["font.cjk"] == NOTO, timeout=3000)
    move_to_screen(gui.window, monkeypatch, 1.0)
    for x in range(6):  # 每 100 毫秒動一下，總共比等待時間長
        qtbot.wait(100)
        event = QMoveEvent(QPoint(x + 1, 0), QPoint(x, 0))
        QApplication.sendEvent(gui.window, event)
        assert gui.theme.tokens["font.cjk"] == NOTO
    qtbot.waitUntil(lambda: gui.theme.tokens["font.cjk"] == CRISP, timeout=3000)


class ExternalScreen:
    """上次視窗所在的外接螢幕，縮放 150%。"""

    def __init__(self, screen) -> None:
        self._screen = screen

    def devicePixelRatio(self) -> float:
        return 1.5

    def __getattr__(self, name):
        return getattr(self._screen, name)


def test_startup_uses_the_scale_of_the_screen_the_window_opens_on(
    qapp, qtbot, paths, monkeypatch
) -> None:
    """先套主題才開視窗：不先知道會開在哪個螢幕，開好之後就要整個重套一次。"""
    from qcs.gui import app as app_module

    seen: list[float | None] = []
    apply = ThemeEngine.apply

    def watched(engine):
        seen.append(engine._ctx.services.get("screen_scale"))
        return apply(engine)

    monkeypatch.setattr(ThemeEngine, "apply", watched)
    monkeypatch.setattr(app_module, "make_splash", lambda app, *a, screen: make_splash(app, *a))
    screen = ExternalScreen(qapp.primaryScreen())
    window, _asked = run_startup(qapp, qtbot, paths, monkeypatch, DISCARD, screen=screen)
    try:
        assert seen[0] == 1.5
    finally:
        window.close()
