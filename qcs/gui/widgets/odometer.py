"""滾輪顯示：數字改變時，變了的那幾位像里程表一樣往上（變大）或往下（變小）滾過去。

用在「數值」頁的統計卡（保真度、⟨ZZ⟩、⟨XX⟩、奇同位機率）：重新執行之後，使用者看得到哪個數字變了、
往哪邊變，而不是整張卡突然換掉。

繼承 QLabel：text()／setText()、樣式表（字體、顏色）都照舊，原本讀 `label.text()` 的程式與測試不用改。
動畫只在動態設定「開」時做，而且只有「前後都是數字、位數對得上」的那幾位會滾；
其他（小數點、正負號、百分號、「—」）直接換。滾動期間才有計時器，滾完就停。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import QLabel, QWidget

from qcs.gui.widgets.anim import SpringValue, animation_allowed


def apply_figure_features(widget: QWidget) -> None:
    """數字用等高（lnum）、等寬（tnum）：等同網頁的 font-variant-numeric: lining-nums tabular-nums。

    QSS 沒有這個屬性，只能在 QFont 上設 OpenType 特性；字型本身沒有這些特性時等於沒設，不會出錯。"""
    font = widget.font()
    font.setFeature(QFont.Tag("lnum"), 1)
    font.setFeature(QFont.Tag("tnum"), 1)
    widget.setFont(font)


def _rolling_columns(old: str, new: str) -> list[tuple[int, int]]:
    """靠右對齊比較，回傳「要滾動的位置」：[(新字串裡的索引, 方向 +1／−1)]。
    只有前後同一位都是數字、而且不一樣的才滾。"""
    out: list[tuple[int, int]] = []
    if len(old) != len(new):
        return out  # 位數不同（例如 99.9% → 100.0%）整個直接換，免得對錯位
    for i, (a, b) in enumerate(zip(old, new, strict=True)):
        if a != b and a.isdigit() and b.isdigit():
            out.append((i, 1 if int(b) > int(a) else -1))
    return out


class OdometerLabel(QLabel):
    def __init__(self, text: str = "", ctx: Any = None, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._ctx = ctx
        self._old = text
        self._columns: list[tuple[int, int]] = []
        self._roll = SpringValue(ctx, 1.0, response=0.32, parent=self)
        self._roll.changed.connect(self._on_roll)
        apply_figure_features(self)

    def rolling(self) -> bool:
        return bool(self._columns) and self._roll.running

    def roll_columns(self) -> list[tuple[int, int]]:
        return list(self._columns)

    def setText(self, text: str) -> None:
        old = self.text()
        super().setText(text)
        if text == old or not animation_allowed(self._ctx) or not self.isVisible():
            self._columns = []
            self._roll.jump(1.0)
            return
        columns = _rolling_columns(old, text)
        if not columns:
            self._columns = []
            self._roll.jump(1.0)
            return
        self._old, self._columns = old, columns
        self._roll.jump(0.0)
        self._roll.retarget(1.0)

    def _on_roll(self, value: float) -> None:
        if value >= 0.999:
            self._columns = []
        self.update()

    def paintEvent(self, event) -> None:
        if not self._columns:
            super().paintEvent(event)
            return
        # 滾動中：自己畫每個字。沒滾的字照原位；滾的那幾位，舊的往外滑、新的從另一邊滑進來（裁在該位的格子裡）
        text = self.text()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(self.font())
        p.setPen(self.palette().color(self.foregroundRole()))
        metrics = p.fontMetrics()
        total = metrics.horizontalAdvance(text)
        flags = int(self.alignment())
        if flags & int(Qt.AlignmentFlag.AlignRight):
            x = self.width() - total
        elif flags & int(Qt.AlignmentFlag.AlignHCenter):
            x = (self.width() - total) / 2
        else:
            x = 0.0
        top = (self.height() - metrics.height()) / 2
        roll = {i: d for i, d in self._columns}
        t = max(0.0, min(1.0, self._roll.value))
        for i, ch in enumerate(text):
            adv = metrics.horizontalAdvance(ch)
            cell = QRectF(x, top, adv, metrics.height())
            if i in roll:
                direction = roll[i]
                p.save()
                p.setClipRect(cell)
                shift = metrics.height() * (1.0 - t)
                # 變大：新的從下面升上來、舊的往上走；變小相反
                p.drawText(
                    cell.translated(0, direction * shift), int(Qt.AlignmentFlag.AlignCenter), ch
                )
                old_ch = self._old[i]
                p.setOpacity(max(0.0, 1.0 - t))
                p.drawText(
                    cell.translated(0, -direction * metrics.height() * t),
                    int(Qt.AlignmentFlag.AlignCenter),
                    old_ch,
                )
                p.restore()
            else:
                p.drawText(cell, int(Qt.AlignmentFlag.AlignCenter), ch)
            x += adv
        p.end()
