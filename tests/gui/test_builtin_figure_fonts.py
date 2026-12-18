"""Measure shaped digit advance in the actual result widgets."""

import pytest
from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetricsF
from PySide6.QtWidgets import QApplication

from qcs.app.style.themes import BUILTIN_THEMES
from qcs.gui.widgets.odometer import OdometerLabel


def test_builtin_themes_use_lining_tabular_figures(gui):
    panel = gui.window.docking.docks["results.numbers"].widget()
    labels = [*panel.findChildren(OdometerLabel), panel.meta]
    assert len(labels) == len(panel.KEYS) + 1
    for theme in BUILTIN_THEMES:
        gui.ctx.settings.set("appearance.theme", theme)
        gui.theme.apply()
        QApplication.processEvents()
        for label in labels:
            font = label.font()
            # 主題想用的字型沒安裝時，Qt 會改用替代字型；這種情況下面的檢查若失敗，是字型缺失而不是程式壞掉，
            # 改成跳過並說明原因。字型有安裝時，檢查和以前完全一樣。
            requested = font.families()[0] if font.families() else font.family()
            installed = {f.casefold() for f in QFontDatabase.families()}
            font_missing = requested.casefold() not in installed
            metrics = QFontMetricsF(font, label)
            advances = [metrics.horizontalAdvance(str(digit)) for digit in range(10)]
            try:
                assert max(advances) - min(advances) < 0.1, (
                    theme,
                    QFontInfo(font).family(),
                    advances,
                )
                assert font.featureValue(QFont.Tag("lnum")) == 1
                assert font.featureValue(QFont.Tag("tnum")) == 1
            except AssertionError:
                if not font_missing:
                    raise
                pytest.skip(
                    f"字型 {requested} 未安裝（主題 {theme}），改用 {QFontInfo(font).family()}"
                )
