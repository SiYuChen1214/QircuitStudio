"""結果狀態列：顯示在結果圖表「上方」，告訴使用者眼前的圖表是不是對得上目前的電路與設定。
自己占一排，或和圖表的控制項排在同一排（inline）。

三種狀態（狀態判斷在 AppContext.result_state()，依「電路＋模擬設定」的雜湊，不依修改次數）：
- 有效：綠色勾勾；
- 過期：橘色警告＋「重新執行」按鈕（過期時圖表另外降低透明度）；
- 執行中：轉圈的環。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.gui.metrics import space
from qcs.gui.widgets.anim import SpringValue, animation_allowed
from qcs.gui.widgets.busy import RING_SIZE, BusyIndicator
from qcs.gui.widgets.styling import repolish

STALE_OPACITY = (
    0.6  # 要明顯看得出是舊的，但座標、刻度、數值、圖例還讀得到；右上角另有「上次執行結果」標籤
)


ARRIVE_OPACITY = 0.55  # 新結果剛算完時，圖表從這個透明度浮上來


def set_stale_opacity(
    widget: QWidget, stale: bool, ctx: AppContext | None = None, *, arrived: bool = False
) -> None:
    """過期時把圖表壓淡（STALE_OPACITY），仍看得清楚，但和有效的結果有差別。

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
    """過期的圖表右下角的小標籤（「上次執行結果」）：圖本身被壓淡之後，標籤留在圖「裡面」，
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
        # 貼著右下角：右上角是圖例。再往上移就會壓到橫軸的標籤，那下面只有約 15 像素的空白
        self.move(geo.right() - self.width() - 8, geo.bottom() - self.height())

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        moved = event.type() in (QEvent.Type.Resize, QEvent.Type.Move)
        if obj is self._target and moved and self.isVisible():
            self._place()
        return False


class ResultStatusBar(QWidget):
    """inline：和控制項同一排，靠右。整句放不下就換成短的，再放不下只留記號與「重新執行」，
    完整的文字收進提示。占的寬度不隨狀態變，按執行、改電路時旁邊的控制項和圖都不會動。"""

    MARKS: ClassVar[dict[str, str]] = {"valid": "✓", "stale": "⚠"}
    RERUN_MARK = "↻"  # 連「重新執行」四個字都放不下時用

    def __init__(
        self,
        ctx: AppContext,
        *,
        inline: bool = False,
        state_provider: Callable[[], str] | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("ResultStatusBar")
        self.ctx = ctx
        self.inline = inline
        self._state_provider = state_provider
        self.state = "none"
        self._stale_reason = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(space(self.ctx, 2))
        self.icon = QLabel("")
        self.icon.setObjectName("ResultStatusIcon")
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spinner = BusyIndicator(ctx, style="ring")  # 執行中：取代記號，位置一樣
        self._fit_marks()
        self.spinner.hide()
        self.text = QLabel("")
        self.text.setObjectName("ResultStatusText")
        self.text.setWordWrap(not inline)
        self.rerun = QPushButton(ctx.tr("results.state.rerun"))
        self.rerun.setObjectName("ResultRerunButton")
        self.rerun.clicked.connect(lambda: ctx.run_command("sim.run"))
        row.addWidget(self.icon)
        row.addWidget(self.spinner)
        row.addWidget(self.text, 1)
        row.addWidget(self.rerun)
        if inline:
            policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            policy.setRetainSizeWhenHidden(True)  # 還沒有結果時也占著位置，控制項才會靠左
            self.setSizePolicy(policy)
        # 取樣完成也會通知 run_state_changed。只切換顯示的量子態不會改變取樣狀態。
        ctx.results.run_state_changed.connect(self.update_state)
        ctx.document.changed.connect(lambda _r: self.update_state())
        ctx.settings.changed.connect(
            lambda k: self.update_state() if k.startswith("sim.") else None
        )
        self.update_state()

    def _message_key(self, state: str, *, short: bool = False) -> str:
        if state == "stale" and self._stale_reason == "noise":
            return "results.state.stale_noise.short" if short else "results.state.stale_noise"
        return f"results.state.{state}.short" if short else f"results.state.{state}"

    def update_state(self) -> None:
        self.state = (
            self._state_provider() if self._state_provider is not None else self.ctx.result_state()
        )
        self._stale_reason = self.ctx.stale_reason() if self.state == "stale" else None
        tr = self.ctx.tr
        running = self.state == "running"
        self.icon.setVisible(not running)
        self.spinner.setVisible(running)
        self.spinner.set_active(running)
        if self.state == "none":
            self.hide()
            return
        if self.parentWidget() is not None:  # 還沒放進版面就 show 會變成獨立視窗
            self.show()
        self.rerun.setVisible(self.state == "stale")
        if self.inline:
            self._fit()
        else:
            self.text.setText(tr(self._message_key(self.state)))
        if running:
            return
        self.icon.setText(self.MARKS[self.state])
        self.icon.setProperty("qcsRole", "success" if self.state == "valid" else "warning")
        repolish(self.icon)

    def _fit_marks(self) -> None:
        """轉圈的環和記號一樣寬，切換時後面的字才不會左右跳。記號由字型畫，寬度隨字型不同，
        要量過才知道：Windows 的 ⚠ 比環寬，格子只有環的寬度就會切掉兩側。"""
        text = self.icon.fontMetrics()
        width = max(RING_SIZE, *map(text.horizontalAdvance, self.MARKS.values()))
        if width != self.icon.width():
            self.icon.setFixedWidth(width)
            self.spinner.setFixedWidth(width)

    # ── 和控制項同一排 ──
    def _button_width(self, label: str) -> int:
        """按鈕寫這幾個字時多寬。量法要和 QPushButton 自己的一樣，才不會隨目前的字差一兩個像素。"""

        def text(words: str) -> int:
            return self.rerun.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, words).width()

        return self.rerun.sizeHint().width() + text(label) - text(self.rerun.text())

    def _wording(self, state: str, room: int) -> tuple[str, str, int]:
        """room 像素裡放得下的寫法：（文字, 按鈕, 需要的寬度）。"""
        tr, gap = self.ctx.tr, self.layout().spacing()
        rerun = tr("results.state.rerun")
        choices = [
            (tr(self._message_key(state, short=True)), rerun),
            ("", rerun),
            ("", self.RERUN_MARK),
        ]
        if state != "running":  # 執行只有一瞬間，整句又比「有效」長：一律用短的
            choices.insert(0, (tr(self._message_key(state)), rerun))
        for words, button in choices:
            width = self.icon.width() + gap + self.text.fontMetrics().horizontalAdvance(words) + 2
            if state == "stale":
                width += gap + self._button_width(button)
            if width <= room:
                break
        return words, button, width

    def _fit(self) -> None:
        if self.state == "none":
            return
        room = self.width()
        fitted = {state: self._wording(state, room) for state in ("valid", "running", "stale")}
        words, button, width = fitted[self.state]
        sentence = self.ctx.tr(self._message_key(self.state))
        self.text.setText(words)
        self.rerun.setText(button)
        self.setToolTip("" if words == sentence else sentence)
        self.rerun.setToolTip(
            "" if button != self.RERUN_MARK else self.ctx.tr("results.state.rerun")
        )
        # 從同一個位置開始寫，記號才不會跟著狀態左右跳。只有「過期」的整句長很多，往左多占一些
        if fitted["stale"][0] == self.ctx.tr(self._message_key("stale")):
            del fitted["stale"]
        widest = max(width, *(needed for *_, needed in fitted.values()))
        self.layout().setContentsMargins(max(room - widest, 0), 0, 0, 0)

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        if self.inline:
            hint.setWidth(
                self.icon.width() + 2 * self.layout().spacing() + 2
                + self._button_width(self.RERUN_MARK)
            )  # fmt: skip
        return hint

    def sizeHint(self) -> QSize:
        return self.minimumSizeHint() if self.inline else super().sizeHint()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.inline:
            self._fit()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:  # 換了字級或主題，字的寬度變了
            self._fit_marks()
            if self.inline:
                self._fit()
        return super().event(event)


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
