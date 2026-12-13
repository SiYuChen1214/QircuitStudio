"""轉場黑底：拍面板快照時，沒畫到的地方要是透明的，不能是黑的（實測：分析切到電路出現黑色方塊）。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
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
    assert ws.switch("builtin.analysis")
    # 等上一段完全退場；中途改選會沿用當前畫面，並不是只有底色的正常轉場。
    qtbot.waitUntil(lambda: not motion._transition_active(gui.window), timeout=7000)
    motion._TransitionLayer.__init__ = spy
    try:
        assert ws.switch("builtin.edit")
        qtbot.waitUntil(lambda: bool(captured), timeout=5000)
        qtbot.waitUntil(lambda: not motion._transition_active(gui.window), timeout=7000)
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


def test_interrupted_switch_keeps_the_visible_frame_without_black_panels(gui, qtbot, monkeypatch):
    """分析還在播放就切電路：沿用當前可見畫面，不能換成黑底或跳到上一個終點。"""
    from qcs.gui import motion

    gui.ctx.settings.set("appearance.motion", "on")
    window = gui.window
    window.resize(1360, 820)
    window.show()

    def playing():
        return any(layer.isVisible() for layer in window.findChildren(motion._TransitionLayer))

    assert window.workspaces.switch("builtin.analysis")
    qtbot.waitUntil(playing, timeout=7000)
    visible_frames = []
    grab = motion.grab_window

    def capture(window, ctx):
        pixmap = grab(window, ctx)
        if playing():
            visible_frames.append(pixmap.toImage())
        return pixmap

    monkeypatch.setattr(motion, "grab_window", capture)
    assert window.workspaces.switch("builtin.edit")
    assert window.findChild(motion._WorkspaceCover).interrupted
    assert len(visible_frames) == 1
    qtbot.waitUntil(playing, timeout=7000)
    (layer,) = (item for item in window.findChildren(motion._TransitionLayer) if item.isVisible())
    assert layer.background.toImage() == visible_frames[0]
    (incoming,) = layer.sprites
    assert incoming.kind == "new" and incoming.rect == window.rect()
    image = visible_frames[0]
    for pid in ("gates.palette", "gate.inspector"):
        area = window.docking.docks[pid].dockAreaWidget()
        center = area.mapTo(window, area.rect().center())
        color = image.pixelColor(
            round(center.x() * image.devicePixelRatio()),
            round(center.y() * image.devicePixelRatio()),
        )
        assert color.alpha() == 255 and color.name() != "#000000", (pid, color.name())
    qtbot.waitUntil(lambda: not motion._transition_active(window), timeout=7000)
    assert window.workspaces.current == "builtin.edit"


def test_workspace_animation_preserves_the_real_canvas_corners(gui, qtbot, monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QGraphicsView

    from qcs.gui import motion

    gui.ctx.settings.set("appearance.radius_mode", "manual")
    gui.ctx.settings.set("appearance.radius", 24)
    gui.ctx.settings.set("appearance.motion", "on")
    gui.window.resize(1450, 820)
    gui.window.show()
    assert gui.window.workspaces.switch("builtin.edit")
    qtbot.waitUntil(lambda: not motion._transition_active(gui.window), timeout=7000)
    canvas = gui.window.docking.docks["circuit.canvas"]
    area = canvas.dockAreaWidget()
    viewport = canvas.findChild(QGraphicsView, "CircuitView").viewport()
    inner = viewport.rect().translated(viewport.mapTo(area, QPoint()))
    expected = QImage()  # updated from the old card's real pixels below
    captured = []

    old_blank = motion.blank_card

    def capture(pixmap, tab_height, **kwargs):
        nonlocal expected
        result = old_blank(pixmap, tab_height, **kwargs)
        if pixmap.deviceIndependentSize().toSize() == former_size:
            expected = pixmap.toImage()
            captured.append(result.toImage())
        return result

    former_size = area.size()
    monkeypatch.setattr(motion, "blank_card", capture)
    assert gui.window.workspaces.switch("builtin.analysis")
    qtbot.waitUntil(lambda: bool(captured), timeout=7000)

    dpr = expected.devicePixelRatio()
    for x in (inner.left() + 2, inner.right() - 2):
        for y in (inner.top() + 2, inner.bottom() - 2):
            px, py = round(x * dpr), round(y * dpr)
            assert expected.pixelColor(px, py) == captured[0].pixelColor(px, py)
    assert (
        captured[0]
        .pixelColor(round(inner.center().x() * dpr), round(inner.center().y() * dpr))
        .name()
        == gui.theme.tokens["color.card"]
    )
    qtbot.waitUntil(lambda: not motion._transition_active(gui.window), timeout=7000)
