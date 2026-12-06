"""掃描與轉譯：主要按鈕固定在面板頂部（面板很矮、選項欄放不下時，也不用往下捲才按得到）。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QScrollArea

from qcs.gui.panels.scan_panel import ScanPanel
from qcs.gui.panels.transpile_panel import TranspilePanel

pytestmark = pytest.mark.gui


@pytest.mark.parametrize(
    ("panel_class", "names"),
    [
        (ScanPanel, ("run_button", "cancel_button", "export_button")),
        (TranspilePanel, ("run_button", "export_button")),
    ],
)
def test_primary_buttons_are_visible_in_a_short_panel_and_not_inside_a_scroll_area(
    gui, qtbot, panel_class, names
) -> None:
    panel = panel_class(gui.ctx)
    qtbot.addWidget(panel)
    panel.resize(900, 180)  # 很矮：選項欄一定放不下
    panel.show()
    QApplication.processEvents()
    for name in names:
        button = getattr(panel, name)
        if button.isHidden():  # 「取消」平常是隱藏的（沒有在執行），位置沒有意義
            continue
        top_left = button.mapTo(panel, button.rect().topLeft())
        assert top_left.y() >= 0 and top_left.y() + button.height() <= panel.height(), name
        assert button.isVisible(), name
        parent = button.parentWidget()
        while parent is not None and parent is not panel:
            assert not isinstance(parent, QScrollArea), f"{name} 在捲動區裡面"
            parent = parent.parentWidget()
    # 主要按鈕在選項欄的上方
    run = panel.run_button.mapTo(panel, panel.run_button.rect().topLeft()).y()
    options = panel.note.mapTo(panel, panel.note.rect().topLeft()).y()
    assert run < options
