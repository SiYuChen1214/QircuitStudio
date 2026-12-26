"""切換配色時釋放舊樣式，同時保留元件的區域設定。"""

import gc
from weakref import ref

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QLabel, QStyleFactory, QWidget

from qcs.gui.widgets.data_table import MARK, DataTable
from qcs.gui.widgets.elided_combo import ElidedCombo
from qcs.gui.widgets.field_state import repolish

pytestmark = pytest.mark.gui


def test_repeated_color_changes_release_retired_styles(gui, qapp, qtbot):
    # 量欄寬、勾選框與下拉欄位都需要查詢目前的樣式。強制畫出來，涵蓋平常被分頁蓋住的元件。
    table = DataTable(gui.ctx, "StyleLifetime", [("選取", MARK)])
    qtbot.addWidget(table)
    table.setRowCount(1)
    table.put_check(0, 0, True)
    combo = ElidedCombo()
    qtbot.addWidget(combo)
    combo.addItem("選項")
    table.show()
    combo.show()
    old = []
    for theme in ("studio-dark", "studio-light", "studio-dark"):
        table.fit()
        table.repaint()
        combo.repaint()
        old.append(ref(qapp.style()))
        gui.ctx.settings.set("appearance.theme", theme)
        qapp.processEvents()
        assert qapp.styleSheet() == gui.theme.stylesheet
    gc.collect()
    current = qapp.style()
    assert all(style() is None or style() is current for style in old)


@pytest.mark.parametrize("inherited", [True, False])
def test_repolish_keeps_local_style_rules(themed, qtbot, inherited):
    panel = QWidget()
    qtbot.addWidget(panel)
    label = QLabel("Test", panel)
    owner = panel if inherited else label
    owner.setStyleSheet('QLabel[marked="yes"] { color: #13579b; }')
    panel.show()
    label.setProperty("marked", "yes")
    repolish(label)
    assert label.palette().color(QPalette.ColorRole.WindowText).name() == "#13579b"
    label.setProperty("marked", "no")
    repolish(label)
    assert label.palette().color(QPalette.ColorRole.WindowText).name() != "#13579b"


def test_explicit_widget_style_takes_precedence_over_app_style(themed, qtbot, qapp):
    from qcs.gui.widgets.styling import widget_style

    label = QLabel("Test")
    qtbot.addWidget(label)
    custom = QStyleFactory.create("Fusion")
    custom.setParent(label)
    label.setStyle(custom)
    label.show()
    assert label.style() is not qapp.style()
    assert widget_style(label) is label.style()
