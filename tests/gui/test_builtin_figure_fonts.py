"""Measure shaped digit advance in the actual result widgets."""

from PySide6.QtGui import QFont, QFontInfo, QFontMetricsF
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
            metrics = QFontMetricsF(font, label)
            advances = [metrics.horizontalAdvance(str(digit)) for digit in range(10)]
            assert max(advances) - min(advances) < 0.1, (theme, QFontInfo(font).family(), advances)
            assert font.featureValue(QFont.Tag("lnum")) == 1
            assert font.featureValue(QFont.Tag("tnum")) == 1
