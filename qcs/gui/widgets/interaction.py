"""保留原生輸入和版面幾何，僅在繪製階段加入按鈕及彈出選單的回饋。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, Slot
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QMenu,
    QPushButton,
    QToolButton,
    QWidget,
)
from shiboken6 import createdByPython

from qcs.gui.motion import Motion, Profile
from qcs.gui.widgets.anim import SpringValue, tokens_of

# 應用程式事件過濾器連繪圖、計時器等事件都會經過；不要為每一個事件建一份清單。
INTERACTION_EVENTS = frozenset(
    (
        QEvent.Type.Enter,
        QEvent.Type.Leave,
        QEvent.Type.FocusIn,
        QEvent.Type.FocusOut,
        QEvent.Type.Polish,
        QEvent.Type.Show,
        QEvent.Type.Hide,
        QEvent.Type.Resize,
        QEvent.Type.EnabledChange,
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.UngrabMouse,
        QEvent.Type.KeyPress,
        QEvent.Type.KeyRelease,
    )
)


# Qt 靜態對話框連父視窗都是 C++ 建立的。只把彈窗放在 combo 上，
# 這兩個包裝物件仍會一起被 GC；C++ 端卻還在呼叫繪圖和計時器。
_NATIVE_OWNERS: dict[int, QWidget] = {}


def _keep_native(widget: QWidget | None) -> None:
    """只保留 Qt 建立的包裝物件，原生物件銷毀時即釋放，不延長 Python 視窗壽命。"""
    while widget is not None and not createdByPython(widget):
        key = id(widget)
        if key in _NATIVE_OWNERS:
            return
        _NATIVE_OWNERS[key] = widget
        widget.destroyed.connect(lambda *_args, k=key: _NATIVE_OWNERS.pop(k, None))
        widget = widget.parentWidget()


def _motion(widget: QWidget, mode: str, response: float) -> Motion | None:
    if mode not in {"on", "reduced"}:
        return None
    previous = getattr(widget, "_qcs_feedback", None)
    current = widget.graphicsEffect()
    if current is not None and (previous is None or previous.effect is not current):
        return None  # 一個元件只有一個效果槽，不能搶走原本的陰影或淡化效果。
    if previous is not None and previous.on_done is not None:
        return None
    _keep_native(widget)
    motion = Motion.of(widget, Profile(mode == "on", False, 1.0, response))
    widget._qcs_feedback = motion
    return motion


def fade_popup(widget: QWidget, mode: str, *, response: float, rise: float = 0.0) -> None:
    if effect := _motion(widget, mode, response):
        effect.jump(opacity=0.0, dy=rise if mode == "on" else 0.0)
        effect.to(opacity=1.0, dy=0.0)


def reset_interaction(widget: QWidget) -> None:
    """藏起、停用動畫或中斷按壓時立即復原；下次顯示不能卡在縮小或半透明。"""
    if cue := getattr(widget, "_qcs_cue", None):
        if cue.hover.running or cue.hover.value:
            cue.hover.jump(0)
        if cue.focus.running or cue.focus.value:
            cue.focus.jump(0)
    if effect := getattr(widget, "_qcs_feedback", None):
        widget._qcs_pressed_motion = False
        if effect.on_done is None and (effect.active or effect.effect is not None):
            effect.jump(scale=1.0, opacity=1.0, dy=0.0)
            effect.finish()


class _ControlCue(QWidget):
    """讓鍵盤焦點和滑過的輪廓淡入。不接收輸入、不改原按鈕的尺寸。"""

    def __init__(self, owner: QAbstractButton, ctx) -> None:
        super().__init__(owner)
        self.ctx = ctx
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setGeometry(owner.rect())
        self.hover = SpringValue(ctx, response=0.12, parent=self)
        self.focus = SpringValue(ctx, response=0.12, parent=self)
        self.hover.changed.connect(self._sync)
        self.focus.changed.connect(self._sync)

    def _sync(self, _value: float) -> None:
        if max(self.hover.value, self.focus.value) <= 0.001:
            self.hide()
        else:
            self.setGeometry(self.parentWidget().rect())
            self.show()
            self.raise_()
            self.update()

    def paintEvent(self, event) -> None:
        tokens = tokens_of(self.ctx)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        if rect.isEmpty():
            p.end()
            return
        owner = self.parentWidget()
        radius = getattr(owner, "focusRadius", tokens["radius.pill"])
        r = min(float(radius), rect.height() / 2, rect.width() / 2)
        for value, key, width in (
            (self.hover.value, "color.border-strong", 1.0),
            (self.focus.value, "color.focus-ring", 1.5),
        ):
            if value > 0.001:
                color = QColor(tokens[key])
                color.setAlphaF(min(1.0, value))
                p.setPen(QPen(color, width))
                if key == "color.border-strong":
                    tint = QColor(tokens["color.text"])
                    tint.setAlphaF(0.05 * min(1.0, value))
                    p.setBrush(tint)
                else:
                    p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect, r, r)
        p.end()


class _CheckFeedback(QObject):
    """使用 Qt 接收者，讓勾選框刪除時一併斷線，不以 lambda 把它留在閉包中。"""

    def __init__(self, widget: QCheckBox, ctx) -> None:
        super().__init__(widget)
        self.ctx = ctx
        widget.toggled.connect(self._feedback)

    @Slot(bool)
    def _feedback(self, _checked: bool) -> None:
        widget = self.parent()
        if (
            widget.hasFocus()
            and widget.isVisible()
            and widget.isEnabled()
            and self.ctx.settings.get("appearance.motion") == "on"
            and (effect := _motion(widget, "on", 0.15))
        ):
            effect.jump(scale=0.98)
            effect.to(scale=1.0)


def interaction_event(widget, event, ctx) -> None:
    """過濾器不吃掉任何事件；原生的點擊、勾選、鍵盤與輔助功能都照常。"""
    if ctx is None or not isinstance(widget, QWidget):
        return
    kind = event.type()
    if kind == QEvent.Type.Hide:
        if hasattr(widget, "_qcs_feedback") or hasattr(widget, "_qcs_cue"):
            reset_interaction(widget)
        return
    if kind == QEvent.Type.Show:
        if isinstance(widget, QMenu) or widget.inherits("QComboBoxPrivateContainer"):
            fade_popup(widget, ctx.settings.get("appearance.motion"), response=0.16, rise=-3.0)
        return
    if not isinstance(widget, QAbstractButton):
        return
    if kind == QEvent.Type.Polish:
        if isinstance(widget, QCheckBox) and not hasattr(widget, "_qcs_check_motion"):
            _keep_native(widget)
            widget._qcs_check_motion = _CheckFeedback(widget, ctx)
        return
    if (
        not isinstance(widget, (QPushButton, QToolButton))
        or widget.property("qcsRole") == "segment"
    ):
        return
    if kind == QEvent.Type.Resize:
        if cue := getattr(widget, "_qcs_cue", None):
            cue.setGeometry(widget.rect())
        return
    if not widget.isVisible():
        return
    if ctx.settings.get("appearance.motion") != "on":
        reset_interaction(widget)
        return
    if kind in (QEvent.Type.Enter, QEvent.Type.FocusIn) and widget.isEnabled():
        if kind == QEvent.Type.FocusIn and (
            event.reason() not in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
            or hasattr(widget, "shows_focus_ring")  # 功能區按鈕已有雙色焦點圈，不能再加一層
        ):
            return
        cue = getattr(widget, "_qcs_cue", None)
        if cue is None:
            _keep_native(widget)
            cue = _ControlCue(widget, ctx)
            widget._qcs_cue = cue
        if kind == QEvent.Type.Enter:
            cue.hover.retarget(0.46)
        else:
            cue.focus.retarget(1.0)
    elif kind in (QEvent.Type.Leave, QEvent.Type.FocusOut, QEvent.Type.EnabledChange) and (
        cue := getattr(widget, "_qcs_cue", None)
    ):
        if kind in (QEvent.Type.Leave, QEvent.Type.EnabledChange):
            cue.hover.retarget(0.0)
        if kind in (QEvent.Type.FocusOut, QEvent.Type.EnabledChange):
            cue.focus.retarget(0.0)

    if kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        if event.key() != Qt.Key.Key_Space or event.isAutoRepeat():
            return
    elif (
        kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease)
        and event.button() != Qt.MouseButton.LeftButton
    ):
        return
    if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress) and widget.isEnabled():
        if effect := _motion(widget, "on", 0.08):
            widget._qcs_pressed_motion = True
            effect.to(scale=0.98)
    elif kind in (
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.KeyRelease,
        QEvent.Type.UngrabMouse,
        QEvent.Type.Leave,
        QEvent.Type.EnabledChange,
        QEvent.Type.FocusOut,
    ):
        if getattr(widget, "_qcs_pressed_motion", False):
            widget._qcs_pressed_motion = False
            if effect := _motion(widget, "on", 0.08):
                effect.to(scale=1.0)
        elif kind == QEvent.Type.EnabledChange and (effect := _motion(widget, "on", 0.15)):
            effect.jump(opacity=0.87)
            effect.to(opacity=1.0)
