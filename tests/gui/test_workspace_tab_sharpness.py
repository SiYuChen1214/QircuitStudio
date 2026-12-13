"""工作區過場：不能疊上兩套分頁文字，沒移動的背景也不能重採樣。"""

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

from qcs.gui import motion


def test_partial_repaint_preserves_background_pixels_at_fractional_dpi(qtbot):
    window = QWidget()
    qtbot.addWidget(window)
    window.resize(160, 80)
    background = QPixmap(280, 140)
    background.fill(Qt.GlobalColor.white)
    with QPainter(background) as painter:
        for x in range(32, 184, 3):
            painter.fillRect(x, 18, 1, 23, Qt.GlobalColor.black)
    background.setDevicePixelRatio(1.75)
    layer = motion._TransitionLayer(window, background)
    out = QPixmap(background.size())
    out.setDevicePixelRatio(1.75)
    sample = QRect(24, 14, 171, 32)
    for x in range(4):
        dirty = QRect(x, x, 125, 43)
        out.fill(Qt.GlobalColor.green)
        layer.render(out, dirty.topLeft(), QRegion(dirty))
        assert out.copy(sample).toImage() == background.copy(sample).toImage()


def test_nine_slice_does_not_sample_the_last_ink_pixel_at_fractional_dpi(qapp):
    # 空白欄從實體像素 72 開始，換算後的邏輯切點 41 落在 71.75，正好貼著筆畫。
    pm = QPixmap(224, 112)
    pm.fill(Qt.GlobalColor.white)
    with QPainter(pm) as painter:
        painter.fillRect(40, 12, 32, 13, Qt.GlobalColor.black)
    pm.setDevicePixelRatio(1.75)
    sprite = motion._Sprite(pm, QRect(8, 4, 200, 92))
    out = QPixmap(400, 180)
    out.setDevicePixelRatio(1.75)
    out.fill(Qt.GlobalColor.white)
    with QPainter(out) as painter:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        sprite.paint(painter)
    assert out.copy(14, 7, 100, 40).toImage() == pm.copy(0, 0, 100, 40).toImage()


def test_tabs_stay_with_frame_then_replace_instead_of_crossfading(qtbot, monkeypatch):
    """模擬含透明分頁列的 QtAds 區域。黑色是舊字，藍色是新字，紅色是新內容。"""

    class Dock(QWidget):
        def dockAreaWidget(self):
            return self.parentWidget()

    window = QWidget()
    qtbot.addWidget(window)
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.resize(320, 200)
    old = QRect(80, 56, 180, 108)
    new = QRect(16, 12, 204, 152)
    area = QWidget(window)
    area.setGeometry(new)
    dock = Dock(area)
    dock.setGeometry(0, 24, new.width(), new.height() - 24)
    window.show()

    dpr = window.devicePixelRatioF()

    def make_pixmap(size, color):
        pm = QPixmap(size * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(color)
        return pm

    full = make_pixmap(window.size(), Qt.GlobalColor.white)
    with QPainter(full) as painter:
        painter.fillRect(32 + old.x(), 5 + old.y(), 8, 14, Qt.GlobalColor.black)
    incoming = make_pixmap(new.size(), Qt.GlobalColor.transparent)
    with QPainter(incoming) as painter:
        painter.fillRect(64, 5, 8, 14, Qt.GlobalColor.blue)
        painter.fillRect(0, 24, new.width(), new.height() - 24, Qt.GlobalColor.red)

    layers = []
    monkeypatch.setattr(motion, "profile", lambda _: motion.Profile(True, False, 1.0, 0.3))
    monkeypatch.setattr(motion, "grab_clear", lambda _: incoming)
    monkeypatch.setattr(motion, "base_color", lambda *_: QColor("white"))
    monkeypatch.setattr(motion._TransitionLayer, "play", lambda self: layers.append(self))
    motion._run_panels(
        window,
        None,
        {"test": dock},
        full,
        {"test": old},
        {"test": (24, None)},
        QWidget(window),
        0,
        QColor("white"),
        last={"test": new},
    )
    layer = layers[0]
    frame, content = layer.sprites
    content.rect = new
    content.opacity = 0.5

    def pixel(image, rect, x, y):
        return image.pixelColor(round((x + rect.x()) * dpr), round((y + rect.y()) * dpr))

    try:
        frame.rect = new.adjusted(7, 6, 0, 0)
        mid = layer.grab().toImage()
        assert pixel(mid, frame.rect, 36, 12) == QColor("black")
        assert pixel(mid, new, 68, 12) == QColor("white")
        body = pixel(mid, new, 52, 58)
        assert body.red() == 255 and 100 < body.blue() < 160  # 內容仍照原速度淡入

        frame.rect = new
        aligned = layer.grab().toImage()
        assert pixel(aligned, new, 36, 12) == QColor("white")  # 新列透明處不能透出舊字
        assert pixel(aligned, new, 68, 12) == QColor("blue")
    finally:
        layer.finish()
