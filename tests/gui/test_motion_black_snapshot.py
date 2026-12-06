"""轉場黑底：拍面板快照時，沒畫到的地方要是透明的，不能是黑的（實測：分析切到電路出現黑色方塊）。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from qcs.gui.motion import grab_clear

pytestmark = pytest.mark.gui


class OpaqueButPartial(QWidget):
    """像 QtAds 的面板區域：設了不透明繪製，但只畫中間一塊（圓角外面、玻璃底下都沒畫）。"""

    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.resize(120, 80)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(30, 20, 60, 40, QColor("#ff8800"))
        painter.end()


def test_unpainted_pixels_are_transparent_not_black(qtbot) -> None:
    widget = OpaqueButPartial()
    qtbot.addWidget(widget)
    widget.show()
    snapshot = grab_clear(widget).toImage()
    corner = snapshot.pixelColor(2, 2)
    assert corner.alpha() == 0  # 沒畫到的角落：透明
    center = snapshot.pixelColor(60, 40)
    assert center.alpha() == 255 and center.red() == 255  # 畫到的地方照常


def test_it_keeps_the_device_pixel_ratio(qtbot) -> None:
    widget = OpaqueButPartial()
    qtbot.addWidget(widget)
    widget.show()
    snapshot = grab_clear(widget)
    assert snapshot.devicePixelRatio() == pytest.approx(widget.devicePixelRatioF())
    assert round(snapshot.width() / snapshot.devicePixelRatio()) == widget.width()


def test_window_snapshot_uses_the_theme_background_where_nothing_paints(gui, qtbot) -> None:
    from qcs.gui.motion import base_color, grab_window

    window = gui.window
    window.resize(900, 600)
    window.show()
    snapshot = grab_window(window, gui.ctx).toImage()
    assert snapshot.pixelColor(snapshot.width() - 1, snapshot.height() // 2).alpha() == 255
    expected = base_color(window, gui.ctx)
    assert expected.name() == gui.theme.tokens["color.bg"].lower()


def test_fill_regions_paints_the_given_rectangles(qtbot) -> None:
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPixmap

    from qcs.gui.motion import fill_regions

    pixmap = QPixmap(100, 60)
    pixmap.fill(QColor("#000000"))
    fill_regions(pixmap, [QRect(10, 10, 30, 20)], QColor("#336699"))
    image = pixmap.toImage()
    assert image.pixelColor(20, 20).name() == "#336699"
    assert image.pixelColor(80, 50).name() == "#000000"


def test_new_panels_do_not_start_a_transition_over_black(gui, qtbot) -> None:
    """分析切到電路：閘清單與閘屬性（新出現的面板）的位置，過場的背景不能是黑的
    （實測：在真實視窗裡，面板藏起來之後底下是別的元件的黑底，平常被面板蓋住看不到）。"""
    from qcs.gui import motion

    captured: list = []
    original = motion._TransitionLayer.__init__

    def spy(self, window, background):
        captured.append(background.toImage())
        original(self, window, background)

    gui.ctx.settings.set("appearance.motion", "on")
    gui.window.resize(1360, 820)
    gui.window.show()
    ws = gui.window.workspaces
    ws.switch("builtin.analysis")
    qtbot.wait(900)
    motion._TransitionLayer.__init__ = spy
    try:
        ws.switch("builtin.edit")
        qtbot.waitUntil(lambda: bool(captured), timeout=5000)
        qtbot.wait(300)
    finally:
        motion._TransitionLayer.__init__ = original
    expected = motion.base_color(gui.window, gui.ctx)
    image = captured[0]
    for pid in ("gates.palette", "gate.inspector"):
        area = gui.window.docking.docks[pid].dockAreaWidget()
        center = area.mapTo(gui.window, area.rect().center())
        color = image.pixelColor(
            round(center.x() * image.devicePixelRatio()),
            round(center.y() * image.devicePixelRatio()),
        )
        assert color.name() == expected.name(), (pid, color.name())
