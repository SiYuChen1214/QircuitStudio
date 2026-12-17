"""逐步檢視的「檢查」分頁：條件式斷點與量子態斷言（階段 5f 第 2 批）。

狀態都在 `StepInspector`（app 層）；這裡只負責畫表格、收輸入、顯示即時的「看得懂／看不懂」。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.step_inspector import StepInspector
from qcs.core import bitorder
from qcs.core.analysis.reference import PLUS, ZERO
from qcs.core.inspector import IDEAL, NOISY, checks
from qcs.gui.metrics import space

ID_ROLE = Qt.ItemDataRole.UserRole + 2
CUSTOM = "text"  # 預期的態選單：自己寫


def _table(name: str, headers: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setObjectName(name)
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setShowGrid(False)
    table.setWordWrap(False)
    table.setTextElideMode(Qt.TextElideMode.ElideNone)  # 預期的態、條件要看得完整，窄了就左右捲
    table.setProperty("qcsRole", "inspect-table")
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    header.setMinimumSectionSize(64)
    header.setStretchLastSection(True)
    header.setHighlightSections(False)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    return table


class ChecksPage(QWidget):
    def __init__(self, ctx: AppContext, insp: StepInspector) -> None:
        super().__init__()
        self.ctx, self.insp = ctx, insp
        tr = ctx.tr
        self.setObjectName("InspectChecksPage")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(space(self.ctx, 1.5))

        # ── 斷點 ──
        v.addWidget(self._heading(tr("inspect.checks.breakpoints")))
        self.bp_table = _table(
            "InspectBreakpoints",
            [
                "",
                tr("inspect.checks.col.what"),
                tr("inspect.checks.col.state"),
                tr("inspect.checks.col.note"),
            ],
        )
        self.bp_table.itemChanged.connect(self._bp_toggled)
        v.addWidget(self.bp_table, 1)
        row = QHBoxLayout()
        self.bp_edit = QLineEdit()
        self.bp_edit.setObjectName("InspectConditionEdit")
        self.bp_edit.setPlaceholderText(tr("inspect.checks.condition.placeholder"))
        self.bp_edit.setClearButtonEnabled(True)
        self.bp_edit.textChanged.connect(self._preview_condition)
        self.bp_edit.returnPressed.connect(self._add_condition)
        row.addWidget(self.bp_edit, 1)
        self.bp_state = self._state_box("InspectConditionState")
        row.addWidget(self.bp_state)
        self.bp_add = QPushButton(tr("inspect.checks.add_condition"))
        self.bp_add.setObjectName("InspectAddCondition")
        self.bp_add.clicked.connect(self._add_condition)
        row.addWidget(self.bp_add)
        self.gate_button = QPushButton(tr("inspect.checks.gate_breakpoint"))
        self.gate_button.setObjectName("InspectGateBreakpoint")
        self.gate_button.setToolTip(tr("inspect.checks.gate_breakpoint.tip"))
        self.gate_button.clicked.connect(lambda: ctx.run_command("inspect.toggle_gate_breakpoint"))
        row.addWidget(self.gate_button)
        self.bp_remove = QPushButton(tr("inspect.checks.remove"))
        self.bp_remove.setObjectName("InspectRemoveBreakpoint")
        self.bp_remove.clicked.connect(self._remove_breakpoint)
        row.addWidget(self.bp_remove)
        v.addLayout(row)
        self.bp_message = self._message("InspectConditionMessage")
        v.addWidget(self.bp_message)

        # ── 斷言 ──
        v.addWidget(self._heading(tr("inspect.checks.assertions")))
        self.as_table = _table(
            "InspectAssertions",
            [
                "",
                tr("inspect.checks.col.step"),
                tr("inspect.checks.col.expected"),
                tr("inspect.checks.col.threshold"),
                tr("inspect.checks.col.fidelity"),
                tr("inspect.checks.col.result"),
            ],
        )
        self.as_table.itemChanged.connect(self._as_toggled)
        self.as_table.itemSelectionChanged.connect(self._as_selected)
        v.addWidget(self.as_table, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("inspect.checks.at_step")))
        self.as_step = QSpinBox()
        self.as_step.setObjectName("InspectAssertStep")
        self.as_step.setSuffix(tr("inspect.checks.step_suffix"))
        row.addWidget(self.as_step)
        self.as_preset = QComboBox()
        self.as_preset.setObjectName("InspectAssertPreset")
        for key, label in ((CUSTOM, "inspect.checks.preset.text"), (ZERO, "inspect.checks.preset.zero"),
                           (PLUS, "inspect.checks.preset.plus")):  # fmt: skip
            self.as_preset.addItem(tr(label), key)
        self.as_preset.currentIndexChanged.connect(self._preview_state)
        row.addWidget(self.as_preset)
        self.as_edit = QLineEdit()
        self.as_edit.setObjectName("InspectAssertEdit")
        self.as_edit.setPlaceholderText(tr("inspect.checks.state.placeholder"))
        self.as_edit.setClearButtonEnabled(True)
        self.as_edit.textChanged.connect(self._preview_state)
        self.as_edit.returnPressed.connect(self._add_assertion)
        row.addWidget(self.as_edit, 1)
        v.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("inspect.checks.col.threshold")))
        self.as_threshold = QDoubleSpinBox()
        self.as_threshold.setObjectName("InspectAssertThreshold")
        self.as_threshold.setRange(0.0, 1.0)
        self.as_threshold.setDecimals(3)
        self.as_threshold.setSingleStep(0.01)
        self.as_threshold.setValue(checks.DEFAULT_THRESHOLD)
        row.addWidget(self.as_threshold)
        self.as_state = self._state_box("InspectAssertState")
        row.addWidget(self.as_state)
        row.addStretch(1)
        self.as_add = QPushButton(tr("inspect.checks.add_assertion"))
        self.as_add.setObjectName("InspectAddAssertion")
        self.as_add.clicked.connect(self._add_assertion)
        row.addWidget(self.as_add)
        self.as_remove = QPushButton(tr("inspect.checks.remove"))
        self.as_remove.setObjectName("InspectRemoveAssertion")
        self.as_remove.clicked.connect(self._remove_assertion)
        row.addWidget(self.as_remove)
        v.addLayout(row)
        self.as_message = self._message("InspectAssertMessage")
        v.addWidget(self.as_message)
        self._building = False
        self._preview_condition()
        self._preview_state()

    # ── 建構輔助 ───────────────────────────────────────
    def _heading(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("qcsRole", "muted")
        return label

    def _message(self, name: str) -> QLabel:
        label = QLabel()
        label.setObjectName(name)
        label.setWordWrap(True)
        label.setProperty("qcsRole", "muted")
        return label

    def _state_box(self, name: str) -> QComboBox:
        box = QComboBox()
        box.setObjectName(name)
        box.addItem(self.ctx.tr("inspect.checks.state.ideal"), IDEAL)
        box.addItem(self.ctx.tr("inspect.checks.state.noisy"), NOISY)
        return box

    def _say(self, label: QLabel, text: str, error: bool = False) -> None:
        label.setText(text)
        label.setProperty("qcsRole", "error" if error else "muted")
        label.style().unpolish(label)
        label.style().polish(label)

    @property
    def _qubits(self) -> int:
        return self.ctx.document.model.num_qubits

    # ── 輸入的即時回饋 ─────────────────────────────────
    def _preview_condition(self) -> None:
        text = self.bp_edit.text().strip()
        self.bp_add.setEnabled(bool(text))
        if not text:
            self._say(self.bp_message, self.ctx.tr("inspect.checks.condition.hint"))
            return
        try:
            cond = checks.parse_condition(text, self._qubits)
        except ValueError as exc:
            self._say(self.bp_message, str(exc), error=True)
            self.bp_add.setEnabled(False)
            return
        self._say(self.bp_message, "✓ " + checks.describe_condition(cond))

    def _expected_args(self) -> tuple[str, str]:
        key = self.as_preset.currentData()
        if key == CUSTOM:
            return checks.EXPECTED_TEXT, self.as_edit.text().strip()
        return checks.EXPECTED_REF, key

    def _preview_state(self, *_args) -> None:
        custom = self.as_preset.currentData() == CUSTOM
        self.as_edit.setVisible(custom)
        kind, text = self._expected_args()
        ok = bool(text)
        if not ok:
            self._say(self.as_message, self.ctx.tr("inspect.checks.state.hint"))
        else:
            probe = checks.Assertion(0, None, kind, text)
            try:
                vector = checks.expected_vector(probe, self._qubits)
            except Exception as exc:  # 寫不通：白話訊息；其他例外（參考態不存在）也一樣當成寫不通
                self._say(self.as_message, str(exc), error=True)
                ok = False
            else:
                self._say(self.as_message, "✓ " + self._describe_vector(vector))
        self.as_add.setEnabled(ok)

    def _describe_vector(self, vector) -> str:
        n = self._qubits
        parts = []
        for index in bitorder.order(n):  # 依介面順序（最左邊是 q0）
            amp = vector[index]
            if abs(amp) > 1e-9:
                value = f"{amp.real:.3f}" if abs(amp.imag) < 1e-9 else f"({amp:.3f})"
                parts.append(f"{value}|{bitorder.label(index, n)}⟩")
        return " + ".join(parts[:6]) + (" …" if len(parts) > 6 else "")

    # ── 動作 ───────────────────────────────────────────
    def _add_condition(self) -> None:
        if not self.bp_add.isEnabled():
            return
        try:
            self.insp.add_condition(self.bp_edit.text(), self.bp_state.currentData())
        except ValueError as exc:
            self._say(self.bp_message, str(exc), error=True)
            return
        self.bp_edit.clear()

    def _remove_breakpoint(self) -> None:
        row = self.bp_table.currentRow()
        item = self.bp_table.item(row, 0) if row >= 0 else None
        if item is not None:
            self.insp.remove_breakpoint(item.data(ID_ROLE))

    def _add_assertion(self) -> None:
        if not self.as_add.isEnabled():
            return
        kind, text = self._expected_args()
        try:
            self.insp.add_assertion(
                self.as_step.value(), kind, text, self.as_threshold.value(),
                self.as_state.currentData(),
            )  # fmt: skip
        except ValueError as exc:
            self._say(self.as_message, str(exc), error=True)
            return
        self.as_edit.clear()

    def _remove_assertion(self) -> None:
        row = self.as_table.currentRow()
        item = self.as_table.item(row, 0) if row >= 0 else None
        if item is not None:
            self.insp.remove_assertion(item.data(ID_ROLE))

    def _bp_toggled(self, item: QTableWidgetItem) -> None:
        if not self._building and item.column() == 0:
            self.insp.update_breakpoint(
                item.data(ID_ROLE), enabled=item.checkState() == Qt.CheckState.Checked
            )

    def _as_toggled(self, item: QTableWidgetItem) -> None:
        if not self._building and item.column() == 0:
            self.insp.update_assertion(
                item.data(ID_ROLE), enabled=item.checkState() == Qt.CheckState.Checked
            )

    def _as_selected(self) -> None:
        """點一列斷言：游標跳到它檢查的那一步，就能看到那一步的狀態。"""
        if self._building:
            return
        row = self.as_table.currentRow()
        item = self.as_table.item(row, 1) if row >= 0 else None
        step = item.data(ID_ROLE) if item is not None else None
        if step is not None:
            self.insp.set_step(step)

    # ── 畫 ─────────────────────────────────────────────
    def refresh(self) -> None:
        insp = self.insp
        self._building = True
        try:
            self.as_step.setRange(0, max(insp.num_steps, 0))
            tl = insp.timeline
            usable_tl = tl if tl is not None and tl.revision == self.ctx.document.revision else None
            self._fill_breakpoints(usable_tl)
            self._fill_assertions()
            self.gate_button.setEnabled(insp.step >= 1)
        finally:
            self._building = False
        self._preview_condition()
        self._preview_state()
        self.bp_remove.setEnabled(self.bp_table.rowCount() > 0)
        self.as_remove.setEnabled(self.as_table.rowCount() > 0)

    def _check_item(self, item_id: int, enabled: bool) -> QTableWidgetItem:
        item = QTableWidgetItem()
        item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
                      | Qt.ItemFlag.ItemIsSelectable)  # fmt: skip
        item.setCheckState(Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked)
        item.setData(ID_ROLE, item_id)
        return item

    def _fill_breakpoints(self, tl) -> None:
        tr = self.ctx.tr
        table = self.bp_table
        table.setRowCount(len(self.insp.breakpoints))
        hit = self.insp.break_hit
        for row, bp in enumerate(self.insp.breakpoints):
            table.setItem(row, 0, self._check_item(bp.id, bp.enabled))
            what = checks.describe_breakpoint(bp, tl, self._qubits)
            if bp.kind == checks.KIND_GATE and tl is not None and bp.op_id is not None:
                step = tl.step_of_op(bp.op_id)
                if step is not None:
                    what += f"（{self.ctx.gate_full(tl.steps[step - 1].gate)}）"
            table.setItem(row, 1, QTableWidgetItem(what))
            table.setItem(row, 2, QTableWidgetItem(tr(f"inspect.checks.state.{bp.state}")))
            problem = checks.breakpoint_problem(bp, tl, self._qubits)
            note = tr(f"inspect.checks.problem.{problem}") if problem else ""
            if hit is not None and bp.id in hit.ids:
                note = tr("inspect.checks.stopped_here")
            table.setItem(row, 3, QTableWidgetItem(note))

    def _fill_assertions(self) -> None:
        tr = self.ctx.tr
        table = self.as_table
        results = self.insp.assertion_results()
        by_id = {a.id: r for a, r in results}
        table.setRowCount(len(self.insp.assertions))
        for row, a in enumerate(self.insp.assertions):
            r = by_id.get(a.id)
            table.setItem(row, 0, self._check_item(a.id, a.enabled))
            step = self.insp.step_of_op_id(a.op_id)
            step_item = QTableWidgetItem(str(step) if step is not None else "?")
            step_item.setData(ID_ROLE, step)
            table.setItem(row, 1, step_item)
            if a.expected_kind == checks.EXPECTED_REF:
                expected = tr(f"inspect.checks.preset.{a.expected}")
            else:
                expected = a.expected
            if a.state == NOISY:
                expected += f"  [{tr('inspect.checks.state.noisy')}]"
            table.setItem(row, 2, QTableWidgetItem(expected))
            table.setItem(row, 3, QTableWidgetItem(f"{a.threshold:g}"))
            fidelity = f"{r.fidelity:.6f}" if r is not None and r.fidelity is not None else "—"
            table.setItem(row, 4, QTableWidgetItem(fidelity))
            table.setItem(row, 5, QTableWidgetItem(self._result_text(r)))

    def _result_text(self, r: checks.AssertionResult | None) -> str:
        tr = self.ctx.tr
        if r is None:
            return tr("inspect.checks.result.pending")
        if r.reason is not None:
            return tr(f"inspect.checks.problem.{r.reason}")
        return (
            "✓ " + tr("inspect.checks.result.pass")
            if r.passed
            else "✗ " + tr("inspect.checks.result.fail")
        )


__all__ = ["ChecksPage"]
