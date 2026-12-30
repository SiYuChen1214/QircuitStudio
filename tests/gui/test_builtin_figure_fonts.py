"""逐一量測內建主題套在實際數值面板上的數字寬度。"""

import pytest
from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetricsF

from qcs.app.style.themes import BUILTIN_THEMES
from qcs.gui.panels.results import NumbersPanel
from qcs.gui.theme import engine
from qcs.gui.widgets.odometer import OdometerLabel


@pytest.mark.parametrize("theme_id", BUILTIN_THEMES)
def test_builtin_themes_use_lining_tabular_figures(themed, qtbot, qapp, theme_id):
    # 只需要數值面板。保留真的主題變更、QSS 與 Qt 排字，不重畫其餘停靠面板。
    ctx, _theme = themed
    panel = NumbersPanel(ctx)
    qtbot.addWidget(panel)
    panel.show()
    ctx.settings.set("appearance.theme", theme_id)
    qapp.processEvents()
    labels = [*panel.findChildren(OdometerLabel), panel.meta]
    assert len(labels) == len(panel.KEYS) + 1
    installed = {f.casefold() for f in QFontDatabase.families()}
    missing = set()
    for label in labels:
        font = label.font()
        assert font.featureValue(QFont.Tag("lnum")) == 1
        assert font.featureValue(QFont.Tag("tnum")) == 1
        metrics = QFontMetricsF(font, label)
        advances = [metrics.horizontalAdvance(str(digit)) for digit in range(10)]
        requested = font.families()[0] if font.families() else font.family()
        # 缺字型且替代字型不等寬時，只跳過該主題的寬度檢查，其他標籤與主題照測。
        if max(advances) - min(advances) >= 0.1 and requested.casefold() not in installed:
            missing.add(requested)
            continue
        assert max(advances) - min(advances) < 0.1, (
            label.objectName(),
            QFontInfo(font).family(),
            advances,
        )
    if missing:
        pytest.skip(f"未安裝字型 {', '.join(sorted(missing))}，替代字型的數字不等寬")


# 數字不等寬、也沒有 tnum 的字型（某些版本的 DM Sans 就是這樣）
PROPORTIONAL = ("Gabriola", "Elephant", "Ink Free", "Agency FB", "Chiller")


def test_a_ui_font_without_tabular_figures_is_not_used_for_numbers(
    themed, qtbot, qapp, monkeypatch
):
    installed = set(QFontDatabase.families())
    family = next((f for f in PROPORTIONAL if f in installed), None)
    if family is None:
        pytest.skip("這台電腦沒有可以拿來測試的不等寬數字字型")
    original = engine.tokens_from_settings

    def prefer_it(*args, **kwargs):
        return {**original(*args, **kwargs), "font.ui.prefer": family}

    monkeypatch.setattr(engine, "tokens_from_settings", prefer_it)
    ctx, theme = themed
    panel = NumbersPanel(ctx)
    qtbot.addWidget(panel)
    panel.show()
    ctx.settings.set("appearance.theme", "tide-light")
    qapp.processEvents()
    assert theme.tokens["font.sans"] == family  # 介面其餘文字照主題用它
    for label in [*panel.findChildren(OdometerLabel), panel.meta]:
        metrics = QFontMetricsF(label.font(), label)
        advances = [metrics.horizontalAdvance(str(digit)) for digit in range(10)]
        assert max(advances) - min(advances) < 0.1, (label.objectName(), advances)
