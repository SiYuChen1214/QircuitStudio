"""One UI 風格的基本元件：卡片與空白狀態。顏色全部由 QSS 的 qcsRole 屬性決定，這裡不寫死。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget

from qcs.gui.metrics import space


class Card(QFrame):
    """圓角卡片。樣式見 base.qss.tpl 的 QFrame[qcsRole="card"]。"""

    def __init__(self, parent: QWidget | None = None, *, object_name: str = "") -> None:
        super().__init__(parent)
        self.setProperty("qcsRole", "card")
        if object_name:
            self.setObjectName(object_name)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(space(None, 3))


WORD_JOINER = "⁠"  # 看不見的「不換行連接符」（U+2060）：前後兩個字不會被拆到兩行


def keep_tail_together(text: str, count: int = 3) -> str:
    """最後 count 個字之間插入不換行連接符，自動換行時最後一行才不會只剩一個字
    （1280×720 的比較面板：「…理想那一組永遠都」換行後只剩「有。」）。

    中文每個字之間都可以換行，所以要黏起來；英文本來就只在空白處換行，空白前後不插，不受影響。"""
    stripped = text.rstrip()
    start = len(stripped) - count
    if start <= 0:
        return text
    out = list(stripped[: start + 1])
    for ch in stripped[start + 1 :]:
        if not out[-1].isspace() and not ch.isspace():
            out.append(WORD_JOINER)
        out.append(ch)
    return "".join(out) + text[len(stripped) :]


class NoOrphanLabel(QLabel):
    """自動換行的說明文字：最後一行至少留三個字（見 keep_tail_together）。

    text() 回傳原本的文字（不含連接符），外部比對字串、複製文字都和一般 QLabel 一樣。"""

    def setText(self, text: str) -> None:
        super().setText(text if "<" in text else keep_tail_together(text))

    def text(self) -> str:
        return super().text().replace(WORD_JOINER, "")


class EmptyState(QWidget):
    """每個面板在沒有內容時都要有：標題、說明，必要時附一個動作按鈕。"""

    def __init__(
        self,
        title: str,
        body: str,
        action_text: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyState")
        layout = QVBoxLayout(self)
        layout.setSpacing(space(None, 2))
        # 用上下的彈性空白置中，而不是對 layout 設定置中：
        # 後者會讓自動換行的標籤高度算錯，窄面板裡的文字會被切掉
        self._layout = layout
        layout.addStretch(1)

        self.title_label = QLabel(title)
        self.title_label.setProperty("qcsRole", "title")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.body_label = NoOrphanLabel()
        self.body_label.setText(body)  # 不能用建構子傳文字：那樣不會經過上面改寫的 setText
        self.body_label.setProperty("qcsRole", "muted")
        self.body_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body_label.setWordWrap(True)

        layout.addWidget(self.title_label)
        layout.addWidget(self.body_label)

        self.action_button: QPushButton | None = None
        if action_text:
            self.action_button = QPushButton(action_text)
            self.action_button.setProperty("qcsVariant", "primary")
            layout.addWidget(self.action_button, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addStretch(1)

    def set_body(self, text: str) -> None:
        self.body_label.setText(text)

    def set_top_aligned(self, top: bool) -> None:
        """需要把錯誤原因置頂顯示時，拿掉上方的彈性空白。"""
        self._layout.setStretch(0, 0 if top else 1)
