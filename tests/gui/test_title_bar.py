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
