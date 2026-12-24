"""以背景程序執行 VQE，並比對變分基態與精確基態。"""

from __future__ import annotations

from threading import Event
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from qcs.app.physics_model import model_of
from qcs.core.vqe.ansatz import MAX_VQE_DEPTH, MAX_VQE_QUBITS

if TYPE_CHECKING:
    from qcs.app.context import AppContext
    from qcs.core.vqe.solver import VqeInput, VqeResult


_ACTIVE: set[VqeJob] = set()
_CLOSE_HOOK = False


def _shutdown() -> None:
    for job in tuple(_ACTIVE):
        job.cancelled.set()
    for job in tuple(_ACTIVE):
        job.wait(10_000)


class VqeJob(QThread):
    progressed = Signal(float, str)
    succeeded = Signal(object)
    failed = Signal(object)
    stopped = Signal()

    def __init__(self, request: VqeInput) -> None:
        super().__init__()
        self.request = request
        self.cancelled = Event()

    def cancel(self) -> None:
        self.cancelled.set()

    def run(self) -> None:
        from qcs.core.sim import SimCancelled
        from qcs.core.sim.worker import WorkerProcess

        worker = None
        try:
            if self.cancelled.is_set():
                raise SimCancelled
            worker = WorkerProcess(warm=False)
            result = worker.run_blocking(
                "qcs.core.vqe.solver:run_vqe_input",
                (self.request,),
                cancelled=self.cancelled.is_set,
                progress=self.progressed.emit,
            )
        except SimCancelled:
            self.stopped.emit()
        except Exception as exc:
            self.failed.emit(exc)
        else:
            self.succeeded.emit(result)
        finally:
            if worker is not None:
                worker.stop()


class VqePanel(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setObjectName("VqePanel")
        self.job: VqeJob | None = None
        self.result: VqeResult | None = None
        self.points: list[tuple[int, float]] = []
        self._figure = None
        self._line = None

        root = QVBoxLayout(self)
        self._form = form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self._store = model_of(ctx)
        self._obsolete = False
        self.project = QCheckBox(ctx.tr("vqe.project"))
        self.project.setObjectName("VqeProject")
        form.addRow(self.project)
        self.kind = QComboBox()
        for option in ("hva", "hea"):
            self.kind.addItem(ctx.tr(f"vqe.{option}"), option)
        self.qubits = self._integer(1, MAX_VQE_QUBITS, 4)
        self.depth = self._integer(1, MAX_VQE_DEPTH, 3)
        self.starts = self._integer(1, 12, 4)
        self.seed = self._integer(0, 2**31 - 1, 7)
        self.method = QComboBox()
        self.method.addItems(["L-BFGS-B", "COBYLA"])
        self.j, self.h = QDoubleSpinBox(), QDoubleSpinBox()
        for coupling in (self.j, self.h):
            coupling.setRange(-1000.0, 1000.0)
            coupling.setDecimals(6)
            coupling.setValue(1.0)
        self.periodic = QCheckBox(ctx.tr("vqe.periodic"))
        self.exact = QCheckBox(ctx.tr("vqe.compare"))
        self.exact.setChecked(True)
        self.operator = QLineEdit()
        self.operator.setPlaceholderText(ctx.tr("vqe.custom_placeholder"))
        self.operator.setToolTip(ctx.tr("vqe.custom_tip"))
        for key, widget in (
            ("ansatz", self.kind),
            ("qubits", self.qubits),
            ("depth", self.depth),
            ("starts", self.starts),
            ("seed", self.seed),
            ("method", self.method),
            ("j", self.j),
            ("h", self.h),
            ("operator", self.operator),
        ):
            form.addRow(ctx.tr(f"vqe.{key}"), widget)
        form.addRow(self.periodic)
        form.addRow(self.exact)
        # 捲動參數區，讓 1280×720 和高縮放下仍可看圖、執行和取消。
        from PySide6.QtWidgets import QScrollArea

        controls = QWidget()
        controls.setLayout(form)
        inputs = QScrollArea()
        inputs.setWidgetResizable(True)
        inputs.setWidget(controls)
        root.addWidget(inputs, 1)

        buttons = QHBoxLayout()
        self.run_button = QPushButton(ctx.tr("vqe.run"))
        self.run_button.setObjectName("VqeRun")
        self.stop_button = QPushButton(ctx.tr("vqe.stop"))
        self.stop_button.setObjectName("VqeStop")
        self.stop_button.setEnabled(False)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.stop_button)
        root.addLayout(buttons)
        self.run_button.clicked.connect(self._start)
        self.stop_button.clicked.connect(self._cancel)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        root.addWidget(self.bar)
        self.note = QLabel(ctx.tr("vqe.note"))
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        stats = QGridLayout()
        self.values = {}
        for i, key in enumerate(("energy", "exact", "error", "relative")):
            label = QLabel(ctx.tr(f"vqe.{key}"))
            value = QLabel(ctx.tr("vqe.na"))
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setObjectName(f"VqeValue_{key}")
            stats.addWidget(label, 2 * (i // 2), i % 2)
            stats.addWidget(value, 2 * (i // 2) + 1, i % 2)
            self.values[key] = value
        root.addLayout(stats)
        self._plot_host = QVBoxLayout()
        root.addLayout(self._plot_host, 2)
        self._plot_timer = QTimer(self)
        self._plot_timer.setSingleShot(True)
        self._plot_timer.timeout.connect(self._redraw)
        self._inputs = (inputs,)
        for signal in (
            self.kind.currentIndexChanged,
            self.method.currentIndexChanged,
            self.qubits.valueChanged,
            self.j.valueChanged,
            self.h.valueChanged,
            self.depth.valueChanged,
            self.starts.valueChanged,
            self.seed.valueChanged,
            self.periodic.toggled,
            self.exact.toggled,
            self.operator.textChanged,
            self.project.toggled,
        ):
            signal.connect(self._inputs_changed)
        disconnect = self._store.changed.connect(self._project_changed)
        self.destroyed.connect(lambda *_: disconnect())
        self._project_changed()
        self._sync_source()
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(self._theme_changed)

    @staticmethod
    def _integer(low: int, high: int, value: int) -> QSpinBox:
        field = QSpinBox()
        field.setRange(low, high)
        field.setValue(value)
        return field

    def _project_changed(self) -> None:
        spec = self._store.spec
        self.project.setEnabled(spec is not None)
        self.project.setToolTip(
            self.ctx.tr(f"physics.kind.{spec.kind}") + f" ({spec.qubits})"
            if spec is not None
            else self.ctx.tr("vqe.project_hint")
        )
        if self.project.isChecked():
            if spec is None:
                self.project.setChecked(False)
            else:
                self._inputs_changed()

    def _sync_source(self) -> None:
        manual = not self.project.isChecked()
        for field in (self.j, self.h, self.qubits, self.periodic, self.operator):
            self._form.setRowVisible(field, manual)
        for coupling in (self.j, self.h):
            coupling.setEnabled(not self.operator.text().strip())

    def _inputs_changed(self) -> None:
        self._sync_source()
        # 編輯設定或切換專案時，已排入 Qt 事件佇列的舊結果也不能再顯示。
        self._obsolete = True
        self._cancel()
        self._reset_display()
        self.note.setText(self.ctx.tr("vqe.note"))

    def _reset_display(self) -> None:
        self._plot_timer.stop()
        self.result = None
        self.points.clear()
        self._line = None
        self._clear_values()
        self.bar.setValue(0)
        self._redraw()

    def _start(self) -> None:
        from qcs.core.vqe.solver import VqeInput

        if self.job is not None:
            return
        global _CLOSE_HOOK
        app = QApplication.instance()
        if not _CLOSE_HOOK and app is not None:
            app.aboutToQuit.connect(_shutdown)
            _CLOSE_HOOK = True
        self._obsolete = False
        self._reset_display()
        self.note.setText(self.ctx.tr("vqe.running"))
        job = VqeJob(
            VqeInput(
                qubits=self.qubits.value(),
                J=self.j.value(),
                h=self.h.value(),
                expression=self.operator.text().strip(),
                kind=self.kind.currentData(),
                depth=self.depth.value(),
                periodic=self.periodic.isChecked(),
                method=self.method.currentText(),
                starts=self.starts.value(),
                seed=self.seed.value(),
                compare_exact=self.exact.isChecked(),
                project_spec=self._store.spec if self.project.isChecked() else None,
            )
        )
        self.job = job
        _ACTIVE.add(job)
        self.destroyed.connect(job.cancel)
        job.progressed.connect(self._progress)
        job.succeeded.connect(self._succeeded)
        job.failed.connect(self._failed)
        job.stopped.connect(self._stopped)
        job.finished.connect(self._finished)
        job.finished.connect(lambda: _ACTIVE.discard(job))
        job.finished.connect(job.deleteLater)
        self._set_running(True)
        job.start()

    def _clear_values(self) -> None:
        for label in self.values.values():
            label.setText(self.ctx.tr("vqe.na"))
            label.setToolTip("")

    def _progress(self, fraction: float, message: str) -> None:
        if self.job is None or self.job.cancelled.is_set():
            return
        i, energy = message.split(",", 1)
        point = (int(i), float(energy))
        if not self.points or self.points[-1][0] != point[0]:
            self.points.append(point)
        self.values["energy"].setText(f"{point[1]:.10g}")
        self.bar.setValue(round(fraction * 100))
        if not self._plot_timer.isActive():
            self._plot_timer.start(200)

    def _succeeded(self, result: VqeResult) -> None:
        if self.job is None or self.job.cancelled.is_set():
            self._stopped()
            return
        self.stop_button.setEnabled(False)
        self.result = result
        self.points = list(enumerate(result.history, 1))
        self.values["energy"].setText(str(result.energy))
        if result.exact_energy is not None:
            self.values["exact"].setText(str(result.exact_energy))
            difference = result.energy_difference
            if difference is None:
                difference = result.energy - result.exact_energy
            self.values["error"].setText(str(difference))
        elif self.exact.isChecked():
            self.values["exact"].setToolTip(
                result.exact_unavailable or self.ctx.tr("vqe.exact_limit")
            )
        if result.relative_error is not None:
            relative = result.relative_error
            text = f"{relative * 100:.5e}%" if 0 < relative < 1e-7 else f"{relative:.5%}"
            self.values["relative"].setText(text)
        elif result.exact_energy is not None:
            self.values["relative"].setToolTip(self.ctx.tr("vqe.zero_reference"))
        self.bar.setValue(100)
        tail = (
            (result.exact_unavailable or self.ctx.tr("vqe.exact_limit"))
            if result.exact_energy is None and self.exact.isChecked()
            else ""
        )
        self.note.setText(
            self.ctx.tr(
                "vqe.done", evaluations=result.evaluations, converged=result.converged_starts
            )
            + (" " + tail if tail else "")
        )
        self._line = None  # 重建圖，加入精確參考線。
        self._redraw()

    def _failed(self, exc: Exception) -> None:
        if self.job is None or self.job.cancelled.is_set():
            self._stopped()
            return
        self.stop_button.setEnabled(False)
        self._reset_display()
        # 工作行程的訊息開頭是例外類別的名字；輸入有誤時只顯示原本的說明
        cause = getattr(exc, "original", None)
        reason = str(cause if isinstance(cause, ValueError) else exc)
        self.note.setText(self.ctx.tr("vqe.failed", reason=reason))

    def _cancel(self) -> None:
        if self.job is not None:
            self.job.cancelled.set()
            self.stop_button.setEnabled(False)

    def _stopped(self) -> None:
        if not self._obsolete and self.job is not None:
            self.note.setText(self.ctx.tr("vqe.cancelled"))

    def on_dock_closed(self) -> None:
        self._cancel()

    def _finished(self) -> None:
        job, self.job = self.job, None
        _ACTIVE.discard(job)
        self._set_running(False)

    def _set_running(self, running: bool) -> None:
        for widget in self._inputs:
            widget.setEnabled(not running)
        self.run_button.setEnabled(not running)
        self.stop_button.setEnabled(running)

    def _theme_changed(self, _tokens=None) -> None:
        self._line = None
        self._redraw()

    def _redraw(self) -> None:
        if not self.points:
            if self._figure is not None:
                self._figure.hide()
            return
        from matplotlib import rc_context
        from matplotlib.figure import Figure

        from qcs.core.viz.figures import mpl_rc
        from qcs.gui.panels.results import current_tokens
        from qcs.gui.widgets.mpl_view import FigureView

        tokens = current_tokens(self.ctx)
        # 畫太多點對結果沒有幫助，縮小繪圖成本但保留最後一點。
        count = len(self.points)
        points = self.points[:: max(1, count // 1200)]
        if points[-1] != self.points[-1]:
            points.append(self.points[-1])
        xs, ys = zip(*points, strict=True)
        if self._line is not None:
            self._line.set_data(xs, ys)
            ax = self._line.axes
            ax.relim()
            ax.autoscale_view()
            self._figure.canvas.draw_idle()
            return
        with rc_context(mpl_rc(tokens)):
            fig = Figure(layout="tight")
            ax = fig.subplots()
            (self._line,) = ax.plot(
                xs,
                ys,
                color=tokens["chart.ideal"],
                label=self.ctx.tr("vqe.energy"),
            )
            if self.result is not None and self.result.exact_energy is not None:
                ax.axhline(
                    self.result.exact_energy,
                    color=tokens["chart.reference"],
                    linestyle="--",
                    label=self.ctx.tr("vqe.exact"),
                )
            ax.set_xlabel(self.ctx.tr("vqe.evaluations"))
            ax.set_ylabel(self.ctx.tr("vqe.plot_energy"))
            ax.legend(frameon=False)
        if self._figure is None:
            self._figure = FigureView()
            self._plot_host.addWidget(self._figure)
        self._figure.set_figure(fig)
        self._figure.show()
