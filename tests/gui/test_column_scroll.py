"""選項欄只能上下捲：橫向捲軸是關的，寬度不夠時右邊會被切掉、也捲不到。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from qcs.gui.metrics import TRANSPILE_LEFT_WIDTH
from qcs.gui.panels.compare_panel import ComparePanel
from qcs.gui.panels.transpile_panel import TranspilePanel
from qcs.gui.widgets.column_scroll import ColumnScroll

pytestmark = pytest.mark.gui


def test_the_column_grows_with_its_contents(qtbot) -> None:
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(0, 0, 0, 0)
    button = QPushButton("A")
    button.setFixedWidth(80)
    layout.addWidget(button)
    host = QWidget()
    row = QHBoxLayout(host)
    column = ColumnScroll(content, "Options", width=100)
    row.addWidget(column, 0)
    row.addWidget(QLabel("rest"), 1)
    qtbot.addWidget(host)
    host.resize(600, 200)
    host.show()
    QApplication.processEvents()
    assert column.width() == 100
    button.setFixedWidth(240)  # 換字級、換語言、加了一個很長的選項
    qtbot.waitUntil(lambda: column.width() == 240)
    assert column.viewport().width() == content.width() == 240
    button.setFixedWidth(80)
    qtbot.waitUntil(lambda: column.width() == 100)


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("language", ["zh_TW", "en"])
@pytest.mark.parametrize("make", [ComparePanel, TranspilePanel])
def test_options_are_never_cut_off(themed, qtbot, make, language) -> None:
    themed.ctx.catalog.load(language)
    panel = make(themed.ctx)
    qtbot.addWidget(panel)
    panel.resize(900, 520)
    panel.show()
    (column,) = panel.findChildren(ColumnScroll)
    for font_size in (14, 20):
        themed.ctx.settings.set("appearance.font_size", font_size)
        QApplication.processEvents()
        assert column.widget().width() <= column.viewport().width(), font_size
    if make is TranspilePanel:
        themed.ctx.settings.set("appearance.font_size", 11)
        qtbot.waitUntil(lambda: column.width() == TRANSPILE_LEFT_WIDTH)
