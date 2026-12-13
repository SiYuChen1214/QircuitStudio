"""「顯示面板」依面板辨識，選單反白色不滲到共用的 QAction。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QMainWindow, QStyleOptionMenuItem

from qcs.gui.builtin import PANELS
from qcs.gui.commands.actions import CommandActions
from qcs.gui.panels.toolbar_panel import ToolbarPanel
from qcs.gui.widgets.ribbon import RibbonButton
from qcs.gui.widgets.ribbon_icons import GLYPHS, glyph_for_command

pytestmark = pytest.mark.gui


def test_every_builtin_panel_has_its_own_glyph() -> None:
    glyphs = [glyph_for_command(f"view.show_panel.{pid}") for pid, *_ in PANELS]
    assert set(glyphs) <= GLYPHS.keys() - {"dot", "panels"}
    assert len(glyphs) == len(set(glyphs))
    assert glyph_for_command("view.show_panel.plugin.unknown") == "panels"


def _ink(icon: QIcon) -> QColor:
    image = icon.pixmap(QSize(24, 24), QIcon.Mode.Active).toImage()
    return max(
        (image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())),
        key=lambda c: c.alpha(),
    )


def test_view_and_analysis_share_actions_but_highlight_only_the_menu(themed, qtbot) -> None:
    ctx, _theme = themed
    window = QMainWindow()
    qtbot.addWidget(window)
    actions = CommandActions(window, ctx).actions
    toolbar = ToolbarPanel(ctx)
    window.setCentralWidget(toolbar)
    toolbar.populate(actions)
    panels = [actions[f"view.show_panel.{pid}"] for pid, *_ in PANELS]
    normal = panels[0].icon().cacheKey()
    highlight = QColor("#1075ca")
    for tab in ("view", "analysis"):
        page = toolbar.ribbon._page_widgets[tab]
        menu = next(
            b.menu()
            for b in page.findChildren(RibbonButton)
            if b.menu() and panels[0] in b.menu().actions()
        )
        assert menu.actions() == panels
        palette = menu.palette()
        palette.setColor(QPalette.ColorRole.HighlightedText, highlight)
        menu.setPalette(palette)
        menu.setActiveAction(panels[0])
        option = QStyleOptionMenuItem()
        menu.initStyleOption(option, panels[0])
        assert _ink(option.icon).name() == highlight.name()
        assert panels[0].icon().cacheKey() == normal
        menu.setActiveAction(panels[1])
        menu.initStyleOption(option, panels[0])
        assert option.icon.cacheKey() == normal
