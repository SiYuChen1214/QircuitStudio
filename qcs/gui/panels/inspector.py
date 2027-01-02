"""閘屬性面板：修改選取的閘的參數（算式，可用 LaTeX），以及管理「具名參數」（一個數字輸入框）。

所有修改都是 Edit（SetParams／SetVariable／RemoveVariable），所以都能復原。
算式有問題時不彈視窗，直接在欄位下面顯示白話原因。
"""

from __future__ import annotations

import math

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from qcs.app.angles import DEG, UNITS, from_radian_text, to_radian_text
from qcs.app.context import AppContext
from qcs.app.edits import (
    RemoveVariable,
    SetCondition,
    SetMeasureTarget,
    SetParams,
    SetQubits,
    SetVariable,
)
from qcs.core.expr import ExprError, evaluate
from qcs.core.gates import GATES
from qcs.core.gates.custom import is_custom
from qcs.core.gates.matrix import can_show_matrix, format_matrix, operation_matrix
from qcs.core.model.circuit import MAX_CLBITS
from qcs.core.sim.scan import variable_unit
from qcs.gui.metrics import INSPECTOR_SLIDER_MIN_WIDTH, space
from qcs.gui.motion import enter
from qcs.gui.widgets.cards import Card
from qcs.gui.widgets.elided_label import ElidedLabel
from qcs.gui.widgets.field_state import set_field_state
from qcs.gui.widgets.flow_layout import FlowLayout
from qcs.gui.widgets.layouts import discard_item
from qcs.gui.widgets.notch_slider import NotchSlider, angle_domain
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.strict_spin import StrictSpinBox

SUGGESTED_NAMES = ("theta", "phi", "lam", "alpha", "beta", "gamma")


def param_labels(gate: str) -> list[str]:
    spec = GATES.get(gate)
    if spec is None or spec.num_params == 0:
        return []
    if spec.num_params == 3:
        return ["θ", "φ", "λ"]
    return ["φ"] if gate in ("p", "cp") else ["θ"]


def format_value(value: float) -> str:
    """數字框裡顯示的值：不要出現 1.0000000000002 這種浮點誤差。"""
    return f"{value:.6g}"


class _VariableRow(QWidget):
    """一個具名參數：名稱＋一個輸入框（可以寫數字或算式，例如 0.5、\\frac{\\pi}{3}）＋刪除。"""

    def __init__(self, panel: InspectorPanel, name: str, value: float) -> None:
        super().__init__()
        self.panel, self.name = panel, name
        row = QVBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(space(panel.ctx, 1))
        heading = QHBoxLayout()
        label = ElidedLabel(name)  # 名稱很長時縮略：照全名排的話，下面的滑桿和輸入框也跟著被切掉
        label.setObjectName("InspectorVariableName")
        self.edit = QLineEdit(format_value(value))
        self.edit.setObjectName(f"VariableEdit_{name}")
        # 刻度滑桿：每 π/4 一格，拖到附近會吸上去。拖動中只更新輸入框，放開才寫入（一次可以 Undo 的編輯）
        self.slider = NotchSlider(panel.ctx, major_every=2)
        self.slider.setObjectName(f"VariableSlider_{name}")
        self.slider.setMinimumWidth(INSPECTOR_SLIDER_MIN_WIDTH)
        self._fit_slider(value)
        remove = QPushButton(panel.ctx.tr("inspector.remove_variable"))
        remove.setObjectName("InspectorRemoveVariable")
        heading.addWidget(label, 1)
        heading.addWidget(remove)
        values = QHBoxLayout()
        values.setSpacing(space(panel.ctx, 2))
        values.addWidget(self.slider, 2)
        values.addWidget(self.edit, 1)
        row.addLayout(heading)
        row.addLayout(values)
        self.slider.previewed.connect(lambda v: self.edit.setText(format_value(v)))
        self.slider.committed.connect(lambda v: self.panel.commit_variable(name, v))
        self.edit.textChanged.connect(self._mark_invalid)
        self.edit.editingFinished.connect(lambda: self.panel.commit_variable_text(name, self.edit))
        self.edit.editingFinished.connect(self._sync_slider_from_edit)  # 打了數字，滑桿也移過去
        remove.clicked.connect(lambda: self.panel.remove_variable(name))

    def _fit_slider(self, value: float) -> None:
        degrees = self._unit() == "deg"
        if degrees:  # 閘裡寫 (theta)*pi/180：變數本身是度
            high = max(360.0, math.ceil(abs(value) / 180) * 180)
            low, notch = -high, 45.0
        else:
            low, high, notch = angle_domain(value)
        self.slider.set_domain(low, high, notch)
        self.slider.set_value_float(value)
        suffix = ".deg" if degrees else ""
        self.slider.setToolTip(self.panel.ctx.tr(f"inspector.slider.tip{suffix}"))
        self.edit.setToolTip(self.panel.ctx.tr(f"inspector.value.hint{suffix}"))
        self._fitted_unit = self._unit()

    def _unit(self) -> str:
        return variable_unit(self.panel.ctx.document.model, self.name)

    def refit_if_unit_changed(self) -> None:
        value = self.current_value()
        if value is not None and self._unit() != self._fitted_unit:
            self._fit_slider(value)

    def _mark_invalid(self) -> None:
        """打字當下就標紅框：只在「現在框裡的字」算不出來時。按 Enter 後退回原本的值，紅框也跟著拿掉
        （退回的值是好的，不能還是紅的）。"""
        try:
            evaluate(self.edit.text())
        except ExprError as exc:
            set_field_state(self.edit, "invalid", str(exc))
        else:
            set_field_state(self.edit, None)

    def _sync_slider_from_edit(self) -> None:
        value = self.current_value()
        if value is not None:
            self._fit_slider(value)

    def set_value(self, value: float) -> None:
        self.edit.setText(format_value(value))
        self._fit_slider(value)

    def current_value(self) -> float | None:
        try:
            return evaluate(self.edit.text())
        except ExprError:
            return None


class InspectorPanel(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("InspectorPanel")
        self.ctx = ctx
        # 空 tuple 當尚未繪製的標記；第一次 refresh 即使沒有選中閘，也要把參數欄位藏起來。
        self._shown: tuple | None = ()
        self._animated_op_id: int | None = None
        self.edits: list[QLineEdit] = []
        self._validate_timer = QTimer(self)
        self._validate_timer.setSingleShot(True)
        self._validate_timer.setInterval(350)
        self._validate_timer.timeout.connect(self._validate)
        self.rows: dict[str, _VariableRow] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="InspectorCard")
        outer.addWidget(card)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        scroll.setWidget(body)
        card.body.addWidget(scroll)
        self.fade = ScrollFade(scroll, ctx)
        v = QVBoxLayout(body)
        v.setContentsMargins(
            space(self.ctx, 3), space(self.ctx, 2), space(self.ctx, 3), space(self.ctx, 3)
        )
        v.setSpacing(0)
        gate_section = QFrame()
        gate_section.setObjectName("InspectorGateSection")
        gate_layout = QVBoxLayout(gate_section)
        gate_layout.setContentsMargins(0, 0, 0, space(self.ctx, 4.5))
        gate_layout.setSpacing(space(self.ctx, 2.5))

        # ── 選取的閘 ──
        self.gate_title = QLabel("")
        self.gate_title.setObjectName("InspectorGateTitle")
        self.gate_title.setProperty("qcsRole", "heading")
        self.empty_title = QLabel(ctx.tr("inspector.empty.title"))
        self.empty_title.setObjectName("InspectorEmptyTitle")
        self.gate_title.setWordWrap(True)
        self.empty_hint = QLabel(ctx.tr("inspector.empty.body"))
        self.empty_hint.setObjectName("InspectorEmptyHint")
        self.empty_hint.setProperty("qcsRole", "muted")
        self.empty_hint.setWordWrap(True)
        # 角度單位（弧度／度）：只影響「怎麼輸入、怎麼顯示」，電路裡一律存弧度
        self.unit_row = QWidget()
        unit_layout = QVBoxLayout(self.unit_row)
        unit_layout.setContentsMargins(0, 0, 0, 0)
        unit_layout.setSpacing(space(self.ctx, 1.25))
        unit_label = QLabel(ctx.tr("inspector.angle_unit"))
        unit_label.setObjectName("InspectorFieldLabel")
        unit_layout.addWidget(unit_label)
        self.unit_box = QComboBox()
        self.unit_box.setObjectName("AngleUnitBox")
        for unit in UNITS:
            self.unit_box.addItem(ctx.tr(f"edit.angle_unit.{unit}"), unit)
        self.unit_box.setCurrentIndex(self.unit_box.findData(ctx.settings.get("edit.angle_unit")))
        self.unit_box.currentIndexChanged.connect(self._unit_chosen)
        unit_layout.addWidget(self.unit_box)
        self.param_grid = QGridLayout()
        self.param_grid.setHorizontalSpacing(space(self.ctx, 2))
        self.param_grid.setVerticalSpacing(space(self.ctx, 1.25))
        self.param_grid.setColumnStretch(0, 1)
        self.param_hint = QLabel(ctx.tr("inspector.params.hint"))
        self.param_hint.setProperty("qcsRole", "muted")
        self.param_hint.setWordWrap(True)
        self.error = QLabel("")
        self.error.setProperty("qcsRole", "error")  # 和算不出來那一格的紅框同色
        self.error.setWordWrap(True)
        self.error.hide()
        for widget in (self.gate_title, self.empty_title, self.empty_hint):
            gate_layout.addWidget(widget)
        gate_layout.addWidget(self.unit_row)
        gate_layout.addLayout(self.param_grid)
        gate_layout.addWidget(self.param_hint)
        self.extra_box = QVBoxLayout()  # 測量的古典位元、位元數、條件（if）
        self.extra_box.setSpacing(space(self.ctx, 2))
        gate_layout.addLayout(self.extra_box)
        gate_layout.addWidget(self.error)
        self.matrix_toggle = QCheckBox(ctx.tr("inspector.show_matrix"))
        self.matrix_toggle.setObjectName("InspectorShowMatrix")
        self.matrix_toggle.setToolTip(ctx.tr("inspector.matrix_tip"))
        self.matrix_toggle.clicked.connect(lambda: ctx.run_command("view.toggle_gate_matrices"))
        gate_layout.addWidget(self.matrix_toggle)
        self.matrix_text: QPlainTextEdit | None = None
        self._matrix_box = QVBoxLayout()
        gate_layout.addLayout(self._matrix_box)
        v.addWidget(gate_section)

        # ── 具名參數 ──
        variables_section = QFrame()
        variables_section.setObjectName("InspectorVariablesSection")
        variables_layout = QVBoxLayout(variables_section)
        variables_layout.setContentsMargins(0, space(self.ctx, 4), 0, 0)
        variables_layout.setSpacing(space(self.ctx, 2.5))
        header = FlowLayout(spacing=space(self.ctx, 2))  # 英文的標題加按鈕比這一欄寬：放不下就換行
        title = QLabel(ctx.tr("inspector.variables"))
        title.setObjectName("InspectorVariablesTitle")
        title.setProperty("qcsRole", "heading")
        hint = self.var_hint = QLabel(ctx.tr("inspector.variables.hint"))
        hint.setObjectName("InspectorVariableHint")
        hint.setProperty("qcsRole", "muted")
        hint.setWordWrap(True)
        hint.setToolTip(ctx.tr("inspector.variables.hint.tip"))
        self.var_box = QVBoxLayout()
        self.var_box.setSpacing(space(self.ctx, 2.5))
        add = QPushButton(ctx.tr("inspector.add_variable"))
        add.setObjectName("AddVariableButton")
        add.clicked.connect(self.add_variable)
        self.add_button = add
        header.addWidget(title)
        header.addWidget(add)
        header.setAlignment(add, Qt.AlignmentFlag.AlignRight)
        variables_layout.addLayout(header)
        variables_layout.addWidget(hint)
        variables_layout.addLayout(self.var_box)
        v.addWidget(variables_section)
        v.addStretch(1)

        ctx.document.changed.connect(lambda _rev: self.refresh())
        ctx.selection.changed.connect(self.refresh)
        ctx.settings.changed.connect(self._on_setting_changed)
        ctx.qiskit_ready_changed.connect(self._refresh_matrix)
        self.refresh()

    # ── 角度單位 ───────────────────────────────────────
    @property
    def unit(self) -> str:
        return self.ctx.settings.get("edit.angle_unit")

    def _unit_chosen(self, _index: int) -> None:
        self.ctx.settings.set("edit.angle_unit", self.unit_box.currentData())

    def _on_setting_changed(self, key: str) -> None:
        if key in ("ui.mode", "ui.beginner_matrices"):
            self._refresh_matrix()
            return
        if key != "edit.angle_unit":
            return
        self.unit_box.blockSignals(True)
        self.unit_box.setCurrentIndex(self.unit_box.findData(self.unit))
        self.unit_box.blockSignals(False)
        self.refresh()  # 單位變了：輸入框的內容要換成另一種寫法（_shown 的鍵含單位，會重建）

    # ── 重畫 ───────────────────────────────────────────
    def _selected_op(self):
        ids = self.ctx.selection.ids
        if len(ids) != 1:
            return None
        op_id = next(iter(ids))
        for op in self.ctx.document.model.operations:
            if op.id == op_id:
                return op
        return None

    def refresh(self) -> None:
        self._refresh_gate()
        self._refresh_matrix()
        self._refresh_variables()

    def _refresh_matrix(self) -> None:
        # 具名參數可能改值，但閘的參數文字沒變。即使輸入框不用重建，矩陣仍要重算。
        ctx = self.ctx
        model = ctx.document.model
        op = self._selected_op() if ctx.settings.get("ui.mode") == "beginner" else None
        available = op is not None and ctx.qiskit_ready and can_show_matrix(model, op)
        self.matrix_toggle.setVisible(available)
        self.matrix_toggle.setChecked(ctx.settings.get("ui.beginner_matrices"))
        matrix = (
            operation_matrix(model, op) if available and self.matrix_toggle.isChecked() else None
        )
        if matrix is None:
            if self.matrix_text is not None:
                self.matrix_text.hide()
            return
        if self.matrix_text is None:
            self.matrix_text = QPlainTextEdit()
            self.matrix_text.setObjectName("InspectorMatrix")
            self.matrix_text.setAccessibleName(ctx.tr("canvas.matrix"))
            self.matrix_text.setReadOnly(True)
            self.matrix_text.setProperty("qcsRole", "code")
            self.matrix_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            self.matrix_text.setToolTip(ctx.tr("inspector.matrix_tip"))
            self._matrix_box.addWidget(self.matrix_text)
        self.matrix_text.setPlainText(format_matrix(matrix))
        self.matrix_text.show()
        self.matrix_text.setFixedHeight(
            self.matrix_text.fontMetrics().lineSpacing() * len(matrix) + space(ctx, 8)
        )

    def _refresh_gate(self) -> None:
        op = self._selected_op()
        model = self.ctx.document.model
        key = (
            None
            if op is None
            else (
                op.id, op.params, op.clbits, op.condition, len(op.qubits), model.num_qubits, self.unit,
            )
        )  # fmt: skip
        if key == self._shown:
            return  # 沒變：不要重建，免得打字打到一半被打斷
        self._shown = key
        self._clear_fields(self.param_grid)
        self._clear_fields(self.extra_box)
        self._validate_timer.stop()
        self.edits = []
        self.error.hide()
        has = op is not None
        self.empty_title.setVisible(not has)
        self.empty_hint.setVisible(not has)
        self.gate_title.setVisible(has)
        self.param_hint.setVisible(has and bool(op.params))
        self.unit_row.setVisible(has and bool(op.params))
        self.param_hint.setText(
            self.ctx.tr(
                "inspector.params.hint.deg" if self.unit == DEG else "inspector.params.hint"
            )
        )
        if not has:
            self._animated_op_id = None
            return
        spec = self.ctx.document.model.spec(op.gate)
        self.gate_title.setText(
            self.ctx.tr("gate.custom.title", name=spec.label)
            if is_custom(op.gate)
            else self.ctx.gate_full(op.gate)
        )
        if op.id != self._animated_op_id:
            self._animated_op_id = op.id
            enter(self.gate_title, self.ctx)
        self._build_extras(op)
        for row, (label, text) in enumerate(zip(param_labels(op.gate), op.params, strict=True)):
            caption = QLabel(label)
            caption.setObjectName("InspectorParamLabel")
            shown = from_radian_text(text, self.unit, model.variables)
            edit = QLineEdit(shown)
            edit.setProperty(
                "shown", shown
            )  # 沒改過的框，套用時保留電路裡原本的寫法（不因為單位換算悄悄改掉）
            edit.setObjectName(f"ParamEdit{row}")
            edit.setProperty("inspectorParam", True)
            edit.textChanged.connect(lambda _text, field=edit: self._schedule_validation(field))
            edit.editingFinished.connect(self._apply)
            suffix = QLabel("°" if self.unit == DEG else "rad")
            suffix.setObjectName("InspectorParamUnit")
            suffix.setProperty("qcsRole", "muted")
            self.param_grid.addWidget(caption, row * 2, 0)
            self.param_grid.addWidget(suffix, row * 2, 1, alignment=Qt.AlignmentFlag.AlignRight)
            self.param_grid.addWidget(edit, row * 2 + 1, 0, 1, 2)
            self.edits.append(edit)

    # ── 測量目標、位元數、條件 ──────────────────────────
    def _clear_fields(self, layout) -> None:
        for i in reversed(range(layout.count())):
            child = layout.itemAt(i).layout()
            if child is not None:
                self._clear_fields(child)
            if (widget := discard_item(layout, i)) is not None:
                # 選取已經改變。舊輸入框失焦時不能把 editingFinished 送到新閘。
                for field in (widget, *widget.findChildren(QWidget)):
                    field.blockSignals(True)
                    # 延遲刪除期間，依名稱查找也只能取得新欄位。
                    if field.objectName():
                        field.setObjectName("")
                widget.hide()
                widget.deleteLater()

    def _spin(self, low: int, high: int, value: int, name: str) -> QSpinBox:
        spin = StrictSpinBox()
        spin.setObjectName(name)
        spin.setRange(low, max(low, high))
        spin.setValue(value)
        spin.setKeyboardTracking(False)  # 打字打完才套用，不要每打一個數字就改一次電路
        return spin

    def _row(self, caption: str, widget: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        label = QLabel(caption)
        label.setWordWrap(True)  # 欄位窄時說明折成兩行，不要把整欄撐寬
        row.addWidget(label)
        row.addWidget(widget, 1)
        return row

    def _run(self, edit) -> None:
        try:
            self.ctx.document.execute(edit)
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()

    def _build_extras(self, op) -> None:
        tr = self.ctx.tr
        model = self.ctx.document.model
        spec = model.spec(op.gate)
        if spec is None:
            return
        if op.gate == "measure":
            spin = self._spin(0, MAX_CLBITS - 1, op.clbits[0], "MeasureTargetSpin")
            spin.valueChanged.connect(lambda v: self._run(SetMeasureTarget(op.id, v)))
            self.extra_box.addLayout(self._row(tr("inspector.measure.target"), spin))
        if spec.variable:
            extra = 1 if spec.all_but_last_controls else 0  # MCX 的目標不算在「控制位元數」裡
            key = "inspector.count.mcx" if extra else "inspector.count.barrier"
            spin = self._spin(
                spec.num_qubits - extra,
                model.num_qubits - extra,
                len(op.qubits) - extra,
                "CountSpin",
            )
            spin.valueChanged.connect(lambda v: self._resize(op, v + extra))
            self.extra_box.addLayout(self._row(tr(key), spin))
        if spec.conditionable:
            check = QCheckBox(tr("inspector.cond.enable"))
            check.setObjectName("ConditionCheck")
            check.setChecked(op.condition is not None)
            bit_spin = self._spin(
                0, MAX_CLBITS - 1, op.condition[0] if op.condition else 0, "ConditionBitSpin"
            )
            value_box = QComboBox()
            value_box.setObjectName("ConditionValueBox")
            value_box.addItem("0", 0)
            value_box.addItem("1", 1)
            value_box.setCurrentIndex(op.condition[1] if op.condition else 1)
            bit_spin.setEnabled(check.isChecked())
            value_box.setEnabled(check.isChecked())

            def apply(*_args) -> None:
                if not check.isChecked():
                    self._run(SetCondition(op.id, None))
                else:
                    cond = (bit_spin.value(), int(value_box.currentData()))
                    self._run(SetCondition(op.id, cond))

            check.toggled.connect(apply)
            bit_spin.valueChanged.connect(apply)
            value_box.currentIndexChanged.connect(apply)
            self.extra_box.addWidget(check)
            details = QWidget(self)  # 沒有啟用條件時整塊收起來，不佔位置
            details.setObjectName("ConditionDetails")
            details_layout = QVBoxLayout(details)
            details_layout.setContentsMargins(space(self.ctx, 4), space(self.ctx, 1), 0, 0)
            details_layout.setSpacing(space(self.ctx, 1.5))
            details_layout.addLayout(self._row(tr("inspector.cond.bit"), bit_spin))
            details_layout.addLayout(self._row(tr("inspector.cond.value"), value_box))
            self.extra_box.addWidget(details)
            details.setVisible(check.isChecked())
            check.toggled.connect(details.setVisible)

    def _resize(self, op, total: int) -> None:
        """改變 MCX／隔板作用的位元數：新增時取編號最小的空閒線；減少時拿掉最後一個。"""
        model = self.ctx.document.model
        spec = model.spec(op.gate)
        current = list(op.qubits)
        keep_target = spec.all_but_last_controls
        head, tail = (current[:-1], current[-1:]) if keep_target else (current, [])
        want = total - len(tail)
        if want > len(head):
            free = [q for q in range(model.num_qubits) if q not in current]
            head += free[: want - len(head)]
        else:
            head = head[:want]
        self._run(SetQubits(op.id, tuple(head + tail)))

    def _refresh_variables(self) -> None:
        variables = self.ctx.document.model.variables
        self.var_hint.setVisible(not variables)  # 已經有變數就不用再說明
        if list(variables) != list(self.rows):
            for row in self.rows.values():
                self.var_box.removeWidget(row)
                row.hide()
                row.deleteLater()
            self.rows = {}
            for name, value in variables.items():
                row = _VariableRow(self, name, value)
                self.var_box.addWidget(row)
                self.rows[name] = row
        else:
            for name, value in variables.items():
                self.rows[name].refit_if_unit_changed()
                shown = self.rows[name].current_value()
                if (shown is None or abs(shown - value) > 1e-9) and not self.rows[
                    name
                ].edit.hasFocus():
                    self.rows[name].set_value(value)

    # ── 閘的參數 ───────────────────────────────────────
    def _schedule_validation(self, edit: QLineEdit) -> None:
        set_field_state(edit, None)
        self.error.hide()
        self._validate_timer.start()

    def _parameter_error(self, text: str, exc: ExprError) -> str:
        stripped = text.rstrip().rstrip("°").rstrip()
        if stripped and stripped[-1] in "+-*/^×÷":
            return self.ctx.tr("inspector.params.error.operator", operator=stripped[-1])
        if stripped.count("(") > stripped.count(")"):
            return self.ctx.tr("inspector.params.error.closing")
        if stripped.count(")") > stripped.count("("):
            return self.ctx.tr("inspector.params.error.opening")
        return self.ctx.tr("inspector.params.error.example", reason=str(exc))

    def _validate(self) -> bool:
        """停下來或送出時，只在有錯的那一格說明原因；驗證不寫入電路。"""
        variables = self.ctx.document.model.variables
        first: str | None = None
        for edit in self.edits:
            try:
                evaluate(to_radian_text(edit.text(), self.unit, variables), variables)
            except ExprError as exc:
                reason = self._parameter_error(edit.text(), exc)
                set_field_state(edit, "invalid", reason)
                first = first or reason
            else:
                set_field_state(edit, None)
        if first is not None:
            self.error.setText(first)
            self.error.show()
            return False
        self.error.hide()
        return True

    def _apply(self) -> None:
        self._validate_timer.stop()
        op = self._selected_op()
        if op is None or not self.edits or not self._validate():
            return
        params = tuple(
            original
            if edit.text().strip() == edit.property("shown")
            else to_radian_text(edit.text(), self.unit, self.ctx.document.model.variables)
            for edit, original in zip(self.edits, op.params, strict=True)
        )
        if params == op.params:
            return
        try:
            self.ctx.document.execute(SetParams(op.id, params))
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()

    # ── 具名參數 ───────────────────────────────────────
    def add_variable(self) -> None:
        variables = self.ctx.document.model.variables
        name = next((n for n in SUGGESTED_NAMES if n not in variables), f"p{len(variables) + 1}")
        self.ctx.document.execute(SetVariable(name, 1.0))

    def commit_variable_text(self, name: str, edit: QLineEdit) -> None:
        """數字框輸入完成：算得出來就寫入；算不出來就顯示原因，並退回目前的值。"""
        current = self.ctx.document.model.variables.get(name)
        if current is not None and edit.text() == format_value(current):
            return  # 沒改過：顯示的是四捨五入後的寫法，寫回去會把 π/3 變成 1.0472
        try:
            value = evaluate(edit.text())
        except ExprError as exc:
            self.error.setText(str(exc))
            self.error.show()
            edit.setText(format_value(self.ctx.document.model.variables.get(name, 0.0)))
            return
        self.error.hide()
        self.commit_variable(name, value)
        edit.setText(format_value(self.ctx.document.model.variables.get(name, value)))

    def commit_variable(self, name: str, value: float) -> None:
        if abs(self.ctx.document.model.variables.get(name, math.nan) - value) < 1e-12:
            return
        try:
            self.ctx.document.execute(SetVariable(name, value))
        except ValueError as exc:
            self.ctx.report_error("inspector.variable", exc)

    def remove_variable(self, name: str) -> None:
        try:
            self.ctx.document.execute(RemoveVariable(name))
        except ValueError as exc:
            self.ctx.report_error("inspector.variable", exc)
