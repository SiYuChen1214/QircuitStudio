"""自訂功能區：挑哪些命令放進「常用 → 我的功能」、照什麼順序。

左邊是所有命令（可搜尋，包含選單裡沒有的），右邊是目前放進去的。按「確定」才寫進設定
`ribbon.custom`，功能區會立刻重建。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.gui.metrics import RIBBON_CUSTOM_BUTTON_MIN_WIDTH
from qcs.gui.motion import MotionDialog

ID_ROLE = Qt.ItemDataRole.UserRole


class RibbonCustomDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("RibbonCustomDialog")
        self.setWindowTitle(ctx.tr("ribbon.custom.title"))
        self.resize(640, 420)
        self._titles = {c.id: ctx.command_title(c).replace("&", "") for c in ctx.commands}

        root = QVBoxLayout(self)
        root.addWidget(QLabel(ctx.tr("ribbon.custom.hint")))
        row = QHBoxLayout()
        root.addLayout(row, 1)

        left = QVBoxLayout()
        row.addLayout(left, 1)
        left.addWidget(QLabel(ctx.tr("ribbon.custom.available")))
        self.search = QLineEdit()
        self.search.setPlaceholderText(ctx.tr("ribbon.custom.search"))
        self.search.textChanged.connect(self._filter)
        left.addWidget(self.search)
        self.available = QListWidget()
        self.available.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.available.itemDoubleClicked.connect(lambda _i: self.add_selected())
        left.addWidget(self.available, 1)

        middle = QVBoxLayout()
        middle.addStretch(1)
        # 用文字不用箭頭符號：箭頭字元在部分字型會被畫成亂碼般的小點
        self.add_button = QPushButton(ctx.tr("ribbon.custom.add"))
        self.remove_button = QPushButton(ctx.tr("ribbon.custom.remove"))
        self.up_button = QPushButton(ctx.tr("ribbon.custom.up"))
        self.down_button = QPushButton(ctx.tr("ribbon.custom.down"))
        for button, handler in (
            (self.add_button, self.add_selected),
            (self.remove_button, self.remove_selected),
            (self.up_button, lambda: self._move(-1)),
            (self.down_button, lambda: self._move(1)),
        ):
            button.setMinimumWidth(RIBBON_CUSTOM_BUTTON_MIN_WIDTH)
            button.clicked.connect(lambda _c=False, h=handler: h())
            middle.addWidget(button)
        middle.addStretch(1)
        row.addLayout(middle)

        right = QVBoxLayout()
        row.addLayout(right, 1)
        right.addWidget(QLabel(ctx.tr("ribbon.custom.chosen")))
        self.chosen = QListWidget()
        self.chosen.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.chosen.itemDoubleClicked.connect(lambda _i: self.remove_selected())
        right.addWidget(self.chosen, 1)

        self._saved = list(ctx.settings.get("ribbon.custom"))
        for cid in self._saved:
            if cid in self._titles:
                self._add_chosen(cid)
        self._fill_available()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ctx.tr("dialog.ok"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(ctx.tr("dialog.cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ── 清單 ────────────────────────────────────────────
    def chosen_ids(self) -> list[str]:
        return [self.chosen.item(i).data(ID_ROLE) for i in range(self.chosen.count())]

    def _add_chosen(self, cid: str) -> None:
        item = QListWidgetItem(self._titles[cid])
        item.setData(ID_ROLE, cid)
        self.chosen.addItem(item)

    def _fill_available(self) -> None:
        self.available.clear()
        taken = set(self.chosen_ids())
        for cmd in self.ctx.commands:
            if cmd.id in taken or cmd.id == "ribbon.customize":
                continue
            item = QListWidgetItem(self._titles[cmd.id])
            item.setData(ID_ROLE, cmd.id)
            item.setToolTip(cmd.id)
            self.available.addItem(item)
        self._filter(self.search.text())

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        for i in range(self.available.count()):
            item = self.available.item(i)
            haystack = f"{item.text()} {item.data(ID_ROLE)}".lower()
            item.setHidden(bool(needle) and needle not in haystack)

    def add_selected(self) -> None:
        for item in self.available.selectedItems():
            self._add_chosen(item.data(ID_ROLE))
        self._fill_available()

    def remove_selected(self) -> None:
        for item in self.chosen.selectedItems():
            self.chosen.takeItem(self.chosen.row(item))
        self._fill_available()

    def _move(self, delta: int) -> None:
        row = self.chosen.currentRow()
        target = row + delta
        if row < 0 or not 0 <= target < self.chosen.count():
            return
        item = self.chosen.takeItem(row)
        self.chosen.insertItem(target, item)
        self.chosen.setCurrentRow(target)

    def _with_unlisted(self, ids: list[str]) -> list[str]:
        """清單上看不到的命令（外掛暫時停用、安全模式）也要留著：放回原本前一個按鈕的後面。"""
        for i, cid in enumerate(self._saved):
            if cid not in self._titles:
                before = next((c for c in reversed(self._saved[:i]) if c in ids), None)
                ids.insert(0 if before is None else ids.index(before) + 1, cid)
        return ids

    def accept(self) -> None:
        self.ctx.settings.set("ribbon.custom", self._with_unlisted(self.chosen_ids()))
        super().accept()
