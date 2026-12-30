"""「量子資訊」面板：純度與熵、糾纏（任意二分）、對參考的保真度與跡距離、過程保真度、
Pauli 期望值、精確機率對取樣機率。

數字都由 `qcs.app.info_report.build_report` 算（不需要 Qt、有單獨的測試）；這裡只負責選項與顯示。
- 理想的純態：`ctx.results.statevector`，改電路就自動更新（D4）。
- 含雜訊的密度矩陣：`ctx.results.result.density_matrix`（按「執行」後才有）。
- 過程保真度（理想么正 vs 含雜訊通道）要用 Aer 的 superop，在背景執行緒算，結果帶 revision，過期就丟掉。
不適用的項目顯示「—」，並用一行白話說明為什麼（混合態沒有糾纏熵、3 個位元沒有 concurrence…）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.experiment import experiment_from_settings
from qcs.app.info_report import (
    MAX_INFO_QUBITS,
    InfoReport,
    build_report,
    exact_probabilities,
)
from qcs.app.step_inspector import displayed_ideal, displayed_noisy, inspector_of
from qcs.core import bitorder
from qcs.core.analysis import info
from qcs.core.analysis.info import AnalysisError
from qcs.core.analysis.reference import (
    IDEAL,
    reference_choices,
    reference_operator,
    reference_state,
)
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import NoiseProfile
from qcs.core.sim.channel import MAX_CHANNEL_QUBITS, circuit_operator, noisy_channel
from qcs.core.templates import TEMPLATES
from qcs.gui.dialogs.template_dialog import template_title
from qcs.gui.jobs.lifetime import keep_until_finished
from qcs.gui.metrics import space
from qcs.gui.motion import MotionStackedLayout
from qcs.gui.panels.results import _ResultPanel, _unavailable_text
from qcs.gui.widgets.cards import Card, EmptyState
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.elided_combo import ElidedCombo
from qcs.gui.widgets.result_status import status_row
from qcs.gui.widgets.step_banner import StepBanner

DASH = "—"


def fmt(value: float) -> str:
    """顯示用：浮點的雜訊（3e-16）當作 0，其餘最多 6 位有效數字。"""
    return f"{round(float(value), 9) + 0.0:.6g}"


_JOBS: set[QThread] = set()


def wait_for_jobs() -> None:
    """程式結束前等背景的通道計算做完（QThread 還在跑就被銷毀會讓程式當掉）。"""
    for job in list(_JOBS):
        job.requestInterruption()
        job.wait(10000)


_CONNECTED = False
MAX_SUBSYSTEM_BOXES = 10


class _ChannelJob(QThread):
    """背景算「理想么正 vs 含雜訊通道」的過程保真度。Aer 不能在介面執行緒跑。"""

    done = Signal(int, object, object, str)  # revision, F_pro, F_avg, 錯誤說明

    def __init__(self, revision: int, snapshot: dict, noise) -> None:
        super().__init__()
        self.revision, self.snapshot, self.noise = revision, snapshot, noise

    def run(self) -> None:
        try:
            if self.isInterruptionRequested():
                return
            model = CircuitModel.from_snapshot(self.snapshot)
            target = circuit_operator(model)
            if self.isInterruptionRequested():
                return
            channel = noisy_channel(model, self.noise)
            if self.isInterruptionRequested():
                return
            self.done.emit(
                self.revision,
                info.process_fidelity(channel, target),
                info.average_gate_fidelity(channel, target),
                "",
            )
        except AnalysisError as exc:
            self.done.emit(self.revision, None, None, str(exc))
        except Exception as exc:
            self.done.emit(self.revision, None, None, f"{type(exc).__name__}: {exc}")


class QuantumInfoPanel(_ResultPanel):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx, "QuantumInfoPanel", uses_statevector=True)
        global _CONNECTED
        if not _CONNECTED and QApplication.instance() is not None:
            QApplication.instance().aboutToQuit.connect(wait_for_jobs)
            _CONNECTED = True
        ctx.results.sample_result_changed.connect(lambda *_a: self.request_refresh())
        tr = ctx.tr
        self.values: dict[str, QLabel] = {}
        self._closing = False
        self._job: _ChannelJob | None = None
        # 已經算過（或正在算）的通道是哪一版電路、哪一份雜訊。兩個都要比：只改雜訊時 revision 不變
        self._channel_key: tuple[int, NoiseProfile] | None = None
        self._channel_text = ""  # 過程保真度的顯示（算完才有，對應 _channel_key）
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(250)
        self._debounce.timeout.connect(self._start_channel_job)
        ctx.settings.changed.connect(
            lambda k: self._on_noise_changed() if k.startswith("sim.") else None
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="QuantumInfoCard")
        outer.addWidget(card)
        self.state_bar = StepBanner(ctx, source=lambda: self.source.value)
        card.body.addLayout(status_row(self.status_bar, self.state_bar))
        self.stack_host = QWidget()
        self.stack = MotionStackedLayout(self.stack_host, ctx)
        self.empty = EmptyState(tr("results.empty.info.title"), tr("results.empty.info.body"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        self.form = QVBoxLayout(body)
        self.form.setContentsMargins(0, 0, space(ctx, 2), 0)
        scroll.setWidget(body)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(scroll)
        card.body.addWidget(self.stack_host, 1)
        self._fade_target = self.stack_host

        # ── 選項：態的來源、參考 ──
        options = QHBoxLayout()
        self.source = SegmentedControl(
            [("ideal", tr("results.adv.source.ideal")), ("noisy", tr("results.adv.source.noisy"))],
            "ideal",
        )
        self.source.setObjectName("InfoSource")
        self.source.changed.connect(lambda _k: self.refresh())
        options.addWidget(self.source)
        options.addWidget(QLabel(tr("info.reference")))
        self.reference_box = ElidedCombo()
        self.reference_box.setObjectName("InfoReference")
        # 依「最少字數」決定寬度：照最長的範本名稱算的話，整個面板跟著變寬，右邊連箭頭都被切掉。
        # 展開的清單照樣顯示完整名稱，提示也讀得到
        self.reference_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.reference_box.setMinimumContentsLength(16)
        self.reference_box.currentTextChanged.connect(self.reference_box.setToolTip)
        self.reference_box.currentIndexChanged.connect(lambda _i: self.refresh())
        options.addWidget(self.reference_box, 1)
        self.form.addLayout(options)
        self.source_note = self._muted("InfoSourceNote")
        self.form.addWidget(self.source_note)

        # ── 基本 ──
        self._section("info.section.basic")
        self._grid = self._rows(
            [("purity", "info.purity"), ("entropy", "info.entropy")], tip_prefix="info.tip"
        )
        # ── 糾纏 ──
        self._section("info.section.entangle")
        self.subsystem_row = QHBoxLayout()
        self.subsystem_boxes: list[QCheckBox] = []
        self.subsystem_label = QLabel(tr("info.subsystem"))
        self.subsystem_row.addWidget(self.subsystem_label)
        self.subsystem_row.addStretch(1)
        self.form.addLayout(self.subsystem_row)
        self._rows(
            [
                ("entanglement_entropy", "info.entanglement_entropy"),
                ("negativity", "info.negativity"),
                ("mutual_information", "info.mutual_information"),
                ("concurrence", "info.concurrence"),
                ("schmidt", "info.schmidt"),
            ],
            tip_prefix="info.tip",
        )
        # ── 對參考 ──
        self._section("info.section.reference")
        self._rows(
            [
                ("state_fidelity", "info.state_fidelity"),
                ("trace_distance", "info.trace_distance"),
                ("process_noisy", "info.process_noisy"),
                ("process_reference", "info.process_reference"),
            ],
            tip_prefix="info.tip",
        )
        # ── Pauli ──
        self._section("info.section.pauli")
        self.pauli_input = QLineEdit()
        self.pauli_input.setObjectName("InfoPauliInput")
        self.pauli_input.setPlaceholderText(tr("info.pauli.placeholder"))
        self.pauli_input.editingFinished.connect(self.refresh)
        self.form.addWidget(self.pauli_input)
        self.pauli_result = self._muted("InfoPauliResult", word_wrap=True)
        self.pauli_result.setProperty("qcsRole", "")
        self.form.addWidget(self.pauli_result)
        # ── 精確 vs 取樣 ──
        self._section("info.section.sampling")
        self.sampling = self._muted("InfoSampling", word_wrap=True)
        self.sampling.setProperty("qcsRole", "")
        self.form.addWidget(self.sampling)
        self.notes = self._muted("InfoNotes", word_wrap=True)
        self.form.addWidget(self.notes)
        self.form.addStretch(1)
        self.refresh()

    # ── 小工具 ─────────────────────────────────────────
    def _muted(self, name: str, *, word_wrap: bool = True) -> QLabel:
        label = QLabel("")
        label.setObjectName(name)
        label.setProperty("qcsRole", "muted")
        label.setWordWrap(word_wrap)
        return label

    def _section(self, key: str) -> None:
        title = QLabel(self.ctx.tr(key))
        title.setProperty("qcsRole", "title")
        self.form.addSpacing(6)
        self.form.addWidget(title)

    def _rows(self, rows: list[tuple[str, str]], *, tip_prefix: str) -> QGridLayout:
        grid = QGridLayout()
        for r, (field, title_key) in enumerate(rows):
            name = QLabel(self.ctx.tr(title_key))
            tip_key = f"{tip_prefix}.{field}"
            if self.ctx.catalog.has(tip_key):
                name.setToolTip(self.ctx.tr(tip_key))
            value = QLabel(DASH)
            value.setObjectName(f"Info_{field}")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(name, r, 0)
            grid.addWidget(value, r, 1)
            self.values[field] = value
        grid.setColumnMinimumWidth(0, 200)  # 各區的數字對齊在同一直行
        grid.setColumnStretch(1, 1)
        self.form.addLayout(grid)
        return grid

    def _set(self, field: str, text: str | None, reason: str = "") -> None:
        label = self.values[field]
        label.setText(text if text is not None else DASH)
        label.setToolTip(reason)

    # ── 選項 ───────────────────────────────────────────
    def _uses_sampled_result(self) -> bool:
        source = getattr(self, "source", None)
        return source is not None and source.value == "noisy"

    def selected_subsystem(self) -> tuple[int, ...]:
        return tuple(i for i, box in enumerate(self.subsystem_boxes) if box.isChecked())

    def _sync_subsystem_boxes(self, n: int) -> None:
        if len(self.subsystem_boxes) == min(n, MAX_SUBSYSTEM_BOXES):
            return
        had_boxes = bool(self.subsystem_boxes)
        keep = (
            {i for i, box in enumerate(self.subsystem_boxes) if box.isChecked()}
            if had_boxes
            else {0}
        )
        for box in self.subsystem_boxes:
            self.subsystem_row.removeWidget(box)
            box.deleteLater()
        self.subsystem_boxes = []
        for q in range(min(n, MAX_SUBSYSTEM_BOXES)):
            box = QCheckBox(f"q{q}")
            box.setChecked(q in keep and q < n)
            box.toggled.connect(lambda _c: self.refresh())
            self.subsystem_row.insertWidget(1 + q, box)
            self.subsystem_boxes.append(box)

    def _sync_references(self, n: int) -> None:
        choices = reference_choices(n)
        ids = [c.id for c in choices]
        if [self.reference_box.itemData(i) for i in range(self.reference_box.count())] == ids:
            return
        current = self.reference_box.currentData() or IDEAL
        self.reference_box.blockSignals(True)
        self.reference_box.clear()
        for choice in choices:
            self.reference_box.addItem(self._reference_title(choice), choice.id)
        self.reference_box.setCurrentIndex(max(0, self.reference_box.findData(current)))
        self.reference_box.blockSignals(False)
        self.reference_box.setToolTip(self.reference_box.currentText())

    def _reference_title(self, choice) -> str:
        tr = self.ctx.tr
        if choice.id == IDEAL:
            return tr("info.reference.ideal")
        if choice.id == "zero":
            return tr("info.reference.zero")
        if choice.id == "plus":
            return tr("info.reference.plus")
        template = TEMPLATES.get(choice.template_id or "")
        return tr(
            "info.reference.template",
            title=template_title(self.ctx, template) if template else choice.id,
        )

    # ── 重畫 ───────────────────────────────────────────
    def _state(self) -> tuple[object | None, str]:
        """（要分析的態, 提醒）。選「含雜訊」就用模擬結果裡的 ρ；沒有就退回理想態並說明。"""
        ctx = self.ctx
        noisy = displayed_noisy(ctx)
        self.source.set_options_enabled({"noisy": noisy is not None})
        if self.source.value == "noisy":
            if noisy is not None:
                return noisy, ""
            self.source.set_value("ideal")
            return displayed_ideal(ctx), ctx.tr("results.adv.noisy_missing")
        return displayed_ideal(ctx), ""

    def refresh(self) -> None:
        self.state_bar.update_state()
        ctx = self.ctx
        model = ctx.document.model
        n = model.num_qubits
        state, remark = self._state()
        if state is None:
            self.empty.title_label.setText(ctx.tr("results.empty.info.title"))
            self.empty.body_label.setText(_unavailable_text(ctx, "results.empty.info.body"))
            self.stack.setCurrentWidget(self.empty)
            return
        self._sync_subsystem_boxes(n)
        self._sync_references(n)
        self.source_note.setText(remark or ctx.tr(f"info.note.source.{self.source.value}"))
        reference, ref_note = self._reference_state(n)
        result = ctx.results.result
        counts = None
        exact = None
        stale_sample = result is not None and ctx.results.is_stale(ctx.current_config_hash())
        stepping = inspector_of(ctx).override() is not None  # 取樣結果只對最後的態有意義
        if (
            not stepping
            and not stale_sample
            and result is not None
            and result.statevector is not None
            and result.measure_bits == 0
        ):
            counts = result.bases["Z"].ideal_counts if "Z" in result.bases else None
            if n <= MAX_INFO_QUBITS:  # 太大的態面板只顯示說明，不必先建一個幾十萬項的字典
                exact = exact_probabilities(result.statevector)
        chosen_subsystem = self.selected_subsystem()
        empty_subsystem = bool(self.subsystem_boxes) and not chosen_subsystem
        try:
            report = build_report(
                state,
                subsystem=chosen_subsystem or (0,),
                reference=reference,
                pauli_text=self.pauli_input.text(),
                exact_probabilities=exact,
                counts=counts,
            )
        except AnalysisError as exc:
            self.empty.title_label.setText(ctx.tr("results.adv.cannot_draw"))
            self.empty.body_label.setText(str(exc))
            self.stack.setCurrentWidget(self.empty)
            return
        if empty_subsystem:
            msg = ctx.tr("info.subsystem.empty")
            report.entanglement_entropy = None
            report.negativity = None
            report.mutual_information = None
            report.schmidt = None
            for field in ("entanglement_entropy", "negativity", "mutual_information", "schmidt"):
                report.reasons[field] = msg
        if ref_note:
            report.reasons["state_fidelity"] = report.reasons["trace_distance"] = ref_note
            report.state_fidelity = report.trace_distance = None
        self.stack.setCurrentWidget(self.stack.widget(1))
        self._show(report)
        if stale_sample and not stepping:
            self.sampling.setText(ctx.tr("info.sampling.stale"))
        self._show_process(n)
        self._apply_state()

    def _reference_state(self, n: int):
        """（參考態, 說明）。「理想結果」：含雜訊的態對理想態；理想態對自己沒有意義。"""
        ctx = self.ctx
        ref_id = self.reference_box.currentData() or IDEAL
        try:
            if ref_id == IDEAL:
                if self.source.value == "ideal":
                    return None, ctx.tr("info.reason.ideal_vs_itself")
                return displayed_ideal(ctx), ""
            return reference_state(ref_id, n), ""
        except AnalysisError as exc:
            return None, str(exc)

    def _show(self, r: InfoReport) -> None:
        tr = self.ctx.tr
        self._set("purity", fmt(r.purity))
        self._set("entropy", tr("info.value.bits", v=fmt(r.entropy)))
        reasons = r.reasons

        def show(field: str, value, render) -> None:
            self._set(field, render(value) if value is not None else None, reasons.get(field, ""))

        show(
            "entanglement_entropy",
            r.entanglement_entropy,
            lambda v: tr("info.value.bits", v=fmt(v)),
        )
        show("negativity", r.negativity, fmt)
        show(
            "mutual_information",
            r.mutual_information,
            lambda v: tr("info.value.bits", v=fmt(v)),
        )
        show("concurrence", r.concurrence, fmt)
        show("state_fidelity", r.state_fidelity, fmt)
        show("trace_distance", r.trace_distance, fmt)
        if r.schmidt is not None:
            top = ", ".join(f"{c:.4f}" for c in r.schmidt.coefficients[:6])
            self._set("schmidt", tr("info.value.schmidt", rank=r.schmidt.rank, values=top))
        else:
            self._set("schmidt", None, reasons.get("schmidt", ""))
        # Pauli
        if r.pauli is not None:
            lines = [
                tr("info.pauli.value", value=f"{r.pauli.value:+.6f}", std=f"{r.pauli.std:.4f}")
            ]
            if len(r.pauli.terms) > 1:
                lines += [
                    lmsg("gui.panels.quantum_info.01", c=c, p=bitorder.pauli_to_display(p), v=v)
                    for c, p, v in r.pauli.terms
                ]
            self.pauli_result.setText("\n".join(lines))
        elif "pauli" in reasons:
            self.pauli_result.setText(reasons["pauli"])
        else:
            self.pauli_result.setText(tr("info.pauli.hint"))
        # 精確 vs 取樣
        if r.comparison is not None:
            c = r.comparison
            worst = max(c.rows, key=lambda row: abs(row.z) if row.z is not None else 0.0)
            self.sampling.setText(
                tr(
                    "info.sampling.summary", shots=c.shots, tv=f"{c.total_variation:.4f}",
                    z=f"{c.max_abs_z:.2f}", outcome=bitorder.to_display(worst.outcome), exact=f"{worst.exact:.4f}",
                    sampled=f"{worst.sampled:.4f}",
                )
            )  # fmt: skip
        else:
            self.sampling.setText(reasons.get("comparison") or tr("info.sampling.none"))
        notes = [
            text
            for key, text in reasons.items()
            if key in ("entanglement_entropy", "schmidt") and text
        ]
        self.notes.setText("\n".join(dict.fromkeys(notes)))

    # ── 過程保真度 ─────────────────────────────────────
    def prepare_shutdown(self) -> _ChannelJob | None:
        """不再排新工作；Aer 呼叫中不能強制中止，讓它在下一個計算邊界離開。"""
        self._closing = True
        self._debounce.stop()
        if self._job is not None and self._job.isRunning():
            self._job.requestInterruption()
            return self._job
        return None

    def _wanted_channel(self) -> tuple[int, NoiseProfile]:
        return self.ctx.document.revision, experiment_from_settings(self.ctx.settings).noise

    def _on_noise_changed(self) -> None:
        """改雜訊不會重算精確態，面板不會收到重畫的通知，但過程保真度要跟著換。"""
        if not self.isVisible():
            self._stale = True  # 切換出來時再畫
        elif self.stack.currentWidget() is not self.empty:
            self.refresh()  # 取樣的有效性與過程保真度須同時跟新設定更新

    def _show_process(self, n: int) -> None:
        if self._closing:
            return
        ctx, tr = self.ctx, self.ctx.tr
        model = ctx.document.model
        # 目前電路 vs 參考電路（兩個么正矩陣，不經過 Aer，很快）
        ref_id = self.reference_box.currentData() or IDEAL
        if ref_id == IDEAL or n > MAX_CHANNEL_QUBITS:
            reason = (
                tr("info.reason.pick_reference")
                if ref_id == IDEAL
                else tr("info.reason.process_qubits", limit=MAX_CHANNEL_QUBITS)
            )
            self._set("process_reference", None, reason)
        else:
            try:
                f = info.process_fidelity(circuit_operator(model), reference_operator(ref_id, n))
                self._set("process_reference", f"{f:.6g}")
            except AnalysisError as exc:
                self._set("process_reference", None, str(exc))
        # 理想 vs 含雜訊通道（Aer，背景）
        experiment = experiment_from_settings(ctx.settings)
        if not experiment.noise.enabled:
            self._set("process_noisy", None, tr("info.reason.noise_off"))
        elif n > MAX_CHANNEL_QUBITS:
            self._set(
                "process_noisy", None, tr("info.reason.process_qubits", limit=MAX_CHANNEL_QUBITS)
            )
        else:
            if self._channel_key == self._wanted_channel() and self._channel_text:
                self._set("process_noisy", self._channel_text)
            else:
                self._set("process_noisy", tr("info.computing"))
                self._debounce.start()

    def _start_channel_job(self) -> None:
        if self._closing:
            return
        ctx = self.ctx
        if self._job is not None and self._job.isRunning():
            self._debounce.start()  # 上一個還在算：等它算完再看要不要重算
            return
        revision, noise = self._wanted_channel()
        if not noise.enabled or ctx.document.model.num_qubits > MAX_CHANNEL_QUBITS:
            return
        if self._channel_key == (revision, noise) and self._channel_text:
            return  # 改了又改回來：手上的就是要的
        self._channel_key = revision, noise
        self._channel_text = ""
        job = _ChannelJob(revision, ctx.document.model.snapshot(), noise)
        job.done.connect(self._channel_done)
        keep_until_finished(job, _JOBS)
        self._job = job
        job.start()

    def _channel_done(self, revision: int, f_pro, f_avg, error: str) -> None:
        if self._closing:
            return
        ctx = self.ctx
        # 算的時候電路或雜訊又改了：丟掉（鐵則 7），重算現在的
        if revision != ctx.document.revision or self._channel_key != self._wanted_channel():
            self._channel_key = None
            if self.isVisible():
                self._debounce.start()
            return
        if error:
            self._set("process_noisy", None, error)
            return
        self._channel_text = ctx.tr("info.value.process", pro=f"{f_pro:.6g}", avg=f"{f_avg:.6g}")
        self._set("process_noisy", self._channel_text)
