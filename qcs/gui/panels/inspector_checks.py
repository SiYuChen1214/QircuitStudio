"""逐步檢視的「檢查」分頁：條件式斷點與量子態斷言（階段 5f 第 2 批）。

狀態都在 `StepInspector`（app 層）；這裡只負責畫表格、收輸入、顯示即時的「看得懂／看不懂」。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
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
from qcs.gui.widgets.data_table import MARK, NAME, NUMBER, TEXT, DataTable
from qcs.gui.widgets.flow_layout import FlowRow
from qcs.gui.widgets.strict_spin import StrictDoubleSpinBox, StrictSpinBox
from qcs.gui.widgets.styling import repolish

ID_ROLE = Qt.ItemDataRole.UserRole + 2
CUSTOM = "text"  # 預期的態選單：自己寫


class ChecksPage(QWidget):
    def __init__(self, ctx: AppContext, insp: StepInspector) -> None:
        super().__init__()
        self.ctx, self.insp = ctx, insp
        tr = ctx.tr
        self.setObjectName("InspectChecksPage")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(space(self.ctx, 1.5))

        # ── 斷點。標題列放「對表格做的事」，輸入列放「加入」：輸入框才有足夠的寬度 ──
        self.gate_button = QPushButton(tr("inspect.checks.gate_breakpoint"))
        self.gate_button.setObjectName("InspectGateBreakpoint")
        self.gate_button.setToolTip(tr("inspect.checks.gate_breakpoint.tip"))
        self.gate_button.clicked.connect(lambda: ctx.run_command("inspect.toggle_gate_breakpoint"))
        self.bp_remove = QPushButton(tr("inspect.checks.remove"))
        self.bp_remove.setObjectName("InspectRemoveBreakpoint")
        self.bp_remove.clicked.connect(self._remove_breakpoint)
        v.addWidget(
            self._heading(tr("inspect.checks.breakpoints"), self.gate_button, self.bp_remove)
        )
        self.bp_table = DataTable(
            ctx,
            "InspectBreakpoints",
            [
                ("", MARK),
                (tr("inspect.checks.col.what"), TEXT),
                (tr("inspect.checks.col.state"), TEXT),
                (tr("inspect.checks.col.note"), TEXT),
            ],
            stretch=3,
        )
        self.bp_table.setProperty("qcsRole", "inspect-table")
        self.bp_table.itemChanged.connect(self._bp_toggled)
        v.addWidget(self.bp_table, 1)
        row = FlowRow(spacing=space(self.ctx, 2))
        self.bp_edit = QLineEdit()
        self.bp_edit.setObjectName("InspectConditionEdit")
        self.bp_edit.setPlaceholderText(tr("inspect.checks.condition.placeholder"))
        self.bp_edit.setClearButtonEnabled(True)
        self.bp_edit.textChanged.connect(self._preview_condition)
        self.bp_edit.returnPressed.connect(self._add_condition)
        row.addWidget(self.bp_edit)
        self.bp_state = self._state_box("InspectConditionState")
        row.addWidget(self.bp_state)
        self.bp_add = QPushButton(tr("inspect.checks.add_condition"))
        self.bp_add.setObjectName("InspectAddCondition")
        self.bp_add.clicked.connect(self._add_condition)
        row.addWidget(self.bp_add)
        v.addWidget(row)
        self.bp_message = self._message("InspectConditionMessage")
        v.addWidget(self.bp_message)

        # ── 斷言 ──
        self.as_remove = QPushButton(tr("inspect.checks.remove"))
        self.as_remove.setObjectName("InspectRemoveAssertion")
        self.as_remove.clicked.connect(self._remove_assertion)
        v.addWidget(self._heading(tr("inspect.checks.assertions"), self.as_remove))
        self.as_table = DataTable(
            ctx,
            "InspectAssertions",
            [
                ("", MARK),
                (tr("inspect.checks.col.step"), NUMBER),
                (tr("inspect.checks.col.expected"), NAME),
                (tr("inspect.checks.col.threshold"), NUMBER),
                (tr("inspect.checks.col.fidelity"), NUMBER),
                (tr("inspect.checks.col.result"), TEXT),
            ],
            stretch=2,
        )
        self.as_table.setProperty("qcsRole", "inspect-table")
        self.as_table.itemChanged.connect(self._as_toggled)
        self.as_table.itemSelectionChanged.connect(self._as_selected)
        v.addWidget(self.as_table, 1)
        row = FlowRow(spacing=space(self.ctx, 2))
        row.addWidget(QLabel(tr("inspect.checks.at_step")))
        self.as_step = StrictSpinBox()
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
        row.addWidget(self.as_edit)
        v.addWidget(row)
        row = FlowRow(spacing=space(self.ctx, 2))
        row.addWidget(QLabel(tr("inspect.checks.col.threshold")))
        self.as_threshold = StrictDoubleSpinBox()
        self.as_threshold.setObjectName("InspectAssertThreshold")
        self.as_threshold.setRange(0.0, 1.0)
        self.as_threshold.setDecimals(3)
        self.as_threshold.setSingleStep(0.01)
        self.as_threshold.setValue(checks.DEFAULT_THRESHOLD)
        row.addWidget(self.as_threshold)
        self.as_state = self._state_box("InspectAssertState")
        row.addWidget(self.as_state)
        self.as_add = QPushButton(tr("inspect.checks.add_assertion"))
        self.as_add.setObjectName("InspectAddAssertion")
        self.as_add.clicked.connect(self._add_assertion)
        row.addWidget(self.as_add, Qt.AlignmentFlag.AlignRight)
        v.addWidget(row)
        self.as_message = self._message("InspectAssertMessage")
        v.addWidget(self.as_message)
        self._building = False
        self._preview_condition()
        self._preview_state()

    # ── 建構輔助 ───────────────────────────────────────
    def _heading(self, text: str, *buttons: QPushButton) -> FlowRow:
        """標題在左、按鈕在右。放不下時，按鈕整組換到下一行。"""
        label = QLabel(text)
        label.setProperty("qcsRole", "muted")
        group = QWidget()
        side = QHBoxLayout(group)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(space(self.ctx, 2))
        for button in buttons:
            side.addWidget(button)
        row = FlowRow(spacing=space(self.ctx, 2))
        row.addWidget(label)
        row.addWidget(group, Qt.AlignmentFlag.AlignRight)
        return row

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
        repolish(label)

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
        terms: list[tuple[int, str]] = []
        for index in bitorder.order(n):  # 依介面順序（最左邊是 q0）
            amp = complex(vector[index])
            if abs(amp) <= 1e-9:
                continue
            ket = f"|{bitorder.label(index, n)}⟩"
            if abs(amp.imag) < 1e-9:
                sign = -1 if amp.real < 0 else 1
                body = f"{abs(amp.real):.3f}{ket}"
            elif abs(amp.real) < 1e-9:
                sign = -1 if amp.imag < 0 else 1
                body = f"{abs(amp.imag):.3f}i{ket}"
            else:
                sign = 1
                im_sign = "+" if amp.imag >= 0 else "-"
                body = f"({amp.real:.3f}{im_sign}{abs(amp.imag):.3f}i){ket}"
            terms.append((sign, body))
        shown = terms[:6]
        out = ""
        for idx, (sign, body) in enumerate(shown):
            if idx == 0:
                out = f"-{body}" if sign < 0 else body
            else:
                out += f" - {body}" if sign < 0 else f" + {body}"
        return out + (" …" if len(terms) > 6 else "")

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
            with self.bp_table.filling():
                self._fill_breakpoints(usable_tl)
            with self.as_table.filling():
                self._fill_assertions()
            self.gate_button.setEnabled(insp.step >= 1)
        finally:
            self._building = False
        self._preview_condition()
        self._preview_state()
        self.bp_remove.setEnabled(self.bp_table.rowCount() > 0)
        self.as_remove.setEnabled(self.as_table.rowCount() > 0)

    def _fill_breakpoints(self, tl) -> None:
        tr = self.ctx.tr
        table = self.bp_table
        table.setRowCount(len(self.insp.breakpoints))
        hit = self.insp.break_hit
        for row, bp in enumerate(self.insp.breakpoints):
            table.put_check(row, 0, bp.enabled).setData(ID_ROLE, bp.id)
            what = checks.describe_breakpoint(bp, tl, self._qubits)
            if bp.kind == checks.KIND_GATE and tl is not None and bp.op_id is not None:
                step = tl.step_of_op(bp.op_id)
                if step is not None:
                    what += f"（{self.ctx.gate_full(tl.steps[step - 1].gate)}）"
            table.put(row, 1, what)
            table.put(row, 2, tr(f"inspect.checks.state.{bp.state}"))
            problem = checks.breakpoint_problem(bp, tl, self._qubits)
            note = tr(f"inspect.checks.problem.{problem}") if problem else ""
            if hit is not None and bp.id in hit.ids:
                note = tr("inspect.checks.stopped_here")
            table.put(row, 3, note)

    def _fill_assertions(self) -> None:
        tr = self.ctx.tr
        table = self.as_table
        results = self.insp.assertion_results()
        by_id = {a.id: r for a, r in results}
        table.setRowCount(len(self.insp.assertions))
        for row, a in enumerate(self.insp.assertions):
            r = by_id.get(a.id)
            table.put_check(row, 0, a.enabled).setData(ID_ROLE, a.id)
            step = self.insp.step_of_op_id(a.op_id)
            table.put(row, 1, str(step) if step is not None else "?").setData(ID_ROLE, step)
            if a.expected_kind == checks.EXPECTED_REF:
                expected = tr(f"inspect.checks.preset.{a.expected}")
            else:
                expected = a.expected
            if a.state == NOISY:
                expected += f"  [{tr('inspect.checks.state.noisy')}]"
            table.put(row, 2, expected)
            table.put(row, 3, f"{a.threshold:g}")
            fidelity = f"{r.fidelity:.6f}" if r is not None and r.fidelity is not None else "—"
            table.put(row, 4, fidelity)
            table.put(row, 5, self._result_text(r))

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
