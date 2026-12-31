"""哈密頓量、能階掃描與時間演化；數值工作交由背景行程。"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from qcs.app.edits import ReplaceCircuit
from qcs.app.paths import free_path
from qcs.app.physics_model import model_of
from qcs.core import bitorder
from qcs.core.analysis.pauli_expr import MAX_TERMS, MAX_TEXT
from qcs.core.io.exports import write_csv
from qcs.core.io.migrations import V8_MAX_MODEL_QUBITS
from qcs.core.model.circuit import MAX_QUBITS as CANVAS_MAX_QUBITS
from qcs.core.physics.hamiltonian import (
    MAX_MPS_QUBITS,
    MAX_QUBITS,
    MODELS,
    HamiltonianSpec,
    preview_terms,
)
from qcs.core.physics.mps import (
    DEFAULT_MPS_MAX_BOND_DIMENSION,
    DEFAULT_MPS_TRUNCATION_THRESHOLD,
    MAX_MPS_BOND_DIMENSION,
    MpsEvolutionResult,
)
from qcs.core.physics.service import ModelRequest, calculate
from qcs.core.sim.service import SimCancelled
from qcs.core.sim.worker import WorkerError, WorkerProcess
from qcs.gui.metrics import MODEL_FIGURE_MIN_HEIGHT, space
from qcs.gui.widgets.flow_layout import FlowLayout
from qcs.gui.widgets.mpl_view import FigureView
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.strict_spin import StrictDoubleSpinBox, StrictSpinBox
from qcs.gui.widgets.visible_height import VisibleHeight

if TYPE_CHECKING:
    from qcs.app.context import AppContext

_JOBS: set[PhysicsJob] = set()
_MAX_SUBSYSTEM_TEXT = 64
# 面板的標題已經寫了「模型」，按鈕不必再寫一次：多佔一列，曲線就少一列的高度
BUTTON_TEXT = {"export": "numbers.export_csv", "cancel": "scan.cancel"}
_MPS_TRUNCATION_PRESETS: tuple[tuple[str, float], ...] = (
    ("1e-14", 1e-14),
    ("1e-12", 1e-12),
    ("1e-10", 1e-10),
    ("1e-8", 1e-8),
    ("1e-6", 1e-6),
    ("0", 0.0),
)


def _fmt_csv(value: float) -> str:
    """CSV 數字格式：消除 -0.0，避免匯出出現 -0。"""
    text = f"{float(value) + 0.0:.15g}"
    return "0" if text == "-0" else text


def _model_row(spec: HamiltonianSpec) -> list[str]:
    """記錄實際計算的模型，不匯出隱藏欄位中其他模型的草稿。"""
    row = ["# model", f"kind={spec.kind}"]
    if spec.kind == "custom":
        return [*row, f"expression={spec.expression}"]
    row.extend((f"J={spec.J}", f"h={spec.h}", f"periodic={str(spec.periodic).lower()}"))
    if spec.kind in ("cluster", "longitudinal"):
        row.append(f"g={spec.g}")
    return row


def wait_for_model_jobs() -> None:
    for job in tuple(_JOBS):
        job.requestInterruption()
    for job in tuple(_JOBS):
        job.wait(7000)


class PhysicsJob(QThread):
    result = Signal(str, int, object)
    failed = Signal(int, object)
    cancelled = Signal(int)
    USE_PROCESS = True

    def __init__(self, request: ModelRequest, version: int) -> None:
        super().__init__()
        self.request, self.version = request, version

    def run(self) -> None:
        worker = None
        try:
            if self.USE_PROCESS:
                worker = WorkerProcess(warm=False)
                value = worker.run_blocking(
                    "qcs.core.physics.service:calculate",
                    (self.request,),
                    cancelled=self.isInterruptionRequested,
                )
            else:
                value = calculate(self.request, cancelled=self.isInterruptionRequested)
            if self.isInterruptionRequested():
                self.cancelled.emit(self.version)
            else:
                self.result.emit(self.request.kind, self.version, value)
        except SimCancelled:
            self.cancelled.emit(self.version)
        except Exception as exc:
            self.failed.emit(self.version, exc)
        finally:
            if worker is not None:
                worker.stop()


class ModelPanel(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("ModelPanel")
        self.ctx = ctx
        self.store = model_of(ctx)
        self._job: PhysicsJob | None = None
        self._version = 0
        self._figure = None
        self._curve = None
        self._rows: list[list[str]] = []
        self._loading = False
        self._auto_h_adjusted = False
        self._adjusting_preset = False
        self._committing = False
        tr = ctx.tr
        ctx.services["phase8_model_panel"] = self
        app = QApplication.instance()
        if app is not None and not app.property("qcsModelCleanupBound"):
            app.aboutToQuit.connect(wait_for_model_jobs)
            app.setProperty("qcsModelCleanupBound", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setObjectName("ModelScroll")
        self.status = QLabel(tr("physics.idle"))
        self.status.setObjectName("ModelStatus")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        layout.addWidget(scroll)
        self._scroll = scroll
        self.fade = ScrollFade(scroll, ctx)  # 下面還有內容時，底緣淡出提示
        body = QWidget()
        scroll.setWidget(body)
        outer = QVBoxLayout(body)
        outer.setSpacing(space(ctx, 2))
        self.status.setContentsMargins(outer.contentsMargins().left(), 0, 0, 0)  # 和按鈕對齊
        self.buttons: dict[str, QPushButton] = {}
        buttons = FlowLayout(spacing=space(ctx, 1))
        outer.addLayout(buttons)
        for action in ("ground", "scan", "entropy", "circuit", "export", "cancel"):
            button = QPushButton(tr(BUTTON_TEXT.get(action, f"physics.action.{action}")))
            button.setObjectName(f"ModelAction{action.title()}")
            button.setToolTip(tr(f"physics.action.{action}.tip"))
            button.clicked.connect(lambda _checked=False, a=action: ctx.run_command(f"physics.{a}"))
            self.buttons[action] = button
            buttons.addWidget(button)
        self.mps_notice = QLabel(tr("physics.mps.notice"))
        self.mps_notice.setObjectName("ModelMpsNotice")
        self.mps_notice.setProperty("qcsRole", "muted")
        self.mps_notice.setWordWrap(True)
        self.mps_notice.setTextFormat(Qt.TextFormat.PlainText)
        outer.addWidget(self.mps_notice)
        self.chart = QVBoxLayout()
        outer.addLayout(self.chart)
        form = self._form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        outer.addLayout(form)
        self.kind = QComboBox()
        for key in MODELS:
            self.kind.addItem(tr(f"physics.kind.{key}"), key)
        self.qubits = self._integer(1, MAX_MPS_QUBITS, 4)
        self.j = self._number(1)
        self.h = self._number(1)
        self.g = self._number(1)
        self.periodic = QCheckBox(tr("physics.periodic"))
        self._precision_errors: dict[QDoubleSpinBox, str] = {}
        self.expr = QLineEdit()
        # 多留一字才分得出超長貼上和剛好達到上限，避免把截斷的前綴當成有效輸入。
        self.expr.setMaxLength(MAX_TEXT + 1)
        self.expr.setPlaceholderText(r"-Z_0 Z_1 - 0.5\,X_0")
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumBlockCount(MAX_TERMS)
        self.preview.setMaximumHeight(self.fontMetrics().lineSpacing() * 5)
        for key, widget in (
            ("kind", self.kind),
            ("qubits", self.qubits),
            ("j", self.j),
            ("h", self.h),
            ("g", self.g),
            ("boundary", self.periodic),
            ("expression", self.expr),
            ("terms", self.preview),
        ):
            widget.setObjectName(f"Model{key.title()}")
            form.addRow(tr(f"physics.field.{key}"), widget)

        self.parameter = QComboBox()
        self.parameter.addItems(["h", "J", "g"])
        self.start_at = self._number(0)
        self.stop = self._number(2)
        self.samples = self._integer(2, 101, 21)
        self.levels = self._integer(1, 24, 3)
        self.method = QComboBox()
        for key in ("exact", "lie", "suzuki", "mps"):
            self.method.addItem(tr(f"physics.method.{key}"), key)
        self.steps = self._integer(1, 128, 8)
        self.mps_chi = self._integer(1, MAX_MPS_BOND_DIMENSION, DEFAULT_MPS_MAX_BOND_DIMENSION)
        self.mps_truncation = QComboBox()
        for label, value in _MPS_TRUNCATION_PRESETS:
            self.mps_truncation.addItem(label, value)
        default_trunc_idx = self.mps_truncation.findData(DEFAULT_MPS_TRUNCATION_THRESHOLD)
        if default_trunc_idx >= 0:
            self.mps_truncation.setCurrentIndex(default_trunc_idx)
        self.initial = QLineEdit()
        self.initial.setMaxLength(MAX_MPS_QUBITS + 1)
        self.initial.setPlaceholderText(tr("physics.initial_hint"))
        self.subsystem = QLineEdit("0")
        self.subsystem.setMaxLength(_MAX_SUBSYSTEM_TEXT + 1)
        for key, widget in (
            ("parameter", self.parameter),
            ("start", self.start_at),
            ("stop", self.stop),
            ("samples", self.samples),
            ("levels", self.levels),
            ("method", self.method),
            ("steps", self.steps),
            ("mps_chi", self.mps_chi),
            ("mps_truncation", self.mps_truncation),
            ("initial", self.initial),
            ("subsystem", self.subsystem),
        ):
            widget.setObjectName(f"Model{''.join(part.title() for part in key.split('_'))}")
            form.addRow(tr(f"physics.field.{key}"), widget)

        for widget in (self.kind, self.qubits, self.j, self.h, self.g, self.periodic, self.expr):
            if isinstance(widget, QComboBox):
                signal = widget.currentIndexChanged
            elif isinstance(widget, QCheckBox):
                signal = widget.toggled
            elif isinstance(widget, QLineEdit):
                signal = widget.textChanged
            else:
                signal = widget.valueChanged
            signal.connect(self._on_model_edited)
        for widget in (
            self.parameter,
            self.start_at,
            self.stop,
            self.samples,
            self.levels,
            self.method,
            self.steps,
            self.mps_chi,
            self.mps_truncation,
            self.initial,
            self.subsystem,
        ):
            if isinstance(widget, QComboBox):
                signal = widget.currentIndexChanged
            elif isinstance(widget, QLineEdit):
                signal = widget.textChanged
            else:
                signal = widget.valueChanged
            signal.connect(self._invalidate)
        self.kind.currentIndexChanged.connect(self._preset_defaults)
        self.destroyed.connect(self.store.changed.connect(self._load))
        self.destroyed.connect(ctx.document.changed.connect(self._document_changed))
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(self._redraw)
        self._document_version = ctx.document.revision
        self._load()

    @staticmethod
    def _number(value: float) -> QDoubleSpinBox:
        control = StrictDoubleSpinBox()
        control.setRange(-10000, 10000)
        control.setDecimals(6)
        control.setValue(value)
        return control

    @staticmethod
    def _integer(lo: int, hi: int, value: int) -> QSpinBox:
        control = StrictSpinBox()
        control.setRange(lo, hi)
        control.setValue(value)
        return control

    def _spec(self) -> HamiltonianSpec:
        kind = str(self.kind.currentData())
        expression = self.expr.text()
        if kind != "custom" and len(expression) > MAX_TEXT:
            # 切回內建模型時，不讓隱藏的無效草稿覆寫先前的自訂式子。
            expression = (self.store.spec or HamiltonianSpec()).expression
        return HamiltonianSpec(
            kind,
            self.qubits.value(),
            self.j.value(),
            self.h.value(),
            self.g.value(),
            self.periodic.isChecked(),
            expression,
        )

    def _load(self) -> None:
        if self._committing:
            return
        spec = self.store.spec or HamiltonianSpec()
        self._auto_h_adjusted = False  # 只記錄目前未重新載入的模型之自動調整
        self._loading = True
        self.kind.setCurrentIndex(self.kind.findData(spec.kind))
        self.qubits.setValue(spec.qubits)
        if spec.qubits > MAX_QUBITS:
            self.method.setCurrentIndex(self.method.findData("mps"))
        self._precision_errors.clear()
        for name, field, value in (
            ("j", self.j, spec.J),
            ("h", self.h, spec.h),
            ("g", self.g, spec.g),
        ):
            # 不讓原本的六位小數與 ±10000 上限改寫從專案讀進來的係數。
            decimals = -Decimal(str(value)).as_tuple().exponent
            field.setDecimals(max(6, min(323, decimals)))
            field.setRange(min(-10000, value), max(10000, value))
            field.setValue(value)
            if field.value() != value:
                self._precision_errors[field] = self.ctx.tr(
                    "physics.precision_error",
                    field=self.ctx.tr(f"physics.field.{name}"),
                    value=str(value),
                )
        self.periodic.setChecked(spec.periodic)
        self.expr.setText(spec.expression)
        self._loading = False
        self._invalidate()
        self._save_preview(commit=False)

    def _document_changed(self, revision: int) -> None:
        if revision != self._document_version:
            self._document_version = revision
            self._invalidate()

    def _preset_defaults(self) -> None:
        if self._loading:
            return
        kind = self.kind.currentData()
        if kind == "longitudinal" and self.h.value() == 1:
            # 與論文中使用的橫場幅度一致；使用者已手改時不覆寫。
            self._adjusting_preset = True
            try:
                self.h.setValue(0.7)
                self._auto_h_adjusted = True
            finally:
                self._adjusting_preset = False
            self.status.setText(self.ctx.tr("physics.longitudinal_h_adjusted"))
        elif kind != "longitudinal" and self._auto_h_adjusted and abs(self.h.value() - 0.7) < 1e-12:
            self._adjusting_preset = True
            try:
                self.h.setValue(1.0)
                self._auto_h_adjusted = False
            finally:
                self._adjusting_preset = False

    def _on_model_edited(self) -> None:
        if not self._loading:
            if self.sender() is self.h and not self._adjusting_preset:
                self._auto_h_adjusted = False
            self._precision_errors.pop(self.sender(), None)
            self._invalidate()
            self._save_preview()

    def _invalidate(self) -> None:
        if self._loading:
            return
        self._version += 1
        if self._job is not None:
            self._job.requestInterruption()
        self._rows = []
        self._curve = None
        if self._figure is not None:
            self.chart.removeWidget(self._figure)
            self._figure.deleteLater()
            self._figure = None
        self.status.setText(self.ctx.tr("physics.idle"))
        self._sync()

    def _save_preview(self, *, commit: bool = True) -> bool:
        if self._precision_errors:
            self.preview.clear()
            self.status.setText(next(iter(self._precision_errors.values())))
            return False
        spec = self._spec()
        try:
            terms = preview_terms(spec, limit=MAX_MPS_QUBITS)
        except ValueError as exc:
            self.preview.clear()
            self.status.setText(self.ctx.tr("physics.invalid_preview", reason=str(exc)))
            return False
        # 預覽的 Pauli 字串依介面順序（最左邊是 q0）
        self.preview.setPlainText(
            "\n".join(f"{coeff:+.8g}  {bitorder.pauli_to_display(word)}" for word, coeff in terms)
        )
        if commit:
            self._committing = True
            try:
                self.store.set(spec)
            finally:
                self._committing = False
        return True

    def _sync(self) -> None:
        tr = self.ctx.tr
        running = self._job is not None
        mps = self.method.currentData() == "mps"
        n = self.qubits.value()
        over_exact = n > MAX_QUBITS
        over_canvas = n > CANVAS_MAX_QUBITS
        self.buttons["ground"].setEnabled(not running and not mps and not over_exact)
        self.buttons["scan"].setEnabled(
            not running and not mps and not over_exact and self.kind.currentData() != "custom"
        )
        self.buttons["entropy"].setEnabled(not running and (mps or (n > 1 and not over_exact)))
        self.buttons["circuit"].setEnabled(
            not running
            and not mps
            and not over_exact
            and not over_canvas
            and self.method.currentData() != "exact"
        )
        self.buttons["export"].setEnabled(bool(self._rows))
        self.buttons["cancel"].setEnabled(running and self._job.version == self._version)

        if mps:
            self.buttons["entropy"].setText(tr("physics.action.mps"))
            self.buttons["entropy"].setToolTip(tr("physics.action.mps.tip"))
            self.buttons["ground"].setToolTip(tr("physics.mps.disabled.ground"))
            self.buttons["scan"].setToolTip(tr("physics.mps.disabled.scan"))
            self.buttons["circuit"].setToolTip(tr("physics.mps.disabled.circuit"))
        elif over_exact or over_canvas:
            self.buttons["entropy"].setText(tr("physics.action.entropy"))
            self.buttons["entropy"].setToolTip(tr("physics.limit.exact.tip", limit=MAX_QUBITS))
            self.buttons["ground"].setToolTip(tr("physics.limit.exact.tip", limit=MAX_QUBITS))
            self.buttons["scan"].setToolTip(tr("physics.limit.exact.tip", limit=MAX_QUBITS))
            self.buttons["circuit"].setToolTip(
                tr("physics.limit.canvas.tip", limit=CANVAS_MAX_QUBITS)
                if over_canvas
                else tr("physics.limit.exact.tip", limit=MAX_QUBITS)
            )
        else:
            self.buttons["entropy"].setText(tr("physics.action.entropy"))
            for action in ("ground", "scan", "entropy", "circuit"):
                self.buttons[action].setToolTip(tr(f"physics.action.{action}.tip"))

        notice = tr("physics.mps.notice")
        if n > V8_MAX_MODEL_QUBITS:
            notice += "\n" + tr("physics.mps.large_project")
        self.mps_notice.setText(notice)
        self.mps_notice.setVisible(mps or over_exact)
        custom = self.kind.currentData() == "custom"
        self._form.setRowVisible(self.expr, custom)
        for widget in (self.j, self.h, self.periodic, self.start_at, self.parameter, self.levels):
            self._form.setRowVisible(widget, not custom or widget in self._precision_errors)
        self._form.setRowVisible(self.steps, self.method.currentData() != "exact")
        self._form.setRowVisible(self.mps_chi, mps)
        self._form.setRowVisible(self.mps_truncation, mps)
        self._form.setRowVisible(self.subsystem, not mps)
        self._form.setRowVisible(
            self.g,
            self.kind.currentData() in ("cluster", "longitudinal")
            or self.g in self._precision_errors,
        )
        self.ctx.services.get("refresh_commands", lambda: None)()

    def start(self, action: str) -> None:
        if action == "cancel":
            if self._job is not None and self._job.version == self._version:
                # 即使結果訊號已在 GUI 佇列內，取消之後也不能取代目前的電路。
                self._version += 1
                self._job.requestInterruption()
                self.status.setText(self.ctx.tr("physics.cancelled"))
                self._sync()
            return
        if action == "export":
            self.export()
            return
        if (
            self._job is not None
            or not self.buttons[action].isEnabled()
            or not self._save_preview()
        ):
            return
        tr = self.ctx.tr
        spec = self._spec()
        method = str(self.method.currentData())
        mps = method == "mps"
        request_kind = "mps" if action == "entropy" and mps else action
        subsystem = (0,)
        initial = self.initial.text().strip()
        if request_kind == "entropy":
            try:
                subsystem = tuple(int(part.strip()) for part in self.subsystem.text().split(","))
                if not (
                    len(self.subsystem.text()) <= _MAX_SUBSYSTEM_TEXT
                    and 0 < len(subsystem) < spec.qubits
                    and len(set(subsystem)) == len(subsystem)
                    and all(0 <= i < spec.qubits for i in subsystem)
                ):
                    raise ValueError
            except ValueError:
                self.status.setText(tr("physics.subsystem_error"))
                return
        if request_kind in {"entropy", "mps"} and self.stop.value() <= 0:
            self.status.setText(tr("physics.time_error"))
            return
        if request_kind in {"entropy", "mps"} and (
            len(self.initial.text()) > MAX_MPS_QUBITS
            or (initial and (len(initial) != spec.qubits or set(initial) - {"0", "1"}))
        ):
            self.status.setText(tr("physics.initial_error"))
            return
        if request_kind == "scan" and self.start_value == self.stop.value():
            self.status.setText(tr("physics.range_error"))
            return
        if (
            request_kind == "scan"
            and self.parameter.currentText() == "g"
            and spec.kind == "transverse"
        ):
            self.status.setText(tr("physics.parameter_error"))
            return
        self._invalidate()
        levels = self.levels.value() if mps else min(self.levels.value(), 1 << spec.qubits)
        job = PhysicsJob(
            ModelRequest(
                spec,
                request_kind,
                self.parameter.currentText(),
                self.start_value,
                self.stop.value(),
                self.samples.value(),
                levels,
                method,
                self.steps.value(),
                subsystem,
                initial,
                self.mps_chi.value(),
                float(self.mps_truncation.currentData()),
            ),
            self._version,
        )
        self._job = job
        _JOBS.add(job)
        job.finished.connect(self._finished)
        job.finished.connect(lambda: _JOBS.discard(job))
        job.finished.connect(job.deleteLater)
        self.destroyed.connect(job.requestInterruption)
        job.result.connect(self._on_result)
        job.failed.connect(self._on_error)
        job.cancelled.connect(self._on_cancelled)
        self.status.setText(tr("physics.running"))
        self._scroll.verticalScrollBar().setValue(0)
        self._sync()
        job.start()

    @property
    def start_value(self) -> float:
        return self.start_at.value()

    def _finished(self) -> None:
        self._job = None
        self._sync()

    def _on_error(self, version: int, exc: Exception) -> None:
        if version == self._version:
            # 工作行程已把已知的錯誤翻譯；不把 traceback 或例外類別顯示在面板上。
            message = str(exc)
            if isinstance(exc, WorkerError) and message.startswith(
                ("ValueError: ", "PauliExprError: ")
            ):
                message = message.split(": ", 1)[1]
            elif not isinstance(exc, ValueError):
                message = self.ctx.tr("physics.failed")
            self.status.setText(message)

    def _on_cancelled(self, version: int) -> None:
        if version == self._version:
            self.status.setText(self.ctx.tr("physics.cancelled"))

    def _on_result(self, kind: str, version: int, result) -> None:
        if version != self._version:
            return
        if kind == "ground":
            energy, gap = result
            self.status.setText(
                self.ctx.tr("physics.ground_result", energy=f"{energy:.10g}", gap=f"{gap:.10g}")
            )
        elif kind == "circuit":
            self.ctx.document.execute(ReplaceCircuit(result))
            self.status.setText(self.ctx.tr("physics.circuit_result"))
        elif kind == "mps" and isinstance(result, MpsEvolutionResult):
            import numpy as np

            y = np.column_stack([result.magnetization_z, result.energy_density])
            self._plot("mps", result.times, y, mps_result=result)
            chi_label = (
                str(result.max_bond_dimension) if result.max_bond_dimension is not None else "∞"
            )
            self.status.setText(
                self.ctx.tr(
                    "physics.mps.result",
                    qubits=result.qubits,
                    chi=chi_label,
                    elapsed=f"{result.elapsed:.2f}",
                )
            )
        else:
            self._plot(kind, *result)
            self.status.setText(self.ctx.tr("physics.done"))

    def heightForWidth(self, width: int) -> int:
        """最矮可以多矮。預設回報全部攤開的高度，外面的停靠區就跟著捲，變成兩層捲動。"""
        return self.layout().minimumHeightForWidth(width)

    def _redraw(self) -> None:
        if self._curve is not None:
            kind, x, y, mps_result = self._curve
            self._plot(kind, x, y, mps_result=mps_result)

    def _plot(self, kind, x, y, *, mps_result: MpsEvolutionResult | None = None) -> None:
        from qcs.core.viz.scan_plot import line_figure
        from qcs.gui.panels.results import current_tokens

        self._curve = (kind, x, y, mps_result)
        tr = self.ctx.tr
        xlabel = self.parameter.currentText() if kind == "scan" else tr("physics.time")
        if kind == "mps":
            ylabel = tr("physics.mps.observables")
            names = [tr("physics.mps.magnetization"), tr("physics.mps.energy_density")]
        elif kind == "scan":
            ylabel = tr("physics.energy")
            names = [tr("physics.level", n=i) for i in range(y.shape[1])]
        else:
            ylabel = tr("physics.entropy")
            names = [ylabel]
        if self._figure is not None:
            self.chart.removeWidget(self._figure)
            self._figure.deleteLater()
        display_x = xlabel.replace("ℏ", r"$\hbar$")
        figure = line_figure(x, y.T, current_tokens(self.ctx), display_x, ylabel, names)
        self._figure = FigureView()
        self._figure.set_figure(figure)
        self.chart.addWidget(self._figure)
        VisibleHeight(
            self._scroll.widget(), self._figure, (self._figure,), MODEL_FIGURE_MIN_HEIGHT, fill=True
        )
        if kind == "mps" and mps_result is not None:
            chi_label = (
                str(mps_result.max_bond_dimension)
                if mps_result.max_bond_dimension is not None
                else "unlimited"
            )
            header_rows = [
                [
                    "# backend=aer_mps",
                    f"qubits={mps_result.qubits}",
                    f"chi={chi_label}",
                    f"truncation={mps_result.truncation_threshold:g}",
                    f"elapsed_s={mps_result.elapsed:.4f}",
                    f"steps={mps_result.steps}",
                    f"trotter_order={mps_result.trotter_order}",
                    f"initial_q0_first={mps_result.initial}",
                ],
                _model_row(mps_result.spec),
                *[[f"# limitation: {note}"] for note in mps_result.limitations],
            ]
            self._rows = [
                *header_rows,
                [xlabel, *names, tr("physics.energy")],
                *[
                    [
                        _fmt_csv(t_val),
                        _fmt_csv(mz),
                        _fmt_csv(ed),
                        _fmt_csv(en),
                    ]
                    for t_val, mz, ed, en in zip(
                        mps_result.times,
                        mps_result.magnetization_z,
                        mps_result.energy_density,
                        mps_result.energy,
                        strict=True,
                    )
                ],
            ]
        else:
            self._rows = [
                [xlabel, *names],
                *[[_fmt_csv(a), *(_fmt_csv(b) for b in row)] for a, row in zip(x, y, strict=True)],
            ]

    def export(self, path: Path | None = None) -> None:
        if not self._rows:
            return
        if path is None:
            version = self._version
            tr = self.ctx.tr
            selected, _filter = QFileDialog.getSaveFileName(
                self,
                tr("physics.action.export"),
                str(free_path(self.ctx.export_start_dir() / "model.csv")),
                tr("scan.csv_filter"),
            )
            if not selected:
                return
            # 檔案對話框會處理 Qt 事件。期間若換了專案或模型，舊結果已經失效。
            if version != self._version:
                self.status.setText(tr("physics.export_changed"))
                return
            path = Path(selected)
        try:
            write_csv(path, self._rows)
        except OSError as exc:
            self.ctx.report_error("physics.action.export", exc)
        else:
            self.ctx.remember_export_folder(path.parent)
