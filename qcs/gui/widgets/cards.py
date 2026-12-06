"""One UI 風格的基本元件：卡片與空白狀態。顏色全部由 QSS 的 qcsRole 屬性決定，這裡不寫死。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout, QWidget


class Card(QFrame):
    """圓角卡片。樣式見 base.qss.tpl 的 QFrame[qcsRole="card"]。"""

    def __init__(self, parent: QWidget | None = None, *, object_name: str = "") -> None:
        super().__init__(parent)
        self.setProperty("qcsRole", "card")
        if object_name:
            self.setObjectName(object_name)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(12)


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
        layout.setSpacing(8)
        # 用上下的彈性空白置中，而不是對 layout 設定置中：
        # 後者會讓自動換行的標籤高度算錯，窄面板裡的文字會被切掉
        layout.addStretch(1)

        self.title_label = QLabel(title)
        self.title_label.setProperty("qcsRole", "title")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.body_label = QLabel(body)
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
