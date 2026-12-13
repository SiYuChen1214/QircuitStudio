"""蘋果形式的滑桿：細的軌道、藍色的膠囊形大圓鈕（有柔和的陰影）、按下去圓鈕立刻放大。

程式裡所有「可以拉動的條」（刻度滑桿、逐步檢視的步驟條、外觀設定的圓角滑桿、色相軌道的圓點）
共用這一套畫法，看起來、按起來都一致。依 apple-design 的原則：
- 回應：按下去的那一瞬間圓鈕就放大（回饋在 pointer-down，不是放開才有）；
- 直接操作：點軌道上任何位置，圓鈕就到那裡，拖動時 1:1 跟著滑鼠；
- 軌道細（4 px）、圓鈕是膠囊形（26×18 px）：細的軌道不搶畫面，圓鈕仍然好抓；
- 軌道不畫刻度圓點；拖到刻度上吸住時，圓鈕輕輕「彈」一下，取代手機上的觸覺回饋；
- 彈簧：放大／縮小用臨界阻尼的彈簧，可以隨時被打斷；動態設定不是「開」時直接到位
  （按下去仍然有放大的樣子，只是沒有過渡）。

圓鈕藍色與光暈用獨立權杖；停用時及色相軌道的圓鈕保留中性的白色。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QSlider, QWidget

from qcs.gui.widgets.anim import SpringValue, tokens_of

TRACK_H = 4.0  # 軌道的粗細
THUMB_R = 9.0  # 膠囊圓鈕的半高（高 18）
THUMB_W = 26.0  # 膠囊圓鈕的寬
PRESS_GROW = 0.14  # 按下去圓鈕放大的比例
KICK_GROW = 0.10  # 吸到刻度時，圓鈕「彈」的比例
MARK_GAP_MIN = 7.0  # 刻度圓點之間至少這麼寬，太密就只畫主要的
THUMB_COLOR = "#ffffff"
DISABLED_OPACITY = 0.45  # 停用時整支滑桿（軌道、填滿、圓鈕）的不透明度


def paint_thumb(
    p: QPainter,
    center: QPointF,
    scale: float,
    tokens,
    *,
    fill: QColor | None = None,
    angle: float = 0.0,
    blue: bool = False,
) -> None:
    """膠囊圓鈕：邊緣一圈極細的線，底下兩層柔和的陰影。
    fill＝中間要填的顏色（色相軌道用）；angle＝膠囊的長軸轉幾度（色相軌道讓它順著環的切線）。"""
    half_w, half_h = THUMB_W / 2 * scale, THUMB_R * scale
    p.save()
    p.translate(center)
    p.rotate(angle)

    def capsule(grow: float, dy: float = 0.0) -> QRectF:
        return QRectF(-half_w - grow, -half_h - grow + dy, 2 * (half_w + grow), 2 * (half_h + grow))

    for grow, dy, alpha in ((1.5, 2.0, 26), (0.6, 0.8, 50)):  # 外層擴散、內層貼近
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, alpha))
        box = capsule(grow, dy)
        p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
    if blue:
        for extra, alpha in ((3.0, 35), (1.7, 80)):
            halo = QColor(tokens["slider.thumb-glow"])
            halo.setAlpha(alpha)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(halo)
            box = capsule(extra)
            p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
    rim = QColor(tokens["color.border-strong"])
    rim.setAlpha(140)
    p.setPen(QPen(rim, 0.6))
    p.setBrush(QColor(tokens["slider.thumb"] if blue else THUMB_COLOR))
    box = capsule(0.0)
    p.drawRoundedRect(box, half_h, half_h)
    if fill is not None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        inset = 4.0 * scale
        inner = box.adjusted(inset, inset, -inset, -inset)
        p.drawRoundedRect(inner, inner.height() / 2, inner.height() / 2)
    p.restore()


class AppleSlider(QSlider):
    """水平滑桿，蘋果的畫法。也可以直接用（整數範圍）；刻度滑桿與步驟條繼承它。"""

    def __init__(self, ctx: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setProperty("qcsRole", "apple-slider")
        self._ctx = ctx
        self._pressed = False
        self._press = SpringValue(ctx, 0.0, response=0.12, parent=self)
        self._kick = SpringValue(ctx, 0.0, response=0.22, parent=self)
        self._press.changed.connect(lambda _v: self.update())
        self._kick.changed.connect(lambda _v: self.update())
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(int(THUMB_R * 2 + 8))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # ── 按下的樣子 ──
    def is_pressed(self) -> bool:
        return self._pressed

    def thumb_scale(self) -> float:
        """圓鈕現在的大小（1＝平常；按下去會放大，吸到刻度會彈一下）。"""
        return 1.0 + PRESS_GROW * self._press.value + KICK_GROW * self._kick.value

    def _set_pressed(self, pressed: bool) -> None:
        if pressed == self._pressed:
            return
        self._pressed = pressed
        self._press.retarget(1.0 if pressed else 0.0)

    def kick(self) -> None:
        """圓鈕輕輕彈一下（吸到刻度、到頭的時候）。"""
        self._kick.jump(1.0)
        self._kick.retarget(0.0)

    # ── 子類別可以覆寫 ──
    def display_fraction(self) -> float:
        """圓鈕畫在軌道的哪個位置（0～1）。"""
        span = self.maximum() - self.minimum()
        return (self.value() - self.minimum()) / span if span else 0.0

    def mark_fractions(self) -> list[tuple[float, bool]]:
        """軌道上的刻度圓點：[(位置 0～1, 是不是主要刻度)]。"""
        return []

    def fill_color(self, tokens) -> QColor:
        """軌道填滿那一段的顏色。停用時不用強調色（和停用的按鈕一樣，強調色只給能操作的東西），
        改用文字色：整支滑桿已經淡到 45%，填滿的那段看起來是灰的，仍分得出拉到哪裡
        （內建主題照實際畫法算，和軌道的對比在 2.4～3.8）。不用 color.text-disabled：
        它再乘上 45% 就太淡，和軌道幾乎分不出來。"""
        return QColor(tokens["color.accent" if self.isEnabled() else "color.text"])

    # ── 幾何 ──
    def track_span(self) -> tuple[float, float]:
        return THUMB_W / 2 + 2, self.width() - THUMB_W / 2 - 2

    def x_of_fraction(self, fraction: float) -> float:
        left, right = self.track_span()
        return left + (right - left) * max(0.0, min(1.0, fraction))

    def value_at(self, x: float) -> int:
        left, right = self.track_span()
        fraction = max(0.0, min(1.0, (x - left) / max(right - left, 1.0)))
        return self.minimum() + round(fraction * (self.maximum() - self.minimum()))

    # ── 滑鼠：按下去就回饋，點哪裡到哪裡，拖動 1:1 ──
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self.isEnabled():
            super().mousePressEvent(event)
            return
        self._set_pressed(True)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.setValue(self.value_at(event.position().x()))
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._pressed:
            self.setValue(self.value_at(event.position().x()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._pressed and event.button() == Qt.MouseButton.LeftButton:
            self._set_pressed(False)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        self._set_pressed(False)
        super().focusOutEvent(event)

    # ── 畫 ──
    def paintEvent(self, _event) -> None:
        t = tokens_of(self._ctx)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(1.0 if self.isEnabled() else DISABLED_OPACITY)
        cy = self.height() / 2
        left, right = self.track_span()
        head = self.x_of_fraction(self.display_fraction())
        # 軌道（底）與填滿的部分
        base = QColor(t["color.border-strong"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(base)
        p.drawRoundedRect(QRectF(left - 2, cy - TRACK_H / 2, right - left + 4, TRACK_H), 2, 2)
        p.setBrush(self.fill_color(t))
        p.drawRoundedRect(
            QRectF(left - 2, cy - TRACK_H / 2, max(0.0, head - left + 2), TRACK_H), 2, 2
        )
        # 圓鈕
        paint_thumb(p, QPointF(head, cy), self.thumb_scale(), t, blue=self.isEnabled())
        if self.hasFocus() and not self._pressed:
            ring = QColor(t["color.focus-ring"])
            p.setPen(QPen(ring, 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            ring_box = QRectF(
                head - THUMB_W / 2 - 3.5, cy - THUMB_R - 3.5, THUMB_W + 7, THUMB_R * 2 + 7
            )
            p.drawRoundedRect(ring_box, ring_box.height() / 2, ring_box.height() / 2)
        p.end()
