"""結果旁的「執行紀錄」：這筆結果是用什麼設定與版本算出來的，可以整份複製。

完整模式直接顯示。入門模式先收起來，勾選 `toggle` 才展開（設定 `ui.beginner_record`，直方圖與數值
兩處共用）。`toggle` 由外層面板決定擺在哪裡，沒有放進版面時不能顯示，否則會變成獨立的小視窗。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.run_record import result_rows
from qcs.core.io.run_record import Rows
from qcs.gui.metrics import space
from qcs.gui.widgets.copy_feedback import flash_copied
from qcs.gui.widgets.layouts import discard_item


class RunRecordView(QWidget):
    refreshed = Signal()  # 內容或展開狀態更新完：外層要重算自己的高度

    def __init__(self, ctx: AppContext, *, beginner_only: bool = False) -> None:
        """beginner_only：只在入門模式出現（直方圖用；完整模式看數值分頁那一份就好）。"""
        super().__init__()
        self.setObjectName("RunRecord")
        self.ctx = ctx
        self._beginner_only = beginner_only
        self._rows: Rows = []
        self.toggle = QCheckBox(ctx.tr("record.show"))
        self.toggle.setObjectName("RunRecordToggle")
        self.toggle.setToolTip(ctx.tr("record.tip"))
        self.toggle.clicked.connect(lambda: ctx.run_command("view.toggle_run_record"))
        self.toggle.hide()

        self.heading = QLabel(ctx.tr("record.title"))
        self.heading.setProperty("qcsRole", "title")
        self.heading.setToolTip(ctx.tr("record.tip"))
        self.copy_button = QPushButton(ctx.tr("record.copy"))
        self.copy_button.setObjectName("RunRecordCopy")
        self.copy_button.clicked.connect(
            lambda: (ctx.run_command("record.copy"), flash_copied(self.copy_button, ctx))
        )
        head = QHBoxLayout()
        head.addWidget(self.heading)
        head.addStretch(1)
        head.addWidget(self.copy_button)
        self._grid = QGridLayout()
        self._grid.setHorizontalSpacing(space(ctx, 3))
        self._grid.setVerticalSpacing(space(ctx, 1))
        self._grid.setColumnStretch(1, 1)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(space(ctx, 2))
        outer.addLayout(head)
        outer.addLayout(self._grid)
        ctx.settings.changed.connect(self._on_setting_changed)
        self.hide()

    def _on_setting_changed(self, key: str) -> None:
        if key not in ("ui.mode", "ui.beginner_record"):
            return
        self.refresh()
        if key == "ui.beginner_record" and self.isVisible():
            QTimer.singleShot(0, self, self._reveal)  # 等外層依新的高度排好才捲得到

    def _reveal(self) -> None:
        """剛展開時把外層捲到紀錄的開頭。小視窗裡它整個在圖的下方，不捲過去會像按了沒有反應。"""
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            top = self.mapTo(area.widget(), QPoint(0, 0)).y()
            area.verticalScrollBar().setValue(top)

    def refresh(self) -> None:
        rows = result_rows(self.ctx)
        beginner = self.ctx.settings.get("ui.mode") == "beginner"
        available = bool(rows) and (beginner or not self._beginner_only)
        unfolded = not beginner or self.ctx.settings.get("ui.beginner_record")
        if rows != self._rows:
            self._rows = rows
            self._fill()
        self.toggle.setChecked(unfolded)
        self.toggle.setVisible(available and beginner)
        self.heading.setVisible(not beginner)  # 入門模式的勾選框已經寫著同樣的名稱
        self.setVisible(available and unfolded)
        self.refreshed.emit()

    def _fill(self) -> None:
        while self._grid.count():
            widget = discard_item(self._grid, 0)
            widget.hide()  # deleteLater 之前就不能再露出來
            widget.deleteLater()
        for row, (label, value) in enumerate(self._rows):
            for column, text in enumerate((label, value)):
                cell = QLabel(text)
                # 內容可能含外掛或專案檔帶來的文字：當成純文字，不解讀成 HTML
                cell.setTextFormat(Qt.TextFormat.PlainText)
                cell.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                if column == 0:
                    cell.setProperty("qcsRole", "muted")
                else:
                    cell.setObjectName("RunRecordValue")
                    cell.setWordWrap(True)
                    cell.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                self._grid.addWidget(cell, row, column)
                # Qt 要到下一輪事件才顯示剛加入的子元件，在那之前版面把它們的高度當成 0：
                # 整個面板會先縮再長回來，圖被壓扁、捲動位置也跟著跳掉
                cell.show()
