"""開關（墨滴開關）：圓角的軌道加一顆會滑過去的圓鈕，取代方形的核取方塊。

繼承 QCheckBox、只改畫法：isChecked／setChecked／toggled／鍵盤（空白鍵）／輔助工具都照舊，
所以原本用核取方塊的程式與測試不用改。顏色讀設計權杖；圓鈕用彈簧滑動（動態設定不是「開」就直接到位）。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QSizePolicy, QWidget

from qcs.gui.widgets.anim import SpringValue, tokens_of

TRACK_W, TRACK_H = 38.0, 22.0
KNOB_PAD = 3.0
GAP = 10.0  # 開關與文字的距離


def _mix(a: str, b: str, t: float) -> QColor:
    ca, cb = QColor(a), QColor(b)
    return QColor(
        round(ca.red() + (cb.red() - ca.red()) * t),
        round(ca.green() + (cb.green() - ca.green()) * t),
        round(ca.blue() + (cb.blue() - ca.blue()) * t),
    )


def _luminance(color: QColor) -> float:
    def channel(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return (
        0.2126 * channel(color.red())
        + 0.7152 * channel(color.green())
        + 0.0722 * channel(color.blue())
    )


def _knob_on(t) -> str:
    """開的時候圓鈕的顏色：白色在強調色上看得清楚（對比 ≥ 3，圖形元件的標準）就用白色，否則用強調色上的字色。"""
    accent = QColor(t["color.accent"])
    la = _luminance(accent)
    if (1.05) / (la + 0.05) >= 3.0:
        return "#ffffff"
    return t["color.on-accent"]


class InkSwitch(QCheckBox):
    def __init__(self, text: str = "", ctx: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("InkSwitch")
        self.setProperty("qcsRole", "switch")
        self._ctx = ctx
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._pos = SpringValue(ctx, 1.0 if self.isChecked() else 0.0, response=0.22, parent=self)
        self._pos.changed.connect(lambda _v: self.update())
        self.toggled.connect(lambda on: self._pos.retarget(1.0 if on else 0.0))

    def position(self) -> float:
        """圓鈕目前的位置（0＝關、1＝開，彈簧途中是中間值）。"""
        return self._pos.value

    def setChecked(self, checked: bool) -> None:
        super().setChecked(checked)
        goal = 1.0 if checked else 0.0
        # 面板同步數值時會擋住訊號，收不到 toggled：圓鈕直接到位。正在滑向另一邊的也要改過來，
        # 不然會停在和實際狀態相反的位置
        if not self._pos.running or self._pos.target != goal:
            self._pos.jump(goal)

    # ── 尺寸 ──
    def sizeHint(self) -> QSize:
        text_w = QFontMetrics(self.font()).horizontalAdvance(self.text()) if self.text() else 0
        width = TRACK_W + (GAP + text_w if self.text() else 0)
        return QSize(round(width) + 4, max(round(TRACK_H) + 8, QFontMetrics(self.font()).height()))

    def minimumSizeHint(self) -> QSize:
        return QSize(round(TRACK_W) + 4, round(TRACK_H) + 8)

    def hitButton(self, pos) -> bool:  # 整列（含文字）都可以點
        return self.rect().contains(pos)

    # ── 畫 ──
    def paintEvent(self, _event) -> None:
        t = tokens_of(self._ctx)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        p.setOpacity(1.0 if enabled else 0.45)
        pos = max(0.0, min(1.0, self._pos.value))
        cy = self.height() / 2
        track = QRectF(3.0, cy - TRACK_H / 2, TRACK_W, TRACK_H)
        off_color = QColor(t["color.border-strong"])
        on_color = QColor(t["color.accent"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_mix(off_color.name(), on_color.name(), pos))
        p.drawRoundedRect(track, TRACK_H / 2, TRACK_H / 2)
        # 圓鈕：關的時候是次要文字色，開的時候是強調色上的字色
        radius = TRACK_H / 2 - KNOB_PAD
        left = track.left() + KNOB_PAD + radius
        right = track.right() - KNOB_PAD - radius
        cx = left + (right - left) * pos
        knob = _mix(t["color.text-muted"], _knob_on(t), pos)
        p.setBrush(knob)
        p.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
            ring = QPen(QColor(t["color.accent"]), 2)
            p.setPen(ring)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(track.adjusted(-2, -2, 2, 2), TRACK_H / 2 + 2, TRACK_H / 2 + 2)
        if self.text():
            p.setPen(QColor(t["color.text"]))
            text_rect = QRectF(
                track.right() + GAP, 0, self.width() - track.right() - GAP, self.height()
            )
            p.drawText(
                text_rect,
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                self.text(),
            )
        p.end()
