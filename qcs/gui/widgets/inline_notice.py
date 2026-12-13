"""行內提示（InlineNotice）：圖示＋標題＋一行說明，五種語氣（提示、成功、警告、錯誤、中性）。

第四份設計審查第 3 點：以前的說明框只是把 QLabel 換成醒目底色（qcsRole="notice"），只有一種語氣、
沒有圖示，各面板做法也不一樣。這裡做成一個全域元件：外觀全部由樣式表決定（底色、字色、圖示、內距、
圓角都是權杖），換主題時自動跟著變，程式不用管顏色。

樣式片段的選擇器（公開 API）：
- 外框 `QFrame[qcsRole="inline-notice"][qcsTone="<語氣>"]`
- 圖示 `QLabel[qcsRole="notice-icon"]`、標題 `QLabel[qcsRole="notice-title"]`、
  說明 `QLabel[qcsRole="notice-text"]`
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from qcs.app.style.tokens import NOTICE_TONES
from qcs.gui.widgets.field_state import repolish

TONE_PROPERTY = "qcsTone"


class InlineNotice(QFrame):
    """一則行內提示。標題可以留空（只剩一行說明）；說明也可以留空（只剩標題）。"""

    def __init__(
        self,
        tone: str = "info",
        title: str = "",
        text: str = "",
        parent: QWidget | None = None,
        *,
        object_name: str = "InlineNotice",
    ) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setProperty("qcsRole", "inline-notice")
        layout = QHBoxLayout(self)
        # 內距、圖示和文字的間距都寫在樣式表（外框的 padding、圖示的 margin-right），這裡一律 0：
        # 版面配置的預設邊界會疊在 padding 上
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.icon = QLabel()
        self.icon.setObjectName(f"{object_name}Icon")
        self.icon.setProperty("qcsRole", "notice-icon")
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        self._column = column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.title_label = self._text_label(f"{object_name}Title", "notice-title")
        self.text_label = self._text_label(f"{object_name}Text", "notice-text")
        column.addWidget(self.title_label)
        column.addWidget(self.text_label)
        column.addStretch()  # 多餘空間留在說明下方，避免拉高標籤，讓文字離開圖示
        layout.addLayout(column, 1)
        self._tone = ""
        self.set_tone(tone)
        self.set_message(tone, title, text)

    @staticmethod
    def _text_label(name: str, role: str) -> QLabel:
        # 不用 NoOrphanLabel：它插的不換行連接符夾在英文字母之間時會改用備用字型，那一行變高
        # （實測標題 20 → 32 px），圖示就和第一行對不齊
        label = QLabel()
        label.setObjectName(name)
        label.setProperty("qcsRole", role)
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)  # 檔名、後端名稱裡的 < > 照字面顯示
        return label

    # ── 內容 ──────────────────────────────────────────
    def tone(self) -> str:
        return self._tone

    def title(self) -> str:
        return self.title_label.text()

    def text(self) -> str:
        return self.text_label.text()

    def set_tone(self, tone: str) -> None:
        if tone not in NOTICE_TONES:
            raise ValueError(f"未知的提示語氣：{tone}（可用：{', '.join(NOTICE_TONES)}）")
        if tone == self._tone:
            return
        self._tone = tone
        # 底色、字色寫在外框的屬性選擇器，圖示寫在圖示自己的屬性選擇器；子元件的樣式依外框的屬性
        # 決定，所以外框和裡面的標籤都要重新套樣式
        for widget in (self, self.icon, self.title_label, self.text_label):
            widget.setProperty(TONE_PROPERTY, tone)
            repolish(widget)

    def set_message(self, tone: str, title: str, text: str = "") -> None:
        self.set_tone(tone)
        self.title_label.setText(title)
        self.title_label.setVisible(bool(title))
        self.text_label.setText(text)
        self.text_label.setVisible(bool(text))
        # 螢幕閱讀器：外框念標題，說明當描述（只有說明時就念說明）
        self.setAccessibleName(title or text)
        self.setAccessibleDescription(text if title else "")
        self._align_icon()

    # ── 圖示和第一行文字對齊 ────────────────────────────
    def _align_icon(self) -> None:
        """圖示的高度設成第一行文字的行高（圖片在樣式表裡置中），圖示就和第一行置中對齊。
        行高依實際字型算，換字型、字級時重算。"""
        first = self.title_label if self.title_label.text() else self.text_label
        line = first.fontMetrics().height()
        margins = self.icon.contentsMargins()  # 樣式表的 margin-right（圖示和文字的間距）
        size = self.icon.minimumWidth() - margins.left() - margins.right()
        self.icon.setFixedHeight(max(line, size))
        # 圖示比字型高時，讓第一行文字也往下移半個差距。
        self._column.setContentsMargins(0, max(0, (size - line) // 2), 0, 0)

    def minimumSizeHint(self) -> QSize:
        # QLabel 的最小高度只算一行。依實際欄寬保留換行空間，否則窄欄或放大字級會裁掉文字。
        hint = super().minimumSizeHint()
        height = self.heightForWidth(max(self.width(), hint.width()))
        hint.setHeight(max(hint.height(), height))
        return hint

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.updateGeometry()  # 欄位變寬後也要能縮回去

    def event(self, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange, QEvent.Type.Polish):
            self._align_icon()
        return super().event(event)
