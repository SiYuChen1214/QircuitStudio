"""資料表：所有表格共用的字型、對齊與欄寬規則。

以前每個面板各自設定，同一個視窗裡就有三種數字字型、表頭一律置中而內容有的靠左有的靠右、
有的畫滿格線有的只有橫線。規則集中在這裡，新的表格（包括外掛的）直接用這個類別：

- **一種字型**：整張表用介面字型，數字改用等寬、等高的字形。比程式碼字型窄、和中文協調，小數點一樣上下對齊。
- **表頭跟著內容**：文字靠左、數字靠右、記號置中，表頭靠同一側。表頭的字級與顏色在樣式表
  （base.qss.tpl 的 `QHeaderView::section`）。
- **負號畫成 −（U+2212）**：和加號一樣寬。鍵盤上的 - 比較窄，複數的實部會對不齊。只改畫面
  （繪製器做的），`item.text()` 和複製出去的仍是 -，貼進 Python 或試算表才讀得懂。
- **欄寬跟著內容**：放得下就把多的寬度分給各欄。放不下時，名稱類的欄位（NAME）先縮短成「命令名…」，
  停著看得到全文；縮到最短還不夠，其餘的才左右捲動（右緣淡出提示）。數字不會被截成「0.7071…」。
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from PySide6.QtCore import QEvent, QModelIndex, QSignalBlocker, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QKeyEvent, QKeySequence, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QWidget,
)

from qcs.gui.widgets.anim import tokens_of
from qcs.gui.widgets.rounded_rows import DIM
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.styling import widget_style

TEXT, NAME, NUMBER, MARK = "text", "name", "number", "mark"
_ALIGN = {
    TEXT: Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
    NAME: Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
    NUMBER: Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
    MARK: Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
}


CELL_GAP = 3  # 格子裡的按鈕離上下分隔線多遠
# 名稱最短縮到原本的一半，再短就認不出是哪一個。特別長的名稱縮到 12 個字寬也認得出來
NAME_MIN_SHARE, NAME_MIN_EM = 0.5, 12


def _figures() -> QFont:
    """只指定數字的字形；字族與字級沒有指定，所以換主題時照樣跟著介面字型。"""
    font = QFont()
    for tag in ("lnum", "tnum"):
        font.setFeature(QFont.Tag(tag), 1)
    return font


class DataTable(QTableWidget):
    """columns 是每一欄的（欄名, 種類）。

    TEXT 靠左、NUMBER 靠右、MARK 置中（勾選框、✓✗）；NAME 是可以縮短的 TEXT（命令、檔名）。
    stretch：多的寬度全給這一欄；沒指定就平均分給每一欄。
    改完內容要呼叫 fit()，或者把整段放進 `with table.filling():`。"""

    def __init__(
        self,
        ctx: Any,
        name: str,
        columns: Sequence[tuple[str, str]] = (),
        *,
        stretch: int | None = None,
    ) -> None:
        super().__init__(0, 0)
        self.setObjectName(name)
        self._kinds: tuple[str, ...] = ()
        self._stretch = stretch
        self._natural: dict[int, int] = {}  # 每一欄（看得到的）至少要多寬
        self._samples: dict[int, str] = {}
        self._pad = self._inset = self._name_pad = 0
        self._name_px = 1
        self._rows_shown: tuple[int, bool] | None = None
        self._has_widgets = False
        self.setFont(_figures())
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setShowGrid(False)
        self.setWordWrap(False)  # 一列一行，不把列撐高
        self.verticalHeader().hide()
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)  # 寬度由 fit() 決定
        header.setMinimumSectionSize(1)
        self.set_columns(columns)
        self.restyle(tokens_of(ctx))
        ScrollFade(self, ctx, match_background=True, edge="right")  # 捲軸是隱藏的

    # ── 內容 ───────────────────────────────────────────
    def set_columns(self, columns: Sequence[tuple[str, str]]) -> None:
        self._kinds = tuple(kind for _label, kind in columns)
        self.setColumnCount(len(columns))
        for column, (label, kind) in enumerate(columns):
            item = QTableWidgetItem(label)
            item.setTextAlignment(_ALIGN[kind])
            self.setHorizontalHeaderItem(column, item)

    def put(self, row: int, column: int, text: str, *, dim: bool = False) -> QTableWidgetItem:
        """放一格。dim：淡一階（停用的項目）。回傳的項目可以再加提示、顏色或自己的資料。"""
        item = QTableWidgetItem(text)
        item.setTextAlignment(_ALIGN[self._kinds[column]])
        if dim:
            item.setData(DIM, True)
        self.setItem(row, column, item)
        return item

    def put_check(self, row: int, column: int, on: bool) -> QTableWidgetItem:
        """放一個勾選框。勾選改變時表格會發 itemChanged。"""
        item = self.put(row, column, "")
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        return item

    def put_widget(self, row: int, column: int, widget: QWidget) -> None:
        """在格子裡放按鈕之類的元件。那一列會長到放得下它。"""
        cell = QWidget()  # 格子裡的元件會被拉成和格子一樣高，外面包一層才留得住上下的空隙
        box = QHBoxLayout(cell)
        box.setContentsMargins(0, CELL_GAP, 0, CELL_GAP + 1)  # 底下多的 1 px 是分隔線
        box.addWidget(widget)
        self.setCellWidget(row, column, cell)
        self._has_widgets = True

    @contextmanager
    def filling(self) -> Iterator[None]:
        """填完一整頁再量一次欄寬。填的途中不發訊號，選取的處理函式才不會收到填到一半的表。"""
        with QSignalBlocker(self):
            yield
            self.fit()

    # ── 欄寬 ───────────────────────────────────────────
    def reserve(self, column: int, sample: str) -> None:
        """這一欄至少容得下 sample。數字會一直變的表（逐步播放）用它，欄寬才不會跟著正負號跳動。"""
        self._samples[column] = sample.replace("-", "−")

    def fit(self) -> None:
        """重新量每一欄要多寬。放不下就能左右捲動，還有剩就分掉。"""
        metrics, names = QFontMetricsF(self.font()), QFontMetricsF(self._name_font())
        margin = widget_style(self).pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, self)
        margin += 1
        widgets = self._fit_widgets() if self._has_widgets else {}
        self._natural = {}
        for c in range(self.columnCount()):
            if self.isColumnHidden(c):
                continue
            sample = metrics.horizontalAdvance(self._samples.get(c, "")) + 2 * (self._pad + margin)
            name = names.horizontalAdvance(self.horizontalHeaderItem(c).text())
            needed = math.ceil(max(sample, name + 2 * self._name_pad, widgets.get(c, 0)))
            self._natural[c] = max(self.sizeHintForColumn(c), needed)
        self._spread()

    def _fit_widgets(self) -> dict[int, int]:
        """把放了元件的列撐高，回傳放了元件的欄各要多寬。"""
        widths: dict[int, int] = {}
        for row in range(self.rowCount()):
            for c in range(self.columnCount()):
                cell = self.cellWidget(row, c)
                if cell is None:
                    continue
                for widget in cell.findChildren(QWidget):
                    widget.ensurePolished()  # 還沒顯示過的元件沒套樣式表，量到的大小不對
                cell.layout().invalidate()
                hint = cell.sizeHint()
                self.setRowHeight(row, max(self.rowHeight(row), hint.height()))
                widths[c] = max(widths.get(c, 0), hint.width() + 2 * self._pad)
        return widths

    def _name_font(self) -> QFont:
        """欄名真正畫出來的字型（`QHeaderView::section`）。sectionSizeHint 量的是內文字級，會多留兩成。"""
        font = QFont(self.font())
        font.setPixelSize(self._name_px)
        font.setWeight(QFont.Weight.Medium)
        return font

    def _spread(self) -> None:
        """多的寬度平均分給每一欄，或全給 stretch 指定的那一欄；不夠的從 NAME 欄拿。"""
        if not self._natural:
            return
        takers = [self._stretch] if self._stretch in self._natural else list(self._natural)
        spare = self.viewport().width() - sum(self._natural.values())
        if spare < 0:
            takers = [c for c in self._natural if self._kinds[c] == NAME]
        share, extra = divmod(spare, max(len(takers), 1))
        gain = {c: share + (i < extra) for i, c in enumerate(takers)}
        longest = NAME_MIN_EM * self.fontInfo().pixelSize()
        header = self.horizontalHeader()
        for c, width in self._natural.items():
            shortest = min(round(width * NAME_MIN_SHARE), longest)  # 還放不下的部分左右捲動
            header.resizeSection(c, max(width + gain.get(c, 0), shortest))

    # ── 高度 ───────────────────────────────────────────
    def height_for(self, rows: int) -> int:
        """露出表頭和 rows 列要多高。"""
        row = self.verticalHeader().defaultSectionSize()
        return self.horizontalHeader().sizeHint().height() + rows * row + 2 * self._inset

    def show_rows(self, rows: int, *, exactly: bool = False) -> None:
        """至少（exactly：剛好）露出 rows 列。換字級時跟著變高，不會切掉最後一列。"""
        self._rows_shown = (rows, exactly)
        self.setMinimumHeight(self.height_for(rows))
        if exactly:
            self.setMaximumHeight(self.height_for(rows))

    # ── 外觀 ───────────────────────────────────────────
    def restyle(self, tokens: Mapping[str, Any]) -> None:
        """換主題、字級或密度時由主題引擎呼叫。"""
        self._pad, self._inset = int(tokens["table.pad"]), int(tokens["inset.lg"])
        self._name_pad, self._name_px = int(tokens["table.head-pad"]), int(tokens["font.size.sm"])
        self.verticalHeader().setDefaultSectionSize(int(tokens["table.row"]))
        self._measure()

    def _measure(self) -> None:
        self.fit()
        if self._rows_shown is not None:
            rows, exactly = self._rows_shown
            self.show_rows(rows, exactly=exactly)

    # ── 事件 ───────────────────────────────────────────
    def _selected_rows(self) -> list[int]:
        """Ctrl+C 要複製哪幾列。不能選取的表格（「比較」）點了只有藍色外框，就用外框那一列。"""
        if self.selectionMode() == QAbstractItemView.SelectionMode.NoSelection:
            row = self.currentRow()
            return [row] if row >= 0 else []
        model = self.selectionModel()
        if model is None:
            return []
        return sorted({index.row() for index in model.selectedIndexes()})

    def selected_rows_tsv(self) -> str:
        """把選取列的顯示欄位文字組成 Tab 分隔（TSV）文字；沒有選取列時回傳空字串。"""
        rows = self._selected_rows()
        if not rows:
            return ""
        visible = [c for c in range(self.columnCount()) if not self.isColumnHidden(c)]
        lines = []
        for row in rows:
            cells = []
            for column in visible:
                item = self.item(row, column)
                cells.append("" if item is None else item.text())
            lines.append("\t".join(cells))
        return "\n".join(lines)

    def copy_selected_rows(self) -> bool:
        """將選取列複製成 TSV 到剪貼簿；沒有選取列時回傳 False。"""
        text = self.selected_rows_tsv()
        if not text:
            return False
        QApplication.clipboard().setText(text)
        return True

    def event(self, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and event.matches(QKeySequence.StandardKey.Copy)
            and bool(self._selected_rows())
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """空白鍵勾選這一列；Ctrl+C 複製選取列為 TSV。"""
        if event.matches(QKeySequence.StandardKey.Copy) and self.copy_selected_rows():
            event.accept()
            return
        row = self.currentRow()
        if event.key() == Qt.Key.Key_Space and row >= 0:
            for column in range(self.columnCount()):
                item = self.item(row, column)
                if item is not None and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    on = item.checkState() == Qt.CheckState.Checked
                    item.setCheckState(Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)
                    return
        super().keyPressEvent(event)

    def viewportEvent(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            index = self.indexAt(event.pos())
            if index.isValid() and not index.data(Qt.ItemDataRole.ToolTipRole):
                short = self.sizeHintForIndex(index).width() > self.columnWidth(index.column())
                text = index.data() if short else ""
                QToolTip.showText(event.globalPos(), text, self, self.visualRect(index))
                return True
        return super().viewportEvent(event)

    def currentChanged(self, current: QModelIndex, previous: QModelIndex) -> None:
        super().currentChanged(current, previous)
        self.viewport().update()  # 焦點外框是整列的，Qt 只重畫換過的那兩格

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._spread()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._measure()  # 顯示之前樣式表還沒套上，量到的大小可能不對


__all__ = ["MARK", "NAME", "NUMBER", "TEXT", "DataTable"]
