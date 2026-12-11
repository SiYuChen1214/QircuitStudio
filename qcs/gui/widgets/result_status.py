"""結果狀態列：顯示在結果圖表「上方」，告訴使用者眼前的圖表是不是對得上目前的電路與設定。

三種狀態（狀態判斷在 AppContext.result_state()，依「電路＋模擬設定」的雜湊，不依修改次數）：
- 有效：綠色勾勾；
- 過期：橘色警告＋「重新執行」按鈕（過期時圖表另外降低透明度）；
- 執行中：轉圈動畫。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QWidget

from qcs.app.context import AppContext
from qcs.gui.metrics import space
from qcs.gui.widgets.anim import SpringValue, animation_allowed

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
STALE_OPACITY = (
    0.6  # 要明顯看得出是舊的，但座標、刻度、數值、圖例還讀得到；右上角另有「上次執行結果」標籤
)


ARRIVE_OPACITY = 0.55  # 新結果剛算完時，圖表從這個透明度浮上來


def set_stale_opacity(
    widget: QWidget, stale: bool, ctx: AppContext | None = None, *, arrived: bool = False
) -> None:
    """過期時把圖表稍微壓淡（約 72%），仍看得清楚，但和有效的結果有差別。

    給了 ctx 而且動態設定是「開」：過期→有效、有效→過期都用彈簧慢慢變；
    arrived=True（模擬剛跑完、新結果來了）：圖表從比較淡的樣子浮上來，不是整張突然換掉。
    其他情況照舊：直接設定。"""
    target = STALE_OPACITY if stale else 1.0
    effect = widget.graphicsEffect()
    if ctx is None or not animation_allowed(ctx):
        widget.__dict__.pop("_qcs_fade", None)
        if not stale:
            if effect is not None:
                widget.setGraphicsEffect(None)
            return
        if not isinstance(effect, QGraphicsOpacityEffect):
            effect = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(effect)
        effect.setOpacity(STALE_OPACITY)
        return
    if not isinstance(effect, QGraphicsOpacityEffect):
        if target >= 1.0 and not arrived:
            return  # 本來就是完整的樣子，沒有東西要變
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(1.0)
        widget.setGraphicsEffect(effect)
    fade = widget.__dict__.get("_qcs_fade")
    if fade is None:
        fade = SpringValue(ctx, effect.opacity(), response=0.25, parent=widget)
        widget.__dict__["_qcs_fade"] = fade

        def apply(value: float) -> None:
            current = widget.graphicsEffect()
            if not isinstance(current, QGraphicsOpacityEffect):
                return
            if value >= 0.999 and fade.target >= 1.0:
                widget.setGraphicsEffect(None)  # 回到完整的樣子：拿掉效果（不留在繪製流程裡）
                return
            current.setOpacity(max(0.0, min(1.0, value)))

        fade.changed.connect(apply)
    if arrived and target >= 1.0:
        fade.jump(ARRIVE_OPACITY)  # 新結果：從淡的浮上來
    elif abs(fade.value - effect.opacity()) > 1e-3:
        fade.jump(effect.opacity())
    fade.retarget(target)


class StaleBadge(QLabel):
    """過期的圖表右上角的小標籤（「上次執行結果」）：圖本身被壓淡之後，標籤留在圖「裡面」，
    使用者看圖的時候就知道這不是目前電路的結果，不必只靠上方的狀態列。

    它是圖表區「旁邊」的子元件（不是圖表區的子元件），所以不會跟著被壓淡；用事件過濾器跟著圖表區的位置。"""

    def __init__(self, target: QWidget, ctx: AppContext) -> None:
        super().__init__(ctx.tr("results.stale_badge"), target.parentWidget())
        self.setObjectName("StaleBadge")
        self.setProperty("qcsRole", "warning")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._target = target
        target.installEventFilter(self)
        self.hide()

    def set_stale(self, stale: bool) -> None:
        self.setVisible(stale)
        if stale:
            self._place()
            self.raise_()

    def _place(self) -> None:
        self.adjustSize()
        geo = self._target.geometry()
        # 右下角：右上角是標題旁的摘要（總變差距離），不能蓋住
        self.move(geo.right() - self.width() - 8, geo.bottom() - self.height() - 6)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        moved = event.type() in (QEvent.Type.Resize, QEvent.Type.Move)
        if obj is self._target and moved and self.isVisible():
            self._place()
        return False


class ResultStatusBar(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("ResultStatusBar")
        self.ctx = ctx
        self.state = "none"
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(space(self.ctx, 2))
        self.icon = QLabel("")
        self.icon.setObjectName("ResultStatusIcon")
        self.text = QLabel("")
        self.text.setObjectName("ResultStatusText")
        self.text.setWordWrap(True)
        self.rerun = QPushButton(ctx.tr("results.state.rerun"))
        self.rerun.setObjectName("ResultRerunButton")
        self.rerun.clicked.connect(lambda: ctx.run_command("sim.run"))
        row.addWidget(self.icon)
        row.addWidget(self.text, 1)
        row.addWidget(self.rerun)
        self._tick = 0
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._spin)
        # 這些東西一變，狀態就可能變
        ctx.results.changed.connect(self.update_state)
        ctx.results.run_state_changed.connect(self.update_state)
        ctx.document.changed.connect(lambda _r: self.update_state())
        ctx.settings.changed.connect(
            lambda k: self.update_state() if k.startswith("sim.") else None
        )
        self.update_state()

    def update_state(self) -> None:
        self.state = self.ctx.result_state()
        tr = self.ctx.tr
        if self.state == "none":
            self._timer.stop()
            self.hide()
            return
        if self.parentWidget() is not None:  # 還沒放進版面就 show 會變成獨立視窗
            self.show()
        role = {"valid": "success", "stale": "warning", "running": "muted"}[self.state]
        self.icon.setProperty("qcsRole", role)
        self.icon.style().unpolish(self.icon)
        self.icon.style().polish(self.icon)
        self.text.setText(tr(f"results.state.{self.state}"))
        self.rerun.setVisible(self.state == "stale")
        if self.state == "running":
            self._spin()
            self._timer.start()
        else:
            self._timer.stop()
            self.icon.setText("✓" if self.state == "valid" else "⚠")

    def _spin(self) -> None:
        self._tick = (self._tick + 1) % len(SPINNER)
        self.icon.setText(SPINNER[self._tick])


def status_row(status: QWidget, banner: QWidget) -> QHBoxLayout:
    """結果狀態列（左，會伸縮）和狀態標籤（右）排在同一列。

    原本各占一列，結果面板上方的控制列就吃掉三排高度，圖表被擠矮；合併後少一排。
    """
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(space(None, 3))
    row.addWidget(status, 1)
    row.addWidget(banner, 0)
    return row
