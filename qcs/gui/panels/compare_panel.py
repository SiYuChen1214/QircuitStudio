"""「比較」面板：同一個電路，在「理想」與最多 3 種雜訊設定下並排比較。

- 要比較的設定：目前的雜訊設定、存過的雜訊設定檔、自己加入的假後端。理想那一組永遠都有。
- 按「執行比較」才算（每一種設定各跑一次完整的模擬，在背景執行緒）；結果帶 revision，
  電路改了就丟棄舊的、設定改了就標示為過期（鐵則 7）。
- 計算在 `qcs.core.sim.compare`（不需要 Qt、有單獨的測試）；這裡只負責選項與顯示。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.experiment import experiment_from_settings
from qcs.core.model.experiment import NoiseProfile
from qcs.core.noise.fake import source_for
from qcs.core.sim import SimCancelled, SimRequest
from qcs.core.sim.backends import BackendError, resolve_backend
from qcs.core.sim.compare import (
    MAX_COMPARE_PROFILES,
    CompareEntry,
    CompareResult,
    check_comparison,
    compare_backend,
    run_comparison,
)
from qcs.core.sim.worker import WorkerProcess
from qcs.core.viz import histogram_bar_at, histogram_figure
from qcs.gui.jobs.lifetime import keep_until_finished
from qcs.gui.metrics import (
    COMPARE_LIST_MIN_HEIGHT,
    COMPARE_NAME_CHARS,
    COMPARE_NOTE_MAX_WIDTH,
    RESULTS_FIGURE_MIN_HEIGHT,
    space,
)
from qcs.gui.motion import MotionStackedLayout
from qcs.gui.panels.noise_panel import FakeBackendDialog
from qcs.gui.panels.results import current_tokens
from qcs.gui.widgets.cards import Card, EmptyState
from qcs.gui.widgets.column_scroll import ColumnScroll
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.data_table import NAME, NUMBER, DataTable
from qcs.gui.widgets.flow_layout import FlowRow
from qcs.gui.widgets.layouts import discard_item
from qcs.gui.widgets.mpl_view import FigureView
from qcs.gui.widgets.result_status import set_stale_opacity
from qcs.gui.widgets.scroll_fade import ScrollFade

DASH = "—"
_JOBS: set[QThread] = set()


_WORKERS: set[WorkerProcess] = set()


def wait_for_jobs() -> None:
    """程式結束前等背景的比較做完（QThread 還在跑就被銷毀會讓程式當掉），再結束工作行程。"""
    for job in list(_JOBS):
        job.cancel()  # 工作行程裡的比較直接結束；執行緒版在下一種設定之前停
        job.wait(10000)
    for worker in list(_WORKERS):
        worker.stop()


_CONNECTED = False


class CompareJob(QThread):
    progressed = Signal(float, str)
    succeeded = Signal(object)
    failed = Signal(object)
    was_cancelled = Signal()

    def __init__(
        self,
        request: SimRequest,
        entries: list[CompareEntry],
        ideal_label: str,
        worker: WorkerProcess | None = None,
    ) -> None:
        super().__init__()
        self.request, self.entries, self.ideal_label = request, entries, ideal_label
        self.worker = worker
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            worker = self.worker
            if worker is not None:
                try:
                    worker.start()  # 開不起來就退回執行緒，不要讓比較失敗
                except (OSError, RuntimeError):
                    worker = None
            if worker is not None:
                # 在獨立行程裡算：不和介面搶同一個 GIL，介面不會被擋住；取消＝直接結束行程，立刻生效
                result = worker.run_blocking(
                    "qcs.core.sim.compare:run_comparison",
                    (self.request, self.entries, self.ideal_label),
                    cancelled=lambda: self._cancel,
                    progress=self.progressed.emit,
                )
            else:
                result = run_comparison(
                    self.request,
                    self.entries,
                    self.ideal_label,
                    progress=self.progressed.emit,
                    cancelled=lambda: self._cancel,
                )
            self.succeeded.emit(result)
        except SimCancelled:
            self.was_cancelled.emit()
        except Exception as exc:
            self.failed.emit(exc)


class ComparePanel(QWidget):
    USE_PROCESS = True  # 測試可以關掉，改用執行緒（比較快、不必啟動行程）

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self._worker: WorkerProcess | None = None
        self.setObjectName("ComparePanel")
        self.ctx = ctx
        global _CONNECTED
        if not _CONNECTED and QApplication.instance() is not None:
            QApplication.instance().aboutToQuit.connect(wait_for_jobs)
            _CONNECTED = True
        tr = ctx.tr
        self._basis = "Z"
        self._mode = "prob"
        self._backends: list[str] = []
        self._result: CompareResult | None = None
        self._result_key: tuple | None = None  # 算這份結果時的（shots, seed, 基底, 後端）
        self._job: CompareJob | None = None
        self._dirty = False  # 看不到的時候有新資料：等切換出來再重畫

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="CompareCard")
        outer.addWidget(card)
        body = card.body

        hint = QLabel(tr("compare.hint"))
        hint.setObjectName("CompareHint")
        hint.setWordWrap(True)
        hint.setProperty("qcsRole", "muted")
        body.addWidget(hint)
        columns = QHBoxLayout()
        body.addLayout(columns, 1)
        left = QVBoxLayout()
        columns.addLayout(left, 0)
        right = QVBoxLayout()
        columns.addLayout(right, 1)

        # ── 左：選項 ──
        self.entries_box = QWidget()
        self.entries_box.setObjectName("CompareEntries")
        self.entries_layout = QVBoxLayout(self.entries_box)
        self.entries_layout.setContentsMargins(0, 0, 0, 0)
        self.entries_layout.setSpacing(space(self.ctx, 1))
        self.entry_boxes: dict[str, QCheckBox] = {}
        scroll = ColumnScroll(self.entries_box, "CompareEntriesScroll")
        scroll.setMinimumHeight(COMPARE_LIST_MIN_HEIGHT)
        left.addWidget(scroll, 1)
        self.entries_fade = ScrollFade(scroll, ctx)  # 下面還有內容時，底緣淡出提示
        self.add_backend = QPushButton(tr("compare.add_backend"))
        self.add_backend.setObjectName("CompareAddBackend")
        self.add_backend.clicked.connect(self.pick_backend)
        self.run_button = QPushButton(tr("compare.run"))
        self.run_button.setObjectName("CompareRun")
        self.run_button.setProperty("qcsRole", "primary")
        self.run_button.clicked.connect(self.run)
        self.cancel_button = QPushButton(tr("compare.cancel"))
        self.cancel_button.setObjectName("CompareCancel")
        self.cancel_button.clicked.connect(self.cancel)
        row = QHBoxLayout()
        row.addWidget(self.run_button)
        row.addWidget(self.cancel_button)
        left.addLayout(row)
        left.addWidget(self.add_backend)
        self.note = QLabel("")
        self.note.setObjectName("CompareNote")
        self.note.setWordWrap(True)
        self.note.setProperty("qcsRole", "muted")
        self.note.setMaximumWidth(COMPARE_NOTE_MAX_WIDTH)
        left.addWidget(self.note)
        left.addStretch(0)

        # ── 右：結果 ──
        controls = FlowRow()  # 放不下就換行：整列的寬度不能撐開面板，圖的右邊會被切掉
        self.basis_control = SegmentedControl([("Z", "Z"), ("X", "X")], "Z")
        self.basis_control.changed.connect(self._set_basis)
        self.mode_control = SegmentedControl(
            [("counts", tr("results.mode.counts")), ("prob", tr("results.mode.prob"))], "prob"
        )
        self.mode_control.changed.connect(self._set_mode)
        controls.addWidget(self.basis_control)
        controls.addWidget(self.mode_control)
        # 底部面板又寬又矮：圖和表分成兩個畫面切換，各自佔滿整個寬度
        self.view_control = SegmentedControl(
            [("chart", tr("compare.view.chart")), ("table", tr("compare.view.table"))], "chart"
        )
        self.view_control.changed.connect(self._set_view)
        controls.addWidget(self.view_control)
        right.addWidget(controls)
        host = QWidget()
        self.stack = MotionStackedLayout(host, ctx)
        self.empty = EmptyState(tr("compare.empty.title"), tr("compare.empty.body"))
        result_view = QWidget()
        v = QStackedLayout(result_view)
        self.result_stack = v
        self.figure = FigureView()
        self.figure.setMinimumHeight(RESULTS_FIGURE_MIN_HEIGHT)
        v.addWidget(self.figure)
        self.table = DataTable(
            ctx,
            "CompareTable",
            [
                (tr("compare.col.setting"), NAME),
                (tr("compare.col.fidelity"), NUMBER),
                (tr("compare.col.zz"), NUMBER),
                (tr("compare.col.xx"), NUMBER),
                (tr("compare.col.tvd"), NUMBER),
            ],
        )
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        v.addWidget(self.table)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(result_view)
        right.addWidget(host, 1)
        self._fade_target = host

        ctx.noise_profiles.changed.connect(lambda *_a: self._refresh_entries())
        ctx.document.changed.connect(lambda _r: self._sync_stale())
        ctx.settings.changed.connect(lambda k: self._sync_stale() if k.startswith("sim.") else None)
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(lambda _t: self._request_refresh())
        self._refresh_entries()
        self._sync_buttons()
        self._refresh()

    def heightForWidth(self, width: int) -> int:
        """外層的捲動區照這個決定面板多高。Qt 預設照表格的建議高度（192 px）算，面板比看得到的範圍高，
        圖的橫軸就在畫面外；答最少要多高就好。"""
        return self.layout().minimumHeightForWidth(width)

    # ── 要比較的設定 ───────────────────────────────────
    def _entry_specs(self) -> list[tuple[str, str]]:
        """（key, 顯示名稱）。key：current、profile:名稱、backend:名稱。"""
        tr = self.ctx.tr
        specs = [("current", tr("compare.current"))]
        profiles, _warnings = self.ctx.noise_profiles.list_profiles()
        specs += [(f"profile:{p.name}", p.name) for p in profiles]
        specs += [(f"backend:{name}", tr("compare.backend", name=name)) for name in self._backends]
        return specs

    def _refresh_entries(self) -> None:
        checked = self.checked_keys() if self.entry_boxes else {"current"}
        while self.entries_layout.count():
            widget = discard_item(self.entries_layout, 0)
            if widget is not None:
                widget.deleteLater()
        self.entry_boxes = {}
        metrics = self.entries_box.fontMetrics()
        longest = metrics.horizontalAdvance("國" * COMPARE_NAME_CHARS)
        for key, label in self._entry_specs():
            # 設定檔的名稱可以很長。照全名排的話，這一欄會把右邊的圖推出畫面；頭尾都留著才分得出是哪一份
            box = QCheckBox(metrics.elidedText(label, Qt.TextElideMode.ElideMiddle, longest))
            if box.text() != label:
                box.setToolTip(label)
            box.setChecked(key in checked)
            box.toggled.connect(lambda _on, b=box: self._on_entry_changed(b))
            self.entries_layout.addWidget(box)
            self.entry_boxes[key] = box
        self.entries_layout.addStretch(1)
        self._sync_buttons()

    def checked_keys(self) -> set[str]:
        return {key for key, box in self.entry_boxes.items() if box.isChecked()}

    def set_checked(self, keys: set[str]) -> None:
        for key, box in self.entry_boxes.items():
            box.blockSignals(True)
            box.setChecked(key in keys)
            box.blockSignals(False)
        self._sync_buttons()

    def _on_entry_changed(self, box: QCheckBox) -> None:
        if len(self.checked_keys()) > MAX_COMPARE_PROFILES:
            box.blockSignals(True)
            box.setChecked(False)  # 超過上限：退回剛剛勾的那個
            box.blockSignals(False)
            self.note.setText(self.ctx.tr("compare.limit", n=MAX_COMPARE_PROFILES))
        else:
            self.note.setText("")
        self._sync_buttons()

    def pick_backend(self) -> FakeBackendDialog:
        dialog = FakeBackendDialog(self.ctx, self.window())

        def done() -> None:
            if dialog.chosen:
                self.add_fake_backend(dialog.chosen)

        dialog.accepted.connect(done)
        self.ctx.services["compare_backend_dialog"] = dialog
        dialog.open()
        return dialog

    def add_fake_backend(self, name: str) -> None:
        if name not in self._backends:
            self._backends.append(name)
        keys = self.checked_keys()
        self._refresh_entries()
        if len(keys) < MAX_COMPARE_PROFILES:
            self.set_checked(keys | {f"backend:{name}"})

    def _noise_for(self, key: str) -> NoiseProfile | None:
        kind, _, name = key.partition(":")
        if kind == "current":
            return experiment_from_settings(self.ctx.settings).noise
        if kind == "profile":
            return self.ctx.noise_profiles.get(name)
        if kind == "backend":
            return NoiseProfile(True, source=source_for(name))
        return None

    def selected_entries(self) -> list[CompareEntry]:
        labels = dict(self._entry_specs())
        out = []
        for key in self.entry_boxes:
            if not self.entry_boxes[key].isChecked():
                continue
            noise = self._noise_for(key)
            if noise is not None:
                out.append(CompareEntry(labels[key], noise))
        return out

    # ── 執行 ───────────────────────────────────────────
    @property
    def running(self) -> bool:
        return self._job is not None and self._job.isRunning()

    def _sync_buttons(self) -> None:
        running = self.running
        self.run_button.setEnabled(not running and bool(self.checked_keys()))
        self.cancel_button.setVisible(running)
        self.add_backend.setEnabled(not running)
        self.entries_box.setEnabled(not running)

    def run(self) -> bool:
        if self.running:
            return False
        ctx, tr = self.ctx, self.ctx.tr
        entries = self.selected_entries()
        if not entries:
            self.note.setText(tr("compare.none_checked"))
            return False
        experiment = experiment_from_settings(ctx.settings)
        backend = compare_backend(experiment.backend)
        try:
            check_comparison(
                backend,
                entries,
                ctx.document.model.num_qubits,
                title=ctx.backend_title(resolve_backend(backend)),
            )
        except BackendError as exc:
            self.note.setText(str(exc))
            return False
        request = SimRequest(ctx.document.model.snapshot(), experiment, ctx.document.revision)
        job = CompareJob(request, entries, tr("results.ideal"), self._get_worker())
        job.progressed.connect(lambda f, label: self._on_progress(f, label, len(entries)))
        key = self._key(experiment)
        job.succeeded.connect(lambda result: self._on_done(result, key))
        job.failed.connect(self._on_failed)
        job.was_cancelled.connect(lambda: self.note.setText(tr("compare.cancelled")))
        job.finished.connect(self._sync_stale)  # 計算期間可能已換過設定
        job.finished.connect(self._sync_buttons)
        self._job = job
        keep_until_finished(job, _JOBS)
        self.note.setText(tr("compare.running"))
        job.start()
        self._sync_buttons()  # 要在 start() 之後：這時 running 才是 True，取消按鈕才會出現
        return True

    def _get_worker(self) -> WorkerProcess | None:
        """常駐的工作行程（第一次用到才開，之後重複用，假後端的雜訊模型也留在裡面）。"""
        if not self.USE_PROCESS:
            return None
        if self._worker is None:
            worker = self._worker = WorkerProcess()
            _WORKERS.add(worker)
            # 面板被銷毀（視窗關閉）時一起結束行程，不留下沒人管的行程
            self.destroyed.connect(lambda *_a, w=worker: (w.stop(), _WORKERS.discard(w)))
        return self._worker

    def prestart_worker(self) -> None:
        """比較面板第一次出現時先把行程開好，按「執行比較」時就不必等它啟動。"""
        worker = self._get_worker()
        if worker is not None and not worker.alive:
            try:
                worker.start()
            except (OSError, RuntimeError):
                self._worker = None  # 開不起來就退回執行緒

    def cancel(self) -> None:
        if self.running:
            self._job.cancel()

    @staticmethod
    def _key(experiment: Any) -> tuple:
        backend = compare_backend(experiment.backend)
        return (experiment.shots, experiment.seed, experiment.bases, backend)

    def _on_progress(self, fraction: float, label: str, total: int) -> None:
        if label != "done":
            done = round(fraction * total) + 1
            self.note.setText(self.ctx.tr("compare.progress", i=done, n=total, label=label))

    def _on_done(self, result: CompareResult, key: tuple) -> None:
        if result.revision != self.ctx.document.revision:
            self.note.setText(self.ctx.tr("compare.discarded"))  # 算的時候電路改了：丟掉（鐵則 7）
            return
        self._result, self._result_key = result, key
        self.note.setText("")
        self._request_refresh()
        self._sync_stale(arrived=self.isVisible())

    def _on_failed(self, exc: Exception) -> None:
        self.note.setText("")
        self.ctx.report_error("compare.run", exc)

    # ── 顯示 ───────────────────────────────────────────
    def _set_basis(self, basis: str) -> None:
        self._basis = basis
        self._refresh()

    def _set_view(self, view: str) -> None:
        self.result_stack.setCurrentWidget(self.table if view == "table" else self.figure)
        self.basis_control.setEnabled(True)
        self.mode_control.setVisible(view == "chart")

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        self._refresh()

    def save_state(self) -> dict:
        return {
            "basis": self._basis,
            "mode": self._mode,
            "backends": list(self._backends),
            "checked": sorted(self.checked_keys()),
        }

    def restore_state(self, state: dict) -> None:
        basis, mode = state.get("basis", "Z"), state.get("mode", "prob")
        if basis in ("Z", "X") and mode in ("counts", "prob"):
            self._basis, self._mode = basis, mode
            self.basis_control.set_value(basis)
            self.mode_control.set_value(mode)
        self._backends = [b for b in state.get("backends", []) if isinstance(b, str)]
        keys = {k for k in state.get("checked", []) if isinstance(k, str)}
        self._refresh_entries()
        if keys:
            self.set_checked(keys)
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
        if self._result is None:
            return False
        key = self._key(experiment_from_settings(self.ctx.settings))
        return self._result.revision != self.ctx.document.revision or key != self._result_key

    def _sync_stale(self, *, arrived: bool = False) -> None:
        stale = self.is_stale()
        set_stale_opacity(self._fade_target, stale, self.ctx, arrived=arrived)
        if stale and not self.running and self._result is not None:
            self.note.setText(self.ctx.tr("compare.stale"))
        elif not stale and self.note.text() == self.ctx.tr("compare.stale"):
            self.note.setText("")

    def _refresh(self) -> None:
        tr = self.ctx.tr
        result = self._result
        if result is None:
            self.stack.setCurrentWidget(self.empty)
            return
        available = set(result.bases)
        self.basis_control.set_options_enabled({b: b in available for b in ("Z", "X")})
        if self._basis not in available:
            self._basis = sorted(available)[0]
            self.basis_control.set_value(self._basis)
        basis = self._basis
        series = {row.label: row.counts[basis] for row in result.rows if basis in row.counts}
        order = tr("results.title.classical") if result.measure_bits else ""
        self.figure.set_figure(
            histogram_figure(
                series,
                result.measure_bits or result.num_qubits,
                current_tokens(self.ctx),
                title=[tr(f"results.title.{basis.lower()}"), order],
                mode=self._mode,
                value_labels=False,  # 四組長條上的數字會擠在一起，滑鼠指著時由 bar_tip 顯示
                compact=True,
            )
        )
        self.figure.set_tips(self.bar_tip, current_tokens(self.ctx))
        self._fill_table(result, basis)
        self.stack.setCurrentWidget(self.stack.widget(1))
        self._sync_stale()

    def bar_tip(self, event) -> tuple[str, str] | None:
        """滑鼠指著的長條：（基底態, 每一種設定的次數與機率）。"""
        found = histogram_bar_at(self.figure.figure, event.inaxes, event.xdata, event.ydata)
        if found is None:
            return None
        (state, values), shots = found, self._result.shots
        probs = {n: v if self._mode == "prob" else v / shots for n, v in values.items()}
        return state, "\n".join(
            self.ctx.tr("results.bar_tip", name=n, count=f"{round(p * shots):,}", prob=f"{p:.2%}")
            for n, p in probs.items()
        )

    def _fill_table(self, result: CompareResult, basis: str) -> None:
        def parity(row, b) -> str:
            return f"{row.parity[b]:+.3f}" if b in row.parity else DASH

        with self.table.filling():
            self.table.setRowCount(len(result.rows))
            for r, row in enumerate(result.rows):
                cells = (
                    row.label,
                    f"{row.fidelity:.4f}" if row.fidelity is not None else DASH,
                    parity(row, "Z"),
                    parity(row, "X"),
                    f"{row.tvd[basis]:.1%}" if basis in row.tvd else DASH,
                )
                for c, text in enumerate(cells):
                    self.table.put(r, c, text)
