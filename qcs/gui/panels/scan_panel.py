"""「掃描」面板：掃一個電路參數（角度）或一個雜訊強度，畫出保真度、機率、Pauli 期望值的曲線。

- 算的是精確值（理想：狀態向量；含雜訊：密度矩陣法，最多 10 個位元），沒有取樣雜訊。
- 在常駐的工作行程裡算（不和介面搶 GIL，取消＝結束行程）；結果帶 revision，電路改了就丟棄。
- 起點、終點可以寫算式（`pi/2`、`2*pi`、`0.2`），角度的單位跟著「角度單位」設定（弧度或度）。
- 計算在 `qcs.core.sim.scan`（不需要 Qt、有單獨的測試）；這裡只負責選項與顯示。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.experiment import experiment_from_settings
from qcs.app.paths import free_path
from qcs.core.expr import ExprError, evaluate
from qcs.core.io.exports import write_csv
from qcs.core.noise.fake import fake_backend_name
from qcs.core.sim import SimCancelled
from qcs.core.sim.scan import (
    MAX_POINTS,
    ScanAxis,
    ScanError,
    ScanRequest,
    ScanResult,
    fixed_noise,
    noise_axis_names,
    run_scan,
    scan_rows,
    variable_unit,
)
from qcs.core.sim.worker import WorkerProcess
from qcs.core.viz.scan_plot import available_metrics, scan_figure
from qcs.gui.jobs.lifetime import keep_until_finished
from qcs.gui.metrics import RESULTS_FIGURE_MIN_HEIGHT, SCAN_NOTE_MAX_WIDTH, SCAN_RANGE_MIN_WIDTH
from qcs.gui.motion import MotionStackedLayout
from qcs.gui.panels.results import current_tokens
from qcs.gui.widgets.cards import Card, EmptyState
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.elided_combo import ElidedCombo
from qcs.gui.widgets.mpl_view import FigureView
from qcs.gui.widgets.result_status import set_stale_opacity
from qcs.gui.widgets.strict_spin import StrictSpinBox
from qcs.gui.widgets.visible_height import VisibleHeight

_JOBS: set[QThread] = set()
_WORKERS: set[WorkerProcess] = set()
_CONNECTED = False


def wait_for_jobs() -> None:
    """程式結束前等背景的掃描停下來，再結束工作行程。"""
    for job in list(_JOBS):
        job.cancel()
        job.wait(10000)
    for worker in list(_WORKERS):
        worker.stop()


class ScanJob(QThread):
    progressed = Signal(float, str)
    succeeded = Signal(object)
    failed = Signal(object)
    was_cancelled = Signal()

    def __init__(self, request: ScanRequest, worker: WorkerProcess | None = None) -> None:
        super().__init__()
        self.request, self.worker = request, worker
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            worker = self.worker
            if worker is not None:
                try:
                    worker.start()  # 開不起來就退回執行緒，不要讓掃描失敗
                except (OSError, RuntimeError):
                    worker = None
            if worker is not None:
                result = worker.run_blocking(
                    "qcs.core.sim.scan:run_scan",
                    (self.request,),
                    cancelled=lambda: self._cancel,
                    progress=self.progressed.emit,
                )
            else:
                result = run_scan(
                    self.request, progress=self.progressed.emit, cancelled=lambda: self._cancel
                )
            self.succeeded.emit(result)
        except SimCancelled:
            self.was_cancelled.emit()
        except Exception as exc:
            self.failed.emit(exc)


class ScanPanel(QWidget):
    USE_PROCESS = True  # 測試可以關掉，改用執行緒

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("ScanPanel")
        self.ctx = ctx
        self._worker: WorkerProcess | None = None
        global _CONNECTED
        if not _CONNECTED and QApplication.instance() is not None:
            QApplication.instance().aboutToQuit.connect(wait_for_jobs)
            _CONNECTED = True
        tr = ctx.tr
        self._metric = "fidelity"
        self._result: ScanResult | None = None
        self._result_revision = -1
        self._result_noise: tuple | None = None  # 算這份結果時固定住的雜訊
        self._job: ScanJob | None = None
        self._dirty = False
        self._range_unit = ""  # 目前範圍欄位用的單位（rad、deg、mixed）；變了就重填預設值
        self._axes: list[tuple[str, str]] = []  # （kind, name），和下拉選單的順序一致

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="ScanCard")
        outer.addWidget(card)
        # 主要按鈕固定在面板頂部：面板放在矮的停靠區時，選項欄放不下，原本在最底下的「執行」要往下捲才按得到
        buttons = QHBoxLayout()
        card.body.addLayout(buttons)
        # 失敗原因緊接在按鈕下面：矮的停靠區也看得到，也不會被「目前顯示的是舊的結果」蓋掉
        self.error = QLabel("")
        self.error.setObjectName("ScanError")
        self.error.setProperty("qcsRole", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        card.body.addWidget(self.error)
        columns = QHBoxLayout()
        card.body.addLayout(columns, 1)
        left, right = QVBoxLayout(), QVBoxLayout()
        columns.addLayout(left, 0)
        columns.addLayout(right, 1)

        # ── 左：選項 ──
        self.axis_box = ElidedCombo()
        self.axis_box.setObjectName("ScanAxis")
        self.axis_box.setMinimumContentsLength(16)
        self.axis_box.currentTextChanged.connect(self.axis_box.setToolTip)
        self.axis_box.currentIndexChanged.connect(lambda _i: self._axis_changed())
        left.addWidget(QLabel(tr("scan.axis")))
        left.addWidget(self.axis_box)
        self.start = QLineEdit()
        self.start.setObjectName("ScanStart")
        self.stop = QLineEdit()
        self.stop.setObjectName("ScanStop")
        row = QHBoxLayout()
        for label, edit in ((tr("scan.start"), self.start), (tr("scan.stop"), self.stop)):
            # 不照預設的建議寬度：兩格並排會把選項撐得比圖還寬
            edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            edit.setMinimumWidth(SCAN_RANGE_MIN_WIDTH)
            col = QVBoxLayout()
            col.addWidget(QLabel(label))
            col.addWidget(edit)
            row.addLayout(col)
        left.addLayout(row)
        self.points = StrictSpinBox()
        self.points.setObjectName("ScanPoints")
        self.points.setRange(1, MAX_POINTS)
        self.points.setValue(41)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel(tr("scan.points")))
        row2.addWidget(self.points, 1)
        left.addLayout(row2)
        self.range_hint = QLabel("")
        self.range_hint.setObjectName("ScanRangeHint")
        self.range_hint.setProperty("qcsRole", "muted")
        self.range_hint.setWordWrap(True)
        self.range_hint.setMaximumWidth(SCAN_NOTE_MAX_WIDTH)
        left.addWidget(self.range_hint)
        self.pauli = QLineEdit()
        self.pauli.setObjectName("ScanPauli")
        self._auto_pauli = ""  # 最近一次自動填的可觀測量，用來分辨使用者改過沒有
        self.pauli.setPlaceholderText(tr("scan.pauli.placeholder"))
        left.addWidget(QLabel(tr("scan.pauli")))
        left.addWidget(self.pauli)
        self.want_fidelity = QCheckBox(tr("scan.metric.fidelity"))
        self.want_prob = QCheckBox(tr("scan.metric.prob"))
        for box in (self.want_fidelity, self.want_prob):
            box.setChecked(True)
            left.addWidget(box)
        self.run_button = QPushButton(tr("scan.run"))
        self.run_button.setObjectName("ScanRun")
        self.run_button.setProperty("qcsRole", "primary")
        self.run_button.clicked.connect(self.run)
        self.cancel_button = QPushButton(tr("scan.cancel"))
        self.cancel_button.setObjectName("ScanCancel")
        self.cancel_button.clicked.connect(self.cancel)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.cancel_button)
        self.export_button = QPushButton(tr("scan.export"))
        self.export_button.setObjectName("ScanExport")
        self.export_button.clicked.connect(lambda: self.export_csv())
        buttons.addWidget(self.export_button)
        buttons.addStretch(1)
        self.note = QLabel("")
        self.note.setObjectName("ScanNote")
        self.note.setWordWrap(True)
        self.note.setProperty("qcsRole", "muted")
        self.note.setMaximumWidth(SCAN_NOTE_MAX_WIDTH)
        left.addWidget(self.note)
        left.addStretch(1)

        # ── 右：曲線 ──
        controls = QHBoxLayout()
        self.metric_control = SegmentedControl(
            [(m, tr(f"scan.metric.{m}")) for m in ("fidelity", "prob", "expval")], "fidelity"
        )
        self.metric_control.changed.connect(self._set_metric)
        controls.addWidget(self.metric_control)
        controls.addStretch(1)
        right.addLayout(controls)
        host = QWidget()
        self.stack = MotionStackedLayout(host, ctx)
        self.empty = EmptyState(tr("scan.empty.title"), tr("scan.empty.body"))
        self.figure = FigureView()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.figure)
        VisibleHeight(self, host, (self.empty, self.figure), RESULTS_FIGURE_MIN_HEIGHT)
        right.addWidget(host, 1)
        self._fade_target = host

        ctx.document.changed.connect(lambda _r: self._on_context_changed())
        ctx.settings.changed.connect(
            lambda k: self._on_context_changed() if k.startswith(("sim.", "edit.")) else None
        )
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(lambda _t: self._request_refresh())
        self._rebuild_axes()
        self._sync_buttons()
        self._refresh()

    # ── 掃描軸 ─────────────────────────────────────────
    def _axis_specs(self) -> list[tuple[str, str, str]]:
        """（kind, name, 顯示名稱）。"""
        tr, model = self.ctx.tr, self.ctx.document.model
        specs = [
            ("parameter", name, tr("scan.axis.parameter", name=name))
            for name in model.variables
            if model.variable_in_use(name)
        ]
        noise = experiment_from_settings(self.ctx.settings).noise
        if noise.enabled and not fake_backend_name(noise.source):
            for name in noise_axis_names(noise):
                if name.startswith("rule:"):
                    _, index, param = name.split(":")
                    channel = noise.rules[int(index)].channel
                    title = tr(
                        "scan.axis.rule",
                        n=int(index) + 1,
                        channel=tr(f"noise.channel.{channel}"),
                        param=tr(f"noise.param.{param}"),
                    )
                else:
                    title = tr(f"scan.axis.{name}")
                specs.append(("noise", name, title))
        return specs

    def _rebuild_axes(self) -> None:
        current = self.current_axis()
        specs = self._axis_specs()
        self.axis_box.blockSignals(True)
        self.axis_box.clear()
        self._axes = []
        for kind, name, title in specs:
            self.axis_box.addItem(title)
            self._axes.append((kind, name))
        keep = self._axes.index(current) if current in self._axes else 0
        if self._axes:
            self.axis_box.setCurrentIndex(keep)
        self.axis_box.blockSignals(False)
        self.axis_box.setToolTip(self.axis_box.currentText())
        if current not in self._axes:
            self._axis_changed()
        else:
            self._sync_buttons()

    def current_axis(self) -> tuple[str, str] | None:
        i = self.axis_box.currentIndex()
        return self._axes[i] if 0 <= i < len(self._axes) else None

    def _axis_changed(self) -> None:
        """換了掃描對象：起點、終點填入合理的預設值。"""
        axis = self.current_axis()
        tr = self.ctx.tr
        if axis is None:
            self.start.clear()
            self.stop.clear()
            self.range_hint.setText(tr("scan.no_axis"))
            self._sync_buttons()
            return
        if axis[0] == "parameter":
            # 掃的是變數本身的值，單位要看電路怎麼用它：(theta)*pi/180 就是度，直接寫 theta 就是弧度
            unit = variable_unit(self.ctx.document.model, axis[1])
            self._range_unit = unit
            self.start.setText("0")
            self.stop.setText("360" if unit == "deg" else "2*pi")
            self.range_hint.setText(tr(f"scan.hint.param_{unit}", name=axis[1]))
        else:
            self.start.setText("0")
            self.stop.setText("0.1" if axis[1] == "readout" else "0.2")
            self.range_hint.setText(tr("scan.hint.noise"))
        self._default_observable()
        self._sync_buttons()

    def _default_observable(self) -> None:
        """沒填過就用全部的 Z；位元數變了跟著換，但使用者自己寫的不動。"""
        if self.pauli.text().strip() in ("", self._auto_pauli):
            self._auto_pauli = "Z" * self.ctx.document.model.num_qubits
            self.pauli.setText(self._auto_pauli)

    def _on_context_changed(self) -> None:
        self._rebuild_axes()
        axis = self.current_axis()
        # 閘裡 theta 的寫法換了（弧度 ↔ 度）：範圍的預設值要跟著換
        if (
            axis is not None
            and axis[0] == "parameter"
            and variable_unit(self.ctx.document.model, axis[1]) != self._range_unit
        ):
            self._axis_changed()
        elif axis is not None:
            self._default_observable()
        self._sync_stale()

    # ── 執行 ───────────────────────────────────────────
    @property
    def running(self) -> bool:
        return self._job is not None and self._job.isRunning()

    def _sync_buttons(self) -> None:
        running = self.running
        self.run_button.setEnabled(not running and self.current_axis() is not None)
        self.cancel_button.setVisible(running)
        self.export_button.setEnabled(self._result is not None)

    def build_request(self) -> ScanRequest:
        """從欄位組出請求；欄位不合法就丟白話的 ValueError（ExprError、ScanError 都是）。"""
        axis = self.current_axis()
        if axis is None:
            raise ScanError(self.ctx.tr("scan.no_axis"))
        kind, name = axis
        values = []
        for edit, label in ((self.start, "scan.start"), (self.stop, "scan.stop")):
            text = edit.text().strip()
            if not text:
                raise ScanError(self.ctx.tr("scan.empty_field", name=self.ctx.tr(label)))
            values.append(evaluate(text))
        if self.points.value() < 2 or values[0] == values[1]:
            raise ScanError(self.ctx.tr("scan.too_few_points"))
        experiment = experiment_from_settings(self.ctx.settings)
        scan_axis = ScanAxis(kind, name, values[0], values[1], self.points.value())
        return ScanRequest(
            self.ctx.document.model.snapshot(),
            experiment.noise,
            scan_axis,
            pauli=self.pauli.text(),
            probabilities=self.want_prob.isChecked(),
            fidelity=self.want_fidelity.isChecked(),
            revision=self.ctx.document.revision,
        )

    def _show_error(self, message: str) -> None:
        self.error.setText(message)
        self.error.setVisible(bool(message))

    def run(self) -> bool:
        if self.running:
            return False
        tr = self.ctx.tr
        self._show_error("")
        try:
            request = self.build_request()
        except (ExprError, ScanError, ValueError) as exc:
            self._show_error(str(exc))
            return False
        job = ScanJob(request, self._get_worker())
        job.progressed.connect(lambda f, label: self.note.setText(tr("scan.progress", label=label)))
        noise = fixed_noise(request.noise, request.axis)
        job.succeeded.connect(lambda result: self._on_done(result, noise))
        job.failed.connect(self._on_failed)
        job.was_cancelled.connect(lambda: self.note.setText(tr("scan.cancelled")))
        job.finished.connect(self._sync_stale)  # 計算期間可能已換過設定
        self._job = job
        keep_until_finished(job, _JOBS)
        self.note.setText(tr("scan.running"))
        # 「執行掃描」算的時候會停用，焦點不能讓它自己跳到「匯出 CSV…」（按空白鍵就開存檔視窗）
        if self.run_button.hasFocus():
            self.setFocus()
            job.finished.connect(self._restore_focus)
        job.start()
        self._sync_buttons()  # start() 之後 running 才是 True，取消按鈕才會出現
        return True

    def _restore_focus(self) -> None:
        if self.hasFocus():  # 使用者沒有改點別的地方
            self.run_button.setFocus()

    def cancel(self) -> None:
        if self.running:
            self._job.cancel()

    def _get_worker(self) -> WorkerProcess | None:
        if not self.USE_PROCESS:
            return None
        if self._worker is None:
            worker = self._worker = WorkerProcess()
            _WORKERS.add(worker)
            # 面板被銷毀（視窗關閉）時一起結束行程，不留下沒人管的行程
            self.destroyed.connect(lambda *_a, w=worker: (w.stop(), _WORKERS.discard(w)))
        return self._worker

    def prestart_worker(self) -> None:
        worker = self._get_worker()
        if worker is not None and not worker.alive:
            try:
                worker.start()
            except (OSError, RuntimeError):
                self._worker = None

    def _on_done(self, result: ScanResult, noise: tuple | None) -> None:
        if result.revision != self.ctx.document.revision:
            self.note.setText(self.ctx.tr("scan.discarded"))  # 算的時候電路改了：丟掉（鐵則 7）
            return
        self._result, self._result_revision = result, result.revision
        self._result_noise = noise
        self.note.setText("\n".join(result.notes))
        metrics = available_metrics(result)
        if self._metric not in metrics and metrics:
            self._metric = metrics[0]
            self.metric_control.set_value(self._metric)
        self._request_refresh()
        self._sync_stale(arrived=self.isVisible())

    def _on_failed(self, exc: Exception) -> None:
        # 欄位或請求的問題（ScanError、不合法的機率…）：寫在面板上，不跳錯誤視窗
        message = str(exc)
        if message.startswith(("ValueError: ", "ScanError: ")):  # 從工作行程傳回來的
            message = message.split(": ", 1)[1]
        self.note.setText("")
        if isinstance(exc, (ScanError, ValueError)) or message != str(exc):
            self._show_error(message)
        else:
            self.ctx.report_error("scan.run", exc)

    # ── 顯示 ───────────────────────────────────────────
    def _set_metric(self, metric: str) -> None:
        self._metric = metric
        self._refresh()

    def _request_refresh(self) -> None:
        if self.isVisible():
            self._dirty = False
            self._refresh()
        else:
            self._dirty = True

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.prestart_worker()
        if self._dirty:
            self._dirty = False
            self._refresh()

    def is_stale(self) -> bool:
        """電路或固定住的雜訊改了。shots、seed 不影響：掃描是精確值，不取樣。"""
        if self._result is None:
            return False
        noise = experiment_from_settings(self.ctx.settings).noise
        return (
            self._result_revision != self.ctx.document.revision
            or fixed_noise(noise, self._result.axis) != self._result_noise
        )

    def _sync_stale(self, *, arrived: bool = False) -> None:
        stale = self.is_stale()
        set_stale_opacity(self._fade_target, stale, self.ctx, arrived=arrived)
        if not self.running:
            message = self.ctx.tr("scan.stale")
            if stale:
                self.note.setText(message)
            elif self.note.text() == message:  # 改回原本的設定：結果又對得上了
                self.note.setText("\n".join(self._result.notes) if self._result else "")
        self._sync_buttons()

    def _refresh(self) -> None:
        tr = self.ctx.tr
        result = self._result
        if result is None:
            self.stack.setCurrentWidget(self.empty)
            return
        metrics = available_metrics(result)
        self.metric_control.set_options_enabled(
            {m: m in metrics for m in ("fidelity", "prob", "expval")}
        )
        if self._metric not in metrics:
            if not metrics:
                self.stack.setCurrentWidget(self.empty)
                return
            self._metric = metrics[0]
            self.metric_control.set_value(self._metric)
        labels = {
            "ideal": tr("results.ideal"),
            "noisy": tr("results.noisy"),
            "fidelity": tr("scan.metric.fidelity"),
            "prob": tr("scan.ylabel.prob"),
        }
        self.figure.set_figure(
            scan_figure(
                result,
                current_tokens(self.ctx),
                self._metric,
                title=tr("scan.dashed") if self._metric == "prob" else "",
                x_label=self._x_label(result),
                labels=labels,
            )
        )
        self.stack.setCurrentWidget(self.figure)
        self._sync_stale()

    def _x_label(self, result: ScanResult) -> str:
        tr = self.ctx.tr
        axis = result.axis
        if axis.kind == "parameter":
            return result.x_label  # 例如 theta (deg)
        if axis.name in ("p1", "p2", "readout"):
            return tr(f"scan.xlabel.{axis.name}")
        return axis.name

    # ── 匯出 ───────────────────────────────────────────
    def export_csv(self, path: Path | None = None) -> Path | None:
        """把目前的掃描結果存成 CSV（Excel 直接開得起來，欄名在第一列）。"""
        if self._result is None:
            return None
        if path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self.window(),
                self.ctx.tr("scan.export"),
                str(free_path(self.ctx.export_start_dir() / "scan.csv")),
                self.ctx.tr("scan.csv_filter"),
            )
            if not chosen:
                return None
            path = Path(chosen)
        try:
            write_csv(path, scan_rows(self._result))
        except OSError as exc:
            self.ctx.report_error("scan.export", exc)
            return None
        notify = self.ctx.services.get("notify_status")
        if notify is not None:
            notify("status.csv_saved", path=str(path))
        return path

    # ── 工作區 ─────────────────────────────────────────
    def save_state(self) -> dict[str, Any]:
        return {
            "metric": self._metric,
            "pauli": self.pauli.text(),
            "pauli_auto": self.pauli.text().strip() in ("", self._auto_pauli),
            "points": self.points.value(),
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        metric = state.get("metric")
        if metric in ("fidelity", "prob", "expval"):
            self._metric = metric
            self.metric_control.set_value(metric)
        pauli = state.get("pauli")
        if isinstance(pauli, str):
            self.pauli.setText(pauli)
            # 舊版存的狀態沒有 pauli_auto：全是 Z 的字串就是自動填的那種
            if state.get("pauli_auto", bool(pauli) and set(pauli.strip()) == {"Z"}):
                self._auto_pauli = pauli.strip()
                if self.current_axis() is not None:
                    self._default_observable()
        points = state.get("points")
        if isinstance(points, int) and 1 <= points <= MAX_POINTS:
            self.points.setValue(points)
