"""膠囊形分段按鈕：選取底可以在滑動途中改向，選項本身不移動。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QSizePolicy, QWidget

from qcs.gui.corners import inset_radius
from qcs.gui.widgets.anim import SpringValue, animation_allowed, tokens_of
from qcs.gui.widgets.focus_ring import KEYBOARD_REASONS


def _color(value) -> QColor:
    if str(value).startswith("rgba("):
        try:
            red, green, blue, alpha = str(value)[5:-1].split(",")
            result = QColor(int(red), int(green), int(blue))
            alpha = alpha.strip()
            amount = float(alpha.rstrip("%"))
            if alpha.endswith("%"):
                amount /= 100
            elif amount > 1:
                amount /= 255
            result.setAlphaF(min(1.0, max(0.0, amount)))
            return result
        except ValueError:  # 壞片段不該讓元件在繪製時拋出例外
            return QColor(Qt.GlobalColor.transparent)
    return QColor(value)


class _SegmentButton(QPushButton):
    def __init__(self, label: str, owner: SegmentedControl) -> None:
        super().__init__(label, owner)
        self.owner = owner
        self._effects: dict[str, SpringValue] = {}
        self.pressed.connect(lambda: self._retarget("press", 1))
        self.released.connect(lambda: self._retarget("press", 0))

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        if self.owner.squeeze:
            text = self.fontMetrics().horizontalAdvance(self.text())
            hint.setWidth(text + (hint.width() - text) // 2)
        return hint

    def _retarget(self, kind: str, value: float) -> None:
        ctx = self.owner._context()
        if kind not in self._effects:
            response = 0.08 if kind == "press" else 0.12
            self._effects[kind] = SpringValue(ctx, response=response, parent=self)
            self._effects[kind].changed.connect(lambda _v: self.update())
        self._effects[kind].retarget(value)
        if kind == "press":
            self.owner.update()

    def _fraction(self, kind: str, immediate: bool) -> float:
        effect = self._effects.get(kind)
        if effect is None or not animation_allowed(self.owner._context()):
            return float(immediate)
        return min(1.0, max(0.0, effect.value))

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._retarget("hover", 1)

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self._retarget("hover", 0)

    def _clear_focus_ring(self) -> None:
        if ring := self._effects.get("focus"):
            ring.jump(0)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        if event.reason() in KEYBOARD_REASONS:
            self._retarget("focus", 1)
        else:
            self._clear_focus_ring()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        if event.reason() == Qt.FocusReason.MouseFocusReason:
            self._clear_focus_ring()
        elif "focus" in self._effects:
            self._retarget("focus", 0)

    def mousePressEvent(self, event) -> None:
        # 點到已有鍵盤焦點的選項時，Qt 不會再送 FocusIn。只收掉內圈，不移走焦點。
        if event.button() == Qt.MouseButton.LeftButton:
            self._clear_focus_ring()
        super().mousePressEvent(event)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            if not self.isEnabled():
                for effect in self._effects.values():
                    effect.jump(0)
            self.owner.update()
            self.owner._sync_tab_stop()

    def keyPressEvent(self, event) -> None:
        if self.hasFocus() and event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        ):
            self._retarget("focus", 1)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            event.accept()
            return
        if event.key() in (
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_Home,
            Qt.Key.Key_End,
        ):
            self.owner._navigate(self, event.key())
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        owner = self.owner
        tokens = tokens_of(owner._context())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        body = owner._inset_rect(rect)
        radius = owner._radius(body, tokens)
        with_overlay = (
            ("hover", self.underMouse(), "glass.hover"),
            ("press", self.isDown(), "glass.pressed"),
        )
        if self.isEnabled() and not self.isChecked():
            for kind, flag, color_key in with_overlay:
                amount = self._fraction(kind, flag)
                if amount:
                    p.setPen(Qt.PenStyle.NoPen)
                    color = _color(tokens[color_key])
                    color.setAlphaF(color.alphaF() * amount)
                    p.setBrush(color)
                    p.drawRoundedRect(body, radius, radius)
        # 關閉／減少動態時也以鍵盤焦點圈的目標值為準，而非所有來源的焦點。
        cue = self._effects.get("focus")
        focus = self._fraction("focus", bool(cue and cue.target))
        if self.isEnabled() and focus:
            # 多數主題的焦點色和選取底相同；選中時用選取底上的對比色畫內圈。
            key = "color.on-accent" if self.isChecked() else "color.focus-ring"
            ring = QColor(tokens[key])
            ring.setAlphaF(focus)
            # 工具列的選取底已內縮，沿著內緣畫細圈，讓文字保有原本的淨空。
            width, inset = (1, 0.5) if owner._chip_gap else (2, 2)
            p.setPen(QPen(ring, width))
            p.setBrush(Qt.BrushStyle.NoBrush)
            r = inset_radius(radius, inset)
            p.drawRoundedRect(body.adjusted(inset, inset, -inset, -inset), r, r)

        p.setFont(self.font())
        press = self._fraction("press", self.isDown()) if self.isEnabled() else 0.0
        if press and animation_allowed(owner._context()):
            p.translate(rect.center())
            p.scale(1 - 0.02 * press, 1 - 0.02 * press)
            p.translate(-rect.center())
        p.setPen(
            QColor(tokens["color.text"] if self.isEnabled() else tokens["color.text-disabled"])
        )
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())
        chip = owner._chip_rect()
        if not chip.isEmpty():
            chip.translate(-self.x(), -self.y())
            clip = QPainterPath()
            r = owner._radius(chip, tokens)
            clip.addRoundedRect(chip, r, r)
            p.setClipPath(clip)
            selected = owner._group.checkedButton()
            active = selected is not None and selected.isEnabled()
            p.setPen(QColor(tokens["color.on-accent"] if active else tokens["color.text-muted"]))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())
        p.end()


class SegmentedControl(QWidget):
    """一組分段按鈕共用一個 Tab 停靠點，方向鍵略過停用項目。

    squeeze：空間不夠時，每一段文字兩側的留白可以縮到一半（選項多、面板窄的地方用）。"""

    changed = Signal(str)

    def __init__(
        self,
        options: list[tuple[str, str]],
        value: str | None = None,
        *,
        chip_gap: float = 0,
        squeeze: bool = False,
    ) -> None:
        super().__init__()
        self.squeeze = squeeze
        self._chip_gap = max(0.0, chip_gap)
        self.setObjectName("SegmentedControl")
        # 軌道和按鈕同高；不跟著同一列較高的元件拉長，避免選取底上下留白。
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, _SegmentButton] = {}
        self._from_rect = QRectF()
        self._to_rect = QRectF()
        self._sliding: SpringValue | None = None
        for i, (key, label) in enumerate(options):
            button = _SegmentButton(label, self)
            if squeeze:
                button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            button.setCheckable(True)
            button.setProperty("qcsRole", "segment")
            position = "first" if i == 0 else "last" if i == len(options) - 1 else "middle"
            button.setProperty("qcsSegment", position)
            button.clicked.connect(lambda _c=False, k=key: self.changed.emit(k))
            self._group.addButton(button)
            layout.addWidget(button)
            self._buttons[key] = button
        self._group.buttonToggled.connect(self._selection_changed)
        if value is not None:
            self.set_value(value)
        self._sync_tab_stop()

    def _context(self):
        widget = self.parentWidget()
        while widget is not None:
            ctx = getattr(widget, "ctx", None)
            if ctx is not None and hasattr(ctx, "settings"):
                return ctx
            widget = widget.parentWidget()
        return None

    @property
    def value(self) -> str | None:
        return next((key for key, button in self._buttons.items() if button.isChecked()), None)

    def set_value(self, value: str) -> None:
        if value in self._buttons:
            self._buttons[value].setChecked(True)

    def clear_value(self) -> None:
        self._group.setExclusive(False)
        for button in self._buttons.values():
            button.setChecked(False)
        self._group.setExclusive(True)
        self._to_rect = QRectF()
        if self._sliding is not None:
            self._sliding.jump(1)
        self._sync_tab_stop()
        self._repaint()

    def set_options_enabled(self, enabled: dict[str, bool]) -> None:
        for key, ok in enabled.items():
            if key in self._buttons:
                self._buttons[key].setEnabled(ok)

    def _sync_tab_stop(self) -> None:
        selected = self._group.checkedButton()
        enabled = [button for button in self._buttons.values() if button.isEnabled()]
        tab_stop = selected if selected in enabled else next(iter(enabled), None)
        for button in self._buttons.values():
            button.setFocusPolicy(
                Qt.FocusPolicy.StrongFocus if button is tab_stop else Qt.FocusPolicy.ClickFocus
            )

    def _navigate(self, button: _SegmentButton, key: int) -> None:
        options = [candidate for candidate in self._buttons.values() if candidate.isEnabled()]
        if not options:
            return
        if key in (Qt.Key.Key_Home, Qt.Key.Key_End):
            target = options[0 if key == Qt.Key.Key_Home else -1]
        else:
            direction = -1 if key in (Qt.Key.Key_Left, Qt.Key.Key_Up) else 1
            if (
                key in (Qt.Key.Key_Left, Qt.Key.Key_Right)
                and self.layoutDirection() == Qt.LayoutDirection.RightToLeft
            ):
                direction = -direction
            start = options.index(button) if button in options else 0
            target = options[(start + direction) % len(options)]
        target.setFocus(Qt.FocusReason.OtherFocusReason)
        # 方向鍵是鍵盤操作；Home／End 留在原位時也不會再收到 FocusIn。
        if target.hasFocus():
            target._retarget("focus", 1)
        target.click()

    def _radius(self, rect: QRectF, tokens, *, track: bool = False) -> float:
        # 軌道、選取底和焦點框使用同心圓角，縮小圓角時也不會在邊緣擠出尖角。
        outer = float(tokens["radius.pill"])
        if self._chip_gap and not track:
            # 軌道的 1px 描邊沿著半像素中心線；從這條線量到選取底。
            outer = inset_radius(outer, 0.5 + self._chip_gap)
        return max(0.0, min(outer, rect.width() / 2, rect.height() / 2))

    def _inset_rect(self, rect: QRectF) -> QRectF:
        inset = 1 + self._chip_gap
        return rect.adjusted(inset, inset, -inset, -inset)

    def _button_rect(self, button: QPushButton) -> QRectF:
        return self._inset_rect(QRectF(button.geometry()))

    def _chip_rect(self) -> QRectF:
        selected = self._group.checkedButton()
        if selected is None:
            return QRectF()
        destination = self._button_rect(selected)
        spring = self._sliding
        if spring is None or not spring.running or not animation_allowed(self._context()):
            return destination
        t = min(1.0, max(0.0, spring.value))
        return QRectF(
            self._from_rect.x() * (1 - t) + destination.x() * t,
            destination.y(),
            self._from_rect.width() * (1 - t) + destination.width() * t,
            destination.height(),
        )

    def _selection_changed(self, button: QPushButton, checked: bool) -> None:
        if not checked:
            self._repaint()
            return
        last = self._to_rect
        if self._sliding is not None and self._sliding.running:
            t = min(1.0, max(0.0, self._sliding.value))
            last = QRectF(
                self._from_rect.x() * (1 - t) + last.x() * t,
                last.y(),
                self._from_rect.width() * (1 - t) + last.width() * t,
                last.height(),
            )
        self._to_rect = self._button_rect(button)
        ctx = self._context()
        if self.isVisible() and not last.isEmpty() and animation_allowed(ctx):
            if self._sliding is None:
                self._sliding = SpringValue(ctx, response=0.18, parent=self)
                self._sliding.changed.connect(self._repaint)
            self._from_rect = last
            self._sliding.jump(0)
            self._sliding.retarget(1)
        elif self._sliding is not None and self._sliding.running:
            self._sliding.jump(1)
        self._sync_tab_stop()
        self._repaint()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        button = self._group.checkedButton()
        if button is not None:
            self._to_rect = self._button_rect(button)
        if self._sliding is not None and self._sliding.running:
            self._sliding.jump(1)

    def _repaint(self, *_args) -> None:
        self.update()
        for button in self._buttons.values():
            button.update()

    def paintEvent(self, event) -> None:
        tokens = tokens_of(self._context())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = self._radius(track, tokens, track=True)
        p.setPen(QPen(QColor(tokens["color.border-strong"]), 1))
        p.setBrush(_color(tokens["glass.fill-strong"]))
        p.drawRoundedRect(track, radius, radius)
        chip = self._chip_rect()
        selected = self._group.checkedButton()
        if selected is not None and not chip.isEmpty():
            color = (
                ("color.accent-pressed" if selected.isDown() else "color.accent")
                if selected.isEnabled()
                else "glass.pressed"
            )
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_color(tokens[color]))
            radius = self._radius(chip, tokens)
            p.drawRoundedRect(chip, radius, radius)
        p.end()
