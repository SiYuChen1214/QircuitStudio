"""布洛赫球的懸停資訊卡：滑鼠移到某顆球上時顯示完整的向量座標與純度。

為什麼不用 Qt 內建的 QToolTip：它只能放一段文字，而且位置由 Qt 決定（在滑鼠旁邊），
會蓋住旁邊的球。這裡是一張小卡片：標題與狀態徽章、X Y Z 三個小格、幾列說明，
外觀全部走設計權杖（QSS 的 #BlochTip…），位置由 place_tip() 決定：只放在被指到的那顆球自己的那一欄裡。
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from qcs.gui.metrics import space
from qcs.gui.widgets.interaction import fade_popup, reset_interaction

TIP_GAP = 16  # 卡片離滑鼠的距離（像素）


@dataclass(frozen=True)
class TipData:
    title: str  # q[0]
    kind: str  # pure／mixed／max_mixed：決定徽章的顏色
    kind_text: str  # 純態、混合態、最大混合態
    cells: tuple[tuple[str, str], ...]  # (("X", "+0.0000"), ("Y", …), ("Z", …))
    rows: tuple[tuple[str, str], ...]  # (("純度 Tr(ρ²)", "1.0000"), …)


def place_tip(size: QSize, column: QRect, cursor: QPoint, bounds: QRect) -> QPoint:
    """卡片左上角的位置（全部是螢幕座標）。

    - 水平：以滑鼠為中心，但限制在被指到的那顆球的欄位內，才不會蓋住旁邊的球。
      欄位比卡片窄時（球很多、面板很窄）就置中在那一欄，這時難免稍微蓋到鄰居。
    - 垂直：放在滑鼠下方；下方放不下就放上方。
    - 最後一律限制在 bounds（螢幕可用範圍）內。
    """
    w, h = size.width(), size.height()
    if column.width() >= w:
        x = min(max(cursor.x() - w // 2, column.left()), column.right() - w + 1)
    else:
        x = column.center().x() - w // 2
    y = cursor.y() + TIP_GAP
    if y + h > bounds.bottom() + 1:
        y = cursor.y() - TIP_GAP - h
    x = min(max(x, bounds.left()), bounds.right() - w + 1)
    y = min(max(y, bounds.top()), bounds.bottom() - h + 1)
    return QPoint(x, y)


class BlochTip(QFrame):
    """浮在滑鼠旁邊的小卡片。不接收滑鼠、不搶焦點，所以不會干擾拖曳旋轉。"""

    def __init__(self, parent: QWidget | None = None, tokens=None) -> None:
        """tokens：回傳目前設計權杖的函式（外框與底色是自己畫的，要讀 color.card 等權杖）。"""
        flags = (
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(parent, flags)
        self._tokens = tokens
        self.setObjectName("BlochTip")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        # 半透明視窗，圓角外面才不會露出方形的底。代價：Qt 不會替半透明的頂層視窗畫樣式表的背景
        # （連最簡單的 QFrame 都一樣），所以底色與邊框改在 paintEvent 自己畫
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            space(None, 1.75), space(None, 1.75), space(None, 1.75), space(None, 2)
        )
        layout.setSpacing(space(None, 1.25))
        head = QHBoxLayout()
        head.setSpacing(space(None, 2.5))
        self.title = QLabel()
        self.title.setObjectName("BlochTipTitle")
        self.badge = QLabel()
        self.badge.setObjectName("BlochTipBadge")
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.badge)
        layout.addLayout(head)
        self._cell_row = QHBoxLayout()
        self._cell_row.setSpacing(3)
        layout.addLayout(self._cell_row)
        self._rows = QGridLayout()
        self._rows.setHorizontalSpacing(space(None, 2.5))
        self._rows.setVerticalSpacing(2)
        layout.addLayout(self._rows)
        self.cell_labels: list[tuple[QLabel, QLabel]] = []
        self.row_labels: list[tuple[QLabel, QLabel]] = []
        self.data: TipData | None = None

    def set_data(self, data: TipData) -> None:
        self.data = data
        self.title.setText(data.title)
        self.badge.setText(data.kind_text)
        self.badge.setProperty("qcsKind", data.kind)
        self.badge.style().unpolish(self.badge)  # 屬性變了，樣式要重新套用
        self.badge.style().polish(self.badge)
        self._clear(self._cell_row)
        self._clear(self._rows)
        self.cell_labels = []
        for axis, value in data.cells:
            cell = QFrame()
            cell.setObjectName("BlochTipCell")
            box = QVBoxLayout(cell)
            box.setContentsMargins(3, 3, 3, space(None, 1))
            box.setSpacing(0)
            axis_label = QLabel(axis)
            axis_label.setObjectName("BlochTipAxis")
            axis_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            value_label = QLabel(value)
            value_label.setObjectName("BlochTipValue")
            value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(axis_label)
            box.addWidget(value_label)
            self._cell_row.addWidget(cell, 1)
            self.cell_labels.append((axis_label, value_label))
        self.row_labels = []
        for i, (label, value) in enumerate(data.rows):
            left = QLabel(label)
            left.setObjectName("BlochTipRowLabel")
            right = QLabel(value)
            right.setObjectName("BlochTipRowValue")
            right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._rows.addWidget(left, i, 0)
            self._rows.addWidget(right, i, 1)
            self.row_labels.append((left, right))
        # 不用 adjustSize()：對頂層視窗它會把寬度撐到預設的最小值（約 200），比內容需要的寬很多
        self.resize(self.layout().sizeHint())

    def paintEvent(self, _event) -> None:
        tokens = self._tokens() if self._tokens is not None else None
        if not tokens:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius = float(tokens["radius.md"])
        painter.setPen(QPen(QColor(tokens["color.border-strong"]), 1))
        painter.setBrush(QColor(tokens["color.card"]))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def show_at(self, data: TipData, column: QRect, cursor: QPoint, bounds: QRect) -> None:
        self.set_data(data)
        self.move(place_tip(self.size(), column, cursor, bounds))
        if not self.isVisible():
            self.show()
            tokens = (self._tokens() if self._tokens is not None else None) or {}
            fade_popup(self, str(tokens.get("motion", "off")), response=0.12)
        self.raise_()

    def hideEvent(self, event) -> None:
        reset_interaction(self)  # 淡入到一半就收起來：下次要從頭淡入，不能停在半透明
        super().hideEvent(event)
