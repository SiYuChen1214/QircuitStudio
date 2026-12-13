"""無邊框視窗的「填滿螢幕」：要在螢幕最底下留 1 px，自動隱藏的工作列才叫得出來。"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.gui


def test_fill_screen_leaves_one_pixel_at_the_bottom_and_restores(gui, qapp) -> None:
    window = gui.window
    window.resize(1000, 700)
    qapp.processEvents()
    before = window.geometry()
    window.toggle_fill()
    available = window.screen().availableGeometry()
    assert window.filled
    assert window.geometry().bottom() == available.bottom() - 1  # 底下留 1 px
    window.toggle_fill()
    assert not window.filled and window.geometry() == before


def test_deferred_layout_is_cancelled_when_window_is_destroyed(qapp, qtbot, paths) -> None:
    """首幀和收合功能區都會延遲排版；視窗已刪除時，不能再存取標題列或面板。"""
    from types import SimpleNamespace

    from PySide6.QtCore import QEvent
    from shiboken6 import isValid

    from tests.gui.conftest import make_gui

    # 這裡自己銷毀視窗，不能再讓 qtbot 於測試結束時關第二次。
    owner = SimpleNamespace(addWidget=lambda _window: None)
    window = make_gui(qapp, owner, paths, restore_layout=False).window
    with qtbot.captureExceptions() as exceptions:
        window.toolbar.height_changed.emit()
        assert window.close()
        window.deleteLater()
        qapp.sendPostedEvents(window, QEvent.Type.DeferredDelete)
        assert not isValid(window)
        qapp.processEvents()
    assert not exceptions
