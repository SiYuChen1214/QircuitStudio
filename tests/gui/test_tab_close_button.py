"""分頁的關閉鈕只能有文字 ✕：換主題後 QtAds 會把它的圖示裝回來，變成「‹ ✕」。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

pytestmark = pytest.mark.gui


def close_buttons(gui) -> list[QPushButton]:
    return [
        d.tabWidget().findChild(QPushButton, "tabCloseButton")
        for d in gui.window.docking.docks.values()
        if d.tabWidget().findChild(QPushButton, "tabCloseButton") is not None
    ]


def test_close_buttons_keep_text_only_after_theme_changes(gui, qtbot) -> None:
    buttons = close_buttons(gui)
    assert buttons and all(b.icon().isNull() and b.text() == "✕" for b in buttons)
    for theme in ("dark", "light", "dark"):
        gui.ctx.settings.set("appearance.theme", theme)
        qtbot.wait(100)
        QApplication.processEvents()
        assert all(b.icon().isNull() for b in close_buttons(gui)), theme
        assert all(b.text() == "✕" for b in close_buttons(gui)), theme


def test_close_button_stays_text_only_after_changing_tab_order_and_accent(gui, qtbot) -> None:
    area = gui.window.docking.docks["results.histogram"].dockAreaWidget()
    area.setCurrentIndex(2)
    gui.ctx.settings.set("appearance.accent", "#d4503a")
    qtbot.wait(100)
    QApplication.processEvents()
    assert all(b.icon().isNull() for b in close_buttons(gui))
