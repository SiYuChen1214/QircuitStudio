"""逐步檢視的「最佳化」分頁：列出可抵消、可合併的相鄰閘（階段 5f 第 3 批）。

只提示、不自動改：點一列，畫布上那兩個閘會被選取高亮；按「套用」才改電路（可以 Undo）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.step_inspector import StepInspector
from qcs.core.inspector import optimize
from qcs.gui.metrics import space


class OptimizePage(QWidget):
    def __init__(self, ctx: AppContext, insp: StepInspector) -> None:
        super().__init__()
        self.ctx, self.insp = ctx, insp
        tr = ctx.tr
        self.setObjectName("InspectOptimizePage")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(space(ctx, 1.5))
        self.note = QLabel(tr("inspect.optimize.note"))
        self.note.setObjectName("InspectOptimizeNote")
        self.note.setProperty("qcsRole", "muted")
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("InspectHints")
        self.table.setHorizontalHeaderLabels(
            [
                tr("inspect.optimize.col.kind"),
                tr("inspect.optimize.col.what"),
                tr("inspect.optimize.col.steps"),
            ]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.table.setProperty("qcsRole", "inspect-table")
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setMinimumSectionSize(64)
        header.setStretchLastSection(True)
        header.setHighlightSections(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.itemSelectionChanged.connect(self._selected)
        v.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.empty = QLabel(tr("inspect.optimize.empty"))
        self.empty.setObjectName("InspectOptimizeEmpty")
        self.empty.setProperty("qcsRole", "muted")
        row.addWidget(self.empty, 1)
        self.apply_one = QPushButton(tr("inspect.optimize.apply_one"))
        self.apply_one.setObjectName("InspectOptimizeApply")
        self.apply_one.clicked.connect(lambda: ctx.run_command("inspect.optimize_selected"))
        row.addWidget(self.apply_one)
        self.apply_all = QPushButton(tr("inspect.optimize.apply_all"))
        self.apply_all.setObjectName("InspectOptimizeApplyAll")
        self.apply_all.clicked.connect(lambda: ctx.run_command("inspect.optimize_all"))
        row.addWidget(self.apply_all)
        v.addLayout(row)
        self._building = False

    def _selected(self) -> None:
        if self._building:
            return
        rows = self.table.selectionModel().selectedRows()
        self.insp.select_hint(rows[0].row() if rows else None)
        self.apply_one.setEnabled(self.insp.selected_hint is not None)

    def refresh(self) -> None:
        tr = self.ctx.tr
        model = self.ctx.document.model
        hints = self.insp.hints()
        self._building = True
        try:
            self.table.setRowCount(len(hints))
            for row, hint in enumerate(hints):
                kind = "cancel" if hint.kind == optimize.CANCEL else "merge"
                steps = [self.insp.step_of_op_id(i) for i in hint.op_ids]
                self.table.setItem(row, 0, QTableWidgetItem(tr(f"inspect.optimize.kind.{kind}")))
                self.table.setItem(row, 1, QTableWidgetItem(optimize.describe(hint, model)))
                self.table.setItem(
                    row, 2, QTableWidgetItem(tr("inspect.optimize.steps", a=steps[0], b=steps[1]))
                )
            selected = self.insp.selected_hint
            if selected is not None and selected < len(hints):
                self.table.selectRow(selected)
            else:
                self.insp.selected_hint = None
        finally:
            self._building = False
        self.empty.setText(
            tr("inspect.optimize.empty")
            if not hints
            else tr("inspect.optimize.count", n=len(hints))
        )
        self.apply_one.setEnabled(self.insp.selected_hint is not None)
        self.apply_all.setEnabled(bool(hints))
