"""圓角的提示框：給「Qt 內建的 QToolTip 做不到圓角」的地方用。

為什麼自己畫：Windows 上 QToolTip 是方形視窗，樣式表的 border-radius 不會讓角落透明。
這裡和 BlochTip 一樣用半透明的頂層視窗，底色與邊框在 paintEvent 自己畫（讀設計權杖）。

另一個好處：它是獨立的浮動視窗，不依賴「這個視窗目前是不是作用中」。Qt 內建的提示在視窗沒有
焦點時（例如剛切去看別的程式）不會出現；這個一定會。

用法：show_tip(text, 螢幕座標, tokens, title=…)；滑鼠離開時 hide_tip()。全程式只有一個實例，
所以同一時間只會有一張提示，不會疊起來。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
from shiboken6 import isValid

from qcs.gui.metrics import space
from qcs.gui.widgets.interaction import fade_popup, reset_interaction

TIP_GAP = 18  # 離滑鼠的距離（像素）
MAX_WIDTH = 380  # 說明很長時換行的寬度


class RoundedTip(QWidget):
    def __init__(self) -> None:
        flags = (
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setObjectName("RoundedTip")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._tokens: dict | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            space(None, 2.75), space(None, 2), space(None, 2.75), space(None, 2.25)
        )
        layout.setSpacing(space(None, 1))
        self.title_label = QLabel()
        self.title_label.setObjectName("RoundedTipTitle")
        self.title_label.setWordWrap(True)
        self.body_label = QLabel()
        self.body_label.setObjectName("RoundedTipBody")
        self.body_label.setWordWrap(True)
        self.body_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.title_label)
        layout.addWidget(self.body_label)

    def set_content(self, text: str, title: str | None, tokens: dict | None) -> None:
        self._tokens = tokens
        self.title_label.setText(title or "")
        self.title_label.setVisible(bool(title))
        self.body_label.setText(text)
        self.body_label.setVisible(bool(text))
        # 先讓內容用最寬的寬度排版，再依實際需要縮到剛好（不用 adjustSize：頂層視窗會被撐寬）
        self.body_label.setMaximumWidth(MAX_WIDTH)
        self.title_label.setMaximumWidth(MAX_WIDTH)
        hint = self.layout().sizeHint()
        width = min(hint.width(), MAX_WIDTH + 22)
        height = self.layout().heightForWidth(width)
        self.resize(width, height if height > 0 else hint.height())

    def paintEvent(self, _event) -> None:
        tokens = self._tokens
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if tokens:
            radius = float(tokens["radius.md"])
            border, fill = QColor(tokens["color.border-strong"]), QColor(tokens["color.card"])
        else:  # 呼叫的人沒給權杖：退回目前的調色盤，至少看得到
            pal = self.palette()
            radius = 10.0
            border = pal.color(pal.ColorRole.Mid)
            fill = pal.color(pal.ColorRole.Window)
        painter.setPen(QPen(border, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    def place(self, cursor: QPoint) -> QPoint:
        """放在滑鼠右下方；放不下就翻到左邊或上方，最後限制在螢幕可用範圍內。"""
        screen = QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()
        bounds = screen.availableGeometry()
        w, h = self.width(), self.height()
        x = cursor.x() + TIP_GAP
        if x + w > bounds.right() + 1:
            x = cursor.x() - TIP_GAP - w
        y = cursor.y() + TIP_GAP
        if y + h > bounds.bottom() + 1:
            y = cursor.y() - TIP_GAP - h
        x = min(max(x, bounds.left()), bounds.right() - w + 1)
        y = min(max(y, bounds.top()), bounds.bottom() - h + 1)
        return QPoint(x, y)


_tip: RoundedTip | None = None


def _instance() -> RoundedTip:
    global _tip
    if _tip is None or not isValid(_tip):
        _tip = RoundedTip()
    return _tip


def show_tip(text: str, cursor: QPoint, tokens: dict | None, title: str | None = None) -> None:
    tip = _instance()
    tip.set_content(text, title, tokens)
    tip.move(tip.place(cursor))
    if not tip.isVisible():
        tip.show()
        fade_popup(tip, str((tokens or {}).get("motion", "off")), response=0.12)
    tip.raise_()


def hide_tip() -> None:
    if _tip is not None and isValid(_tip) and _tip.isVisible():
        _tip.hide()
        reset_interaction(_tip)


def tip_visible() -> bool:
    return _tip is not None and isValid(_tip) and _tip.isVisible()
