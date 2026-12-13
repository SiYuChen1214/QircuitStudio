"""P2 第 3a 批（第四份設計審查第 3 點）：雜訊面板的快速設定改成「符號｜說明｜數值｜滑桿」四欄，
並在 365 px 的窄停靠區留出真正的餘裕（不是剛好塞得下）。

寬度在中文、英文，標準、寬鬆密度，預設與最大字級，以及「選了假後端」（多出提示與「清除」按鈕）時
都要量：審查指出字型、縮放、語言都會讓剛好塞得下的版面破掉。"""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication, QPushButton, QScrollArea

from qcs.app.settings import SETTINGS_FORMAT_VERSION
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui

DOCK_WIDTH = 365  # 1360×820 視窗時雜訊面板的停靠區寬度
HEADROOM = 25  # 預設字級時，最小寬度至少比停靠區窄這麼多
MAX_FONT = 20  # 設定裡字級的上限：這時只要求放得進停靠區


@pytest.fixture(scope="module")
def layout_font(qapp) -> Iterator[None]:
    """Windows 的離屏 Qt 有時一個字型都沒有，連英文字母也用全形方塊量寬。
    只在這個模組借用系統字型，不能靠放寬停靠區或略過測試來掩蓋溢位。
    """
    if QFontDatabase.families():
        yield
        return
    for name in ("NotoSansTC-VF.ttf", "IBMPlexSansTC-Regular.ttf", "msjh.ttc", "segoeui.ttf"):
        path = QStandardPaths.locate(QStandardPaths.StandardLocation.FontsLocation, name)
        if path and (font_id := QFontDatabase.addApplicationFont(path)) >= 0:
            try:
                yield
            finally:
                QFontDatabase.removeApplicationFont(font_id)
            return
    pytest.fail("Qt 找不到可用字型，無法測量停靠區寬度")


def noise_panel(gui):
    gui.window.resize(1360, 820)
    dock = gui.window.docking.docks["noise.editor"]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def min_width(panel) -> int:
    QApplication.processEvents()
    return panel.findChild(QScrollArea).widget().minimumSizeHint().width()


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("language", ["zh_TW", "en"])
@pytest.mark.parametrize("density", ["standard", "comfortable"])
@pytest.mark.parametrize("font_size", [14, MAX_FONT])
def test_the_panel_leaves_room_in_a_365px_dock(
    qapp, qtbot, paths, language, density, font_size
) -> None:
    paths.data.mkdir(parents=True, exist_ok=True)
    values = {
        "ui.language": language,
        "appearance.density": density,
        "appearance.font_size": font_size,
    }
    limit = DOCK_WIDTH - HEADROOM if font_size == 14 else DOCK_WIDTH
    paths.settings_file.write_text(
        json.dumps({"format_version": SETTINGS_FORMAT_VERSION, "values": values}),
        encoding="utf-8",
    )
    gui = make_gui(qapp, qtbot, paths)
    panel = noise_panel(gui)
    panel.setFixedWidth(DOCK_WIDTH)
    assert min_width(panel) <= limit
    # 選了假後端：多出行內提示，「選擇假後端…」旁邊多出「清除，改回自訂規則」
    gui.ctx.settings.set("sim.noise_source", "fake_backend:FakeManilaV2")
    assert panel.backend_notice.isVisibleTo(panel)
    assert min_width(panel) <= limit
    # 設定檔名稱很長也不會撐寬（第二輪外部檢查）
    long_name = "一個名稱非常非常非常非常長的雜訊設定檔"
    panel.profiles.addItem(long_name)
    assert min_width(panel) <= limit
    assert panel.profiles.toolTip() == long_name
    # 水平捲軸是關閉的：除了最小寬度，實際排版也不能超出可視區或裁掉動作按鈕。
    scroll = panel.findChild(QScrollArea)
    card = scroll.widget()
    assert card.width() <= scroll.viewport().width()
    assert panel.profiles.width() == card.body.contentsRect().width()
    for button in card.findChildren(QPushButton):
        if button.objectName().startswith("NoiseProfile"):
            assert card.contentsRect().contains(button.geometry())
            assert button.width() >= button.sizeHint().width()
            assert button.y() > panel.profiles.geometry().bottom()


def test_profile_actions_use_the_selected_name(gui) -> None:
    from qcs.gui.panels.noise_panel import save_profile

    panel = noise_panel(gui)
    gui.ctx.settings.set("sim.p1", 0.04)
    first = save_profile(gui.ctx, name="A")
    gui.ctx.settings.set("sim.p1", 0.09)
    second = save_profile(gui.ctx, name="B")
    assert first and second
    panel.profiles.setCurrentText("A")
    panel.load_button.click()
    assert gui.ctx.settings.get("sim.p1") == 0.04
    panel.profiles.setCurrentText("B")
    assert panel.profiles.toolTip() == "B"
    panel.delete_profile_button.click()
    assert first.exists() and not second.exists()
    assert panel.profiles.currentText() == panel.profiles.toolTip() == "A"


def test_quick_settings_are_four_aligned_columns(gui) -> None:
    panel = noise_panel(gui)
    grid = panel.quick_grid
    assert grid.columnCount() == 4 and grid.rowCount() == 3
    for row, key in enumerate(("p1", "p2", "readout")):
        symbol = grid.itemAtPosition(row, 0).widget()
        assert symbol.accessibleName() == gui.ctx.tr(f"noise.quick.symbol.{key}")
        describe = grid.itemAtPosition(row, 1).widget()
        assert describe.text() == gui.ctx.tr(f"noise.quick.desc.{key}")
        assert describe.property("qcsRole") == "muted"
        # 放不下時只有說明欄換行（大字級、英文），符號、數值、滑桿不動
        assert describe.wordWrap()
        assert grid.itemAtPosition(row, 2).widget() is panel.quick_spins[key]
        assert grid.itemAtPosition(row, 3).widget() is panel.quick_sliders[key]
    # 數值欄上下對齊、滑桿吃剩下的寬度
    lefts = {spin.geometry().left() for spin in panel.quick_spins.values()}
    assert len(lefts) == 1
    assert grid.columnStretch(3) == 1
    # 沒有表單標籤可以念了：數值和滑桿自己帶完整的名稱
    assert panel.quick_spins["p1"].accessibleName() == gui.ctx.tr("experiment.p1")
    assert panel.quick_sliders["readout"].accessibleName() == gui.ctx.tr("experiment.e")


def test_move_buttons_show_arrows_and_still_say_what_they_do(gui) -> None:
    panel = noise_panel(gui)
    for key in ("up", "down"):
        button = panel.btn[key]
        assert button.text() in ("↑", "↓")
        assert button.property("qcsRole") == "icon"
        assert button.toolTip() == gui.ctx.tr(f"noise.rule.{key}")
        assert button.accessibleName() == gui.ctx.tr(f"noise.rule.{key}")
        # 左右內距較小：比有文字的按鈕窄
        assert button.sizeHint().width() < panel.btn["add"].sizeHint().width()
    assert panel.btn["add"].text() == gui.ctx.tr("noise.rule.add")


def test_symbols_draw_subscripts_with_the_interface_font(gui) -> None:
    """介面字型沒有下標數字「₁」，系統借別的字型畫，和 p 之間會空一格：符號改用 <sub>。"""
    from PySide6.QtCore import Qt

    panel = noise_panel(gui)
    p1 = panel.quick_grid.itemAtPosition(0, 0).widget()
    assert p1.textFormat() == Qt.TextFormat.RichText
    assert p1.text() == "p<sub>1</sub>" and "₁" not in p1.text()
    assert panel.quick_grid.itemAtPosition(2, 0).widget().text() == "e"


def test_the_experiment_card_notice_spans_the_whole_row(gui) -> None:
    from PySide6.QtWidgets import QFormLayout

    card = gui.window.docking.docks["experiment.card"].widget()
    _row, role = card._form.getWidgetPosition(card.noise_notice)
    assert role == QFormLayout.ItemRole.SpanningRole
