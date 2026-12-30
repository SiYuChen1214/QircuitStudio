"""以背景程序執行 VQE，並比對變分基態與精確基態。"""

from __future__ import annotations

from math import ceil
from threading import Event
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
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
from qcs.gui.metrics import (
    RESULTS_FIGURE_MIN_HEIGHT,
    VQE_OPTION_ROWS,
    VQE_PLOT_MIN_WIDTH,
    VQE_SETUP_WIDTH,
    space,
)
from qcs.gui.widgets.column_scroll import ColumnScroll
from qcs.gui.widgets.elided_combo import ElidedCombo
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.strict_spin import StrictDoubleSpinBox, StrictSpinBox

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


class _Value(QLabel):
    """算出來的數字。一開始就留好最長的寬度，結果出來時旁邊的欄位不會左右跳。"""

    def sizeHint(self) -> QSize:
        self.ensurePolished()  # 還沒顯示過的元件沒套樣式表，量到的是系統字型的寬度
        # 最長的是捨入誤差那麼小的能量差：十七位有效數字加上指數。
        # 標籤要的寬度是無條件進位的；fontMetrics() 會四捨五入，可能少一個像素
        longest = QFontMetricsF(self.font(), self).horizontalAdvance("-1.3322676295501878e-15")
        return super().sizeHint().expandedTo(QSize(ceil(longest), 0))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()


class VqePanel(QWidget):
    """夠寬時左邊是設定與數值、右邊是圖，矮的結果區也看得到圖；窄的時候由上往下排。"""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setObjectName("VqePanel")
        self.job: VqeJob | None = None
        self.result: VqeResult | None = None
        self.points: list[tuple[int, float]] = []
        self._figure = None
        self._line = None

        self._columns = columns = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        self._setup = QWidget()
        setup, outcome = QVBoxLayout(self._setup), QVBoxLayout()
        setup.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(space(ctx, 3))
        columns.addWidget(self._setup)
        columns.addLayout(outcome)
        self._form = form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self._store = model_of(ctx)
        self._obsolete = False
        self._showing_project_limit = False
        self.project = QCheckBox(ctx.tr("vqe.project"))
        self.project.setObjectName("VqeProject")
        form.addRow(self.project)
        self.kind = ElidedCombo()
        self.kind.currentTextChanged.connect(self.kind.setToolTip)
        for option in ("hva", "hea"):
            self.kind.addItem(ctx.tr(f"vqe.{option}"), option)
        # 依「最少字數」決定寬度：英文的名稱很長，照它的話整欄被撐寬，圖就擠到畫面外。
        # 展開的清單照樣顯示完整名稱，提示也讀得到
        self.kind.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.kind.setMinimumContentsLength(16)
        self.qubits = self._integer(1, MAX_VQE_QUBITS, 4)
        self.depth = self._integer(1, MAX_VQE_DEPTH, 3)
        self.starts = self._integer(1, 12, 4)
        self.seed = self._integer(0, 2**31 - 1, 7)
        self.method = QComboBox()
        self.method.addItems(["L-BFGS-B", "COBYLA"])
        self.j, self.h = StrictDoubleSpinBox(), StrictDoubleSpinBox()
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
        controls = QWidget()
        controls.setLayout(form)
        form.setContentsMargins(0, 0, 0, 0)
        inputs = ColumnScroll(controls, "VqeOptions")
        self.fade = ScrollFade(inputs, ctx)  # 下面還有內容時，底緣淡出提示
        setup.addWidget(inputs, 1)

        buttons = QHBoxLayout()
        self.run_button = QPushButton(ctx.tr("vqe.run"))
        self.run_button.setObjectName("VqeRun")
        self.stop_button = QPushButton(ctx.tr("vqe.stop"))
        self.stop_button.setObjectName("VqeStop")
        self.stop_button.setEnabled(False)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.stop_button)
        setup.addLayout(buttons)
        self.run_button.clicked.connect(self._start)
        self.stop_button.clicked.connect(self._cancel)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)  # 只有幾像素高，字會被切到剩上緣
        setup.addWidget(self.bar)
        stats = QGridLayout()
        stats.setColumnStretch(1, 1)
        stats.setVerticalSpacing(space(ctx, 1))
        self.values = {}
        for row, key in enumerate(("energy", "exact", "error", "relative")):
            value = _Value(ctx.tr("vqe.na"))
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setObjectName(f"VqeValue_{key}")
            stats.addWidget(QLabel(ctx.tr(f"vqe.{key}")), row, 0)
            stats.addWidget(value, row, 1)
            self.values[key] = value
        setup.addLayout(stats)
        self.note = QLabel(ctx.tr("vqe.note"))
        self.note.setWordWrap(True)
        self.note.setAlignment(Qt.AlignmentFlag.AlignTop)
        outcome.addWidget(self.note)
        self._plot_host = QVBoxLayout()
        outcome.addLayout(self._plot_host, 1)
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

    def heightForWidth(self, width: int) -> int:
        """外層的捲動區照這個決定面板多高。Qt 預設答的是設定全部攤開的高度，圖會被推到畫面外；
        設定自己會捲動，答最少要多高就好。"""
        return self._columns.minimumHeightForWidth(width)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:  # 換字級時面板大小沒變，但設定要更寬
            self._arrange()
        return super().event(event)

    def _arrange(self) -> None:
        columns, margins = self._columns, self._columns.contentsMargins()
        self._setup.layout().activate()  # 裡面的列重排之後，才問得到新的寬度
        setup = max(VQE_SETUP_WIDTH, self._setup.minimumSizeHint().width())
        plot = self.width() - margins.left() - margins.right() - columns.spacing() - setup
        wide = plot >= VQE_PLOT_MIN_WIDTH
        drawn = self._figure is not None and not self._figure.isHidden()
        columns.setDirection(
            QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom
        )
        self._setup.setMinimumWidth(setup if wide else 0)
        self._setup.setMaximumWidth(setup if wide else self.maximumWidth())
        if wide:
            shares = (0, 1)
        elif drawn:
            shares = self._stacked_heights()
        else:  # 還沒有圖就全部給設定
            shares = (1, 0)
        columns.setStretch(0, shares[0])
        columns.setStretch(1, shares[1])
        columns.activate()  # 現在就排好：晚一步的話，圖會先照舊的排法畫一張擠扁的

    def _stacked_heights(self) -> tuple[int, int]:
        """上下排時設定和圖各半。字比較高，一半放不下幾列設定時，圖讓一點出來。

        只改分配的比例，不加大最小高度：圖仍有自己的最小高度，矮的面板也不會因此要捲動。
        """
        columns, margins = self._columns, self._columns.contentsMargins()
        room = self.height() - margins.top() - margins.bottom() - columns.spacing()
        row = self.qubits.sizeHint().height() + max(0, self._form.verticalSpacing())
        options = self._inputs[0].minimumSizeHint().height()
        others = self._setup.minimumSizeHint().height() - options  # 按鈕、進度與數值
        setup = max(room // 2, others + VQE_OPTION_ROWS * row)
        return setup, max(1, room - setup)

    @staticmethod
    def _integer(low: int, high: int, value: int) -> QSpinBox:
        field = StrictSpinBox()
        field.setRange(low, high)
        field.setValue(value)
        return field

    def _project_changed(self) -> None:
        spec = self._store.spec
        too_large = spec is not None and spec.qubits > MAX_VQE_QUBITS
        if spec is None:
            hint = self.ctx.tr("vqe.project_hint")
        elif too_large:
            hint = self.ctx.tr("vqe.project_limit", size=spec.qubits, limit=MAX_VQE_QUBITS)
        else:
            hint = self.ctx.tr(f"physics.kind.{spec.kind}") + f" ({spec.qubits})"
        self.project.setEnabled(spec is not None and not too_large)
        self.project.setToolTip(hint)
        if self.project.isChecked():
            if spec is None or too_large:
                # 取消勾選同時使舊工作和已排入佇列的結果失效。
                self.project.setChecked(False)
                self._showing_project_limit = too_large
            else:
                self._inputs_changed()
        if self._showing_project_limit:
            self._showing_project_limit = too_large
            self.note.setText(hint if too_large else self.ctx.tr("vqe.note"))

    def _sync_source(self) -> None:
        manual = not self.project.isChecked()
        for field in (self.j, self.h, self.qubits, self.periodic, self.operator):
            self._form.setRowVisible(field, manual)
        for coupling in (self.j, self.h):
            coupling.setEnabled(not self.operator.text().strip())

    def _inputs_changed(self) -> None:
        self._showing_project_limit = False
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
        self._showing_project_limit = False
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
            key = "vqe.cancelled" if self.points else "vqe.cancelled_empty"
            self.note.setText(self.ctx.tr(key))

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
                self._arrange()
            return
        from matplotlib import rc_context
        from matplotlib.figure import Figure

        from qcs.core.viz.figures import mpl_rc
        from qcs.core.viz.scan_plot import add_line_header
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
            fig = Figure()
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
            add_line_header(fig, ax, tokens)
        if self._figure is None:
            self._figure = FigureView()
            self._figure.setMinimumHeight(RESULTS_FIGURE_MIN_HEIGHT)
            self._plot_host.addWidget(self._figure)
        self._figure.set_figure(fig)
        self._figure.show()
        self._arrange()
