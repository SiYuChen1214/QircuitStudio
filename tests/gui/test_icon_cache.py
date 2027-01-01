"""在兩個主題間來回切換時，功能區圖示不整批重畫（issue #73）。"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from qcs.gui.widgets import ribbon_icons


def test_switching_back_to_a_theme_reuses_its_icons(gui) -> None:
    def use(theme: str) -> None:
        gui.ctx.settings.set("appearance.theme", theme)
        for mode in ("ui.mode.beginner", "ui.mode.research"):
            assert gui.ctx.run_command(mode)
            QApplication.processEvents()

    ribbon_icons._drawn.cache_clear()
    for theme in ("studio-dark", "studio-light"):
        use(theme)
    drawn = ribbon_icons._drawn.cache_info().misses
    assert drawn > 0
    for theme in ("studio-dark", "studio-light"):
        use(theme)
    assert ribbon_icons._drawn.cache_info().misses == drawn
