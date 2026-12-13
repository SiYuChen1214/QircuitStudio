"""可以用鍵盤操作的工具按鈕：Tab 走得到、看得到焦點外框、Enter／方向鍵／Esc 都能用。

為什麼不直接把焦點策略設成「點擊也要焦點」：功能區的按鈕原本全是 `NoFocus`，因為點一下按鈕不能讓
畫布或程式碼編輯框失去鍵盤焦點（Delete、Ctrl+Z 都要送到它們那裡）。但 `NoFocus` 也讓鍵盤使用者完全進不了功能區。
Qt 的 `TabFocus` 剛好兩全：**Tab 鍵走得到，滑鼠點擊不會取得焦點**。

焦點外框用「雙色」：外圈焦點色（`color.focus-ring`）、內圈文字色（`color.text`）。深色主題的強調色和焦點色是同一個紫，
強調色填滿的按鈕（執行模擬）只畫單色外框會完全看不見；雙色在任何底色上都看得見（Windows 的焦點外框也是這樣）。
外框用畫的、不用樣式表的 `border`：`border` 會改變按鈕大小，焦點移來移去按鈕就跟著跳。顏色與圓角從樣式表來
（`qproperty-focusRing` 等，值是設計權杖），不在程式裡寫死。
"""

from __future__ import annotations

from PySide6.QtCore import Property, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import QToolButton, QWidget

from qcs.gui.corners import inset_radius

KEYBOARD_REASONS = (
    Qt.FocusReason.TabFocusReason,
    Qt.FocusReason.BacktabFocusReason,
    Qt.FocusReason.ShortcutFocusReason,
)


class FocusRingToolButton(QToolButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # Tab 走得到；滑鼠點擊不取得焦點
        # 預設值只是保險；正式的顏色與圓角由樣式表的 qproperty-* 填入（設計權杖）
        self._ring = QColor("#8a8a8a")
        self._inner = QColor("#000000")
        self._radius = 6
        self._keyboard = False

    # ── 樣式表可以設定的屬性 ──────────────────────────
    def _get_ring(self) -> QColor:
        return QColor(self._ring)

    def _set_ring(self, color: QColor) -> None:
        self._ring = QColor(color)
        self.update()

    def _get_inner(self) -> QColor:
        return QColor(self._inner)

    def _set_inner(self, color: QColor) -> None:
        self._inner = QColor(color)
        self.update()

    def _get_radius(self) -> int:
        return self._radius

    def _set_radius(self, radius: int) -> None:
        self._radius = int(radius)
        self.update()

    # 屬性名稱必須是 camelCase：樣式表的 qproperty-focusRing 等要用這個名字，所以不符合命名規則（N815）
    focusRing = Property(QColor, _get_ring, _set_ring)  # noqa: N815
    focusInner = Property(QColor, _get_inner, _set_inner)  # noqa: N815
    focusRadius = Property(int, _get_radius, _set_radius)  # noqa: N815

    # ── 焦點與繪製 ─────────────────────────────────────
    def focusInEvent(self, event) -> None:
        self._keyboard = event.reason() in KEYBOARD_REASONS
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:
        self._keyboard = False
        super().focusOutEvent(event)
        self.update()

    def shows_focus_ring(self) -> bool:
        return self.hasFocus() and self._keyboard

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.shows_focus_ring():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        outer = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(self._ring, 2))
        painter.drawRoundedRect(outer, self._radius, self._radius)
        inner = outer.adjusted(2, 2, -2, -2)
        painter.setPen(QPen(self._inner, 1))
        inner_radius = inset_radius(self._radius, 2)
        painter.drawRoundedRect(inner, inner_radius, inner_radius)
        painter.end()

    # ── 鍵盤 ───────────────────────────────────────────
    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()  # 空白鍵 Qt 本來就會按下去；Enter 也要（QToolButton 預設不理它）
            return
        if key == Qt.Key.Key_Escape:
            self.clearFocus()  # 離開功能區；快捷鍵是視窗層級的，照樣有效
            return
        has_menu = self.menu() is not None
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) or (
            key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not has_menu
        ):
            # 方向鍵當作 Tab／Shift+Tab：往前、往後一個按鈕。有下拉選單的按鈕，上下鍵留給選單
            forward = key in (Qt.Key.Key_Right, Qt.Key.Key_Down)
            self.focusNextPrevChild(forward)
            return
        super().keyPressEvent(event)
