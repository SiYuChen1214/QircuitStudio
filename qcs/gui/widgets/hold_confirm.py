"""長按確認：不可復原或有代價的動作，要「按住」一段時間才會執行，放開就取消。

比「確定／取消」對話框好的地方：手滑點兩下不會誤觸，而且按住的過程有看得見的填滿（進度），
放開就退回去。用在 IBM 真機送出（會用掉 QPU 時間）、刪除範本／工作區／雜訊設定檔（不能復原）。

鍵盤也能用：把焦點放在按鈕上，按住空白鍵或 Enter 同樣算「按住」。
動態設定：開＝放開時填滿用彈簧退回去；減少／關＝直接清空。要「按住」這個行為本身不變。
`hold_ms` 是按住的時間；填滿是即時的（已經按了多久／需要多久），不靠動畫。
"""

from __future__ import annotations

import time
from typing import Any

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from qcs.gui.metrics import HOLD_CONFIRM_BODY_MIN_WIDTH, HOLD_CONFIRM_MIN_HEIGHT, space
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets.anim import SpringValue, tokens_of

HOLD_MS = 900
TICK_MS = 16


class HoldToConfirmButton(QPushButton):
    """按住 hold_ms 毫秒才送出 `confirmed`。"""

    confirmed = Signal()

    def __init__(
        self,
        text: str,
        ctx: Any = None,
        *,
        hold_ms: int = HOLD_MS,
        danger: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self.setObjectName("HoldToConfirm")
        self.setProperty("qcsRole", "hold-confirm")
        self._ctx = ctx
        self.hold_ms = hold_ms
        self._danger = danger
        self._held_since: float | None = None
        self._fill = SpringValue(ctx, 0.0, response=0.18, parent=self)
        self._fill.changed.connect(lambda _v: self.update())
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self.setMinimumHeight(HOLD_CONFIRM_MIN_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    # ── 狀態 ──
    def fill(self) -> float:
        """目前畫出來的填滿程度（0～1）。"""
        return self._fill.value

    def holding(self) -> bool:
        return self._held_since is not None

    def _elapsed_fraction(self) -> float:
        if self._held_since is None:
            return 0.0
        return min(1.0, (time.monotonic() - self._held_since) * 1000.0 / max(self.hold_ms, 1))

    def begin_hold(self) -> None:
        if self._held_since is not None:
            return
        self._held_since = time.monotonic()
        self._timer.start()

    def end_hold(self) -> None:
        """放開（或離開按鈕）：還沒填滿就取消，填滿的樣子退回去。"""
        if self._held_since is None:
            return
        self._held_since = None
        self._timer.stop()
        self._fill.retarget(0.0)  # 動態「開」用彈簧退回去，其他直接清空

    def _tick(self) -> None:
        fraction = self._elapsed_fraction()
        self._fill.jump(fraction)  # 填滿跟著實際按住的時間走（不是動畫）
        if fraction >= 1.0:
            self._held_since = None
            self._timer.stop()
            self.confirmed.emit()

    # ── 滑鼠與鍵盤 ──
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.begin_hold()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.end_hold()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        self.end_hold()  # 按住時滑鼠移出按鈕也取消
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.begin_hold()
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not event.isAutoRepeat():
                self.end_hold()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        self.end_hold()
        super().focusOutEvent(event)

    def hideEvent(self, event) -> None:
        self.end_hold()
        super().hideEvent(event)

    # ── 畫 ──
    def sizeHint(self) -> QSize:
        width = QFontMetrics(self.font()).horizontalAdvance(self.text()) + 40
        return QSize(max(width, 160), 40)

    def paintEvent(self, _event) -> None:
        t = tokens_of(self._ctx)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = min(float(t["radius.md"]), rect.height() / 2)
        base = QColor(t["color.error" if self._danger else "color.accent"])
        p.setPen(QPen(base, 1.5))
        p.setBrush(QColor(t["color.card"]))
        p.drawRoundedRect(rect, radius, radius)
        fraction = max(0.0, min(1.0, self._fill.value))
        if fraction > 0:  # 從左到右填滿（整個形狀裁成圓角）
            from PySide6.QtGui import QPainterPath

            clip = QPainterPath()
            clip.addRoundedRect(rect, radius, radius)
            p.save()
            p.setClipPath(clip)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(base)
            p.drawRect(QRectF(rect.left(), rect.top(), rect.width() * fraction, rect.height()))
            p.restore()
        # 文字：被填滿的那一段用反白色，其餘用一般文字色（兩段各畫一次、各自裁切）
        text_rect = self.rect()
        flag = int(Qt.AlignmentFlag.AlignCenter)
        p.setPen(QColor(t["color.text"]))
        p.drawText(text_rect, flag, self.text())
        if fraction > 0:
            p.save()
            p.setClipRect(QRectF(0, 0, rect.width() * fraction + 0.5, self.height()))
            p.setPen(QColor(t["color.on-error" if self._danger else "color.on-accent"]))
            p.drawText(text_rect, flag, self.text())
            p.restore()
        if self.hasFocus():
            p.setPen(QPen(QColor(t["color.accent"]), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)
        p.end()


class HoldConfirmDialog(MotionDialog):
    """說明＋長按按鈕＋取消。按住到滿就 accept()。"""

    def __init__(
        self,
        ctx: Any,
        title: str,
        text: str,
        action: str,
        *,
        cancel: str,
        hint: str,
        danger: bool = True,
        hold_ms: int = HOLD_MS,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("HoldConfirmDialog")
        self.setWindowTitle(title)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setSpacing(space(None, 3))
        self.body = QLabel(text)
        self.body.setObjectName("HoldConfirmText")
        self.body.setWordWrap(True)
        self.body.setMinimumWidth(HOLD_CONFIRM_BODY_MIN_WIDTH)
        layout.addWidget(self.body)  # 說明（例如 Open Plan 的 QPU 時間有限）一直看得到
        self.hold = HoldToConfirmButton(action, ctx, hold_ms=hold_ms, danger=danger)
        self.hold.confirmed.connect(self.accept)
        layout.addWidget(self.hold)
        self.hint = QLabel(hint)
        self.hint.setObjectName("HoldConfirmHint")
        self.hint.setProperty("qcsRole", "muted")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_button = QPushButton(cancel)
        self.cancel_button.setObjectName("HoldConfirmCancel")
        self.cancel_button.clicked.connect(self.reject)
        row.addWidget(self.cancel_button)
        layout.addLayout(row)
        self.cancel_button.setDefault(True)  # Esc／Enter 預設是取消，不是確認
        self.hold.setFocusPolicy(Qt.FocusPolicy.StrongFocus)


def _run_dialog(dialog: QDialog) -> bool:
    """顯示對話框直到關閉。獨立成一個函式，測試才有地方換掉（測試沒有人可以按住按鈕）。"""
    return dialog.exec() == QDialog.DialogCode.Accepted


def confirm_hold(
    ctx: Any,
    parent: QWidget | None,
    title: str,
    text: str,
    action: str,
    *,
    danger: bool = True,
    hold_ms: int = HOLD_MS,
) -> bool:
    """跳出長按確認。回傳 True＝使用者按住到滿，False＝取消。"""
    app = QApplication.instance()
    assert app is not None
    dialog = HoldConfirmDialog(
        ctx,
        title,
        text,
        action,
        cancel=ctx.tr("hold.cancel"),
        hint=ctx.tr("hold.hint", seconds=f"{hold_ms / 1000:.1f}"),
        danger=danger,
        hold_ms=hold_ms,
        parent=parent,
    )
    try:
        return _run_dialog(dialog)
    finally:
        dialog.deleteLater()
