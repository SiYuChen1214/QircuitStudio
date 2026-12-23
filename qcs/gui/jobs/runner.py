"""背景計算：介面執行緒絕不呼叫 Aer（CONVENTIONS.md 鐵則 7）。

- 精確狀態向量：電路一改就（稍等一下，合併連續的編輯）在小執行緒算，自動更新（D4）。
- 取樣＋雜訊：按「執行」才算（D4）。位元數少用執行緒（取消在階段之間生效）；
  位元數多用常駐工作行程（取消＝結束行程，立即生效，D2）。
- 用 MPS 取樣而且可能截斷時，同時在工作行程裡估計保真度，兩件事都做完才交出結果。
- 結果都帶 revision，到達時若已過期就丟棄。
"""

from __future__ import annotations

import logging
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtWidgets import QMessageBox

from qcs.app.context import AppContext
from qcs.app.experiment import experiment_from_settings
from qcs.core.mitigation import MitigationError, mitigate_result
from qcs.core.noise.fake import fake_backend_name
from qcs.core.resources import available_memory, check_memory, format_bytes
from qcs.core.sim import SimCancelled, SimRequest, compute_statevector, run_simulation
from qcs.core.sim.backends import (
    DEFAULT_BACKEND,
    BackendError,
    check_supported,
    effective_backend_id,
    resolve_backend,
)
from qcs.core.sim.service import MAX_FIDELITY_QUBITS, MAX_STATEVECTOR_QUBITS
from qcs.core.sim.worker import WorkerProcess
from qcs.gui.dialogs import release_when_closed

if TYPE_CHECKING:
    from qcs.core.sim import SimResult
    from qcs.core.sim.truncation import MpsFidelity

log = logging.getLogger(__name__)

SV_DEBOUNCE_MS = 120


def may_truncate(request: SimRequest) -> bool:
    """這次取樣的 MPS 會不會截斷：會的話，取樣時要同時檢查。"""
    backend = resolve_backend(request.experiment.backend)
    return backend.may_truncate(request.circuit["num_qubits"])


class SimJob(QThread):
    progressed = Signal(float, str)
    succeeded = Signal(object)
    failed = Signal(object)
    was_cancelled = Signal()

    def __init__(self, request: SimRequest, worker: WorkerProcess | None) -> None:
        """worker：可以用的工作行程。整個模擬在裡面跑；會截斷的 MPS 在執行緒裡取樣，行程只用來檢查。"""
        super().__init__()
        self.request = request
        self.worker = worker
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            worker = self.worker
            if worker is not None:
                try:
                    worker.start()  # 先確定行程開得起來；開不起來就退回執行緒，不要讓執行失敗
                except (OSError, RuntimeError) as exc:
                    log.warning("無法啟動模擬行程，改用執行緒計算：%s", exc)
                    worker = None
            if worker is None:
                result = self._simulate()
            elif may_truncate(self.request):
                result = self._simulate_and_check(worker)
            else:
                result = worker.run_blocking(
                    "qcs.core.sim.service:run_simulation",
                    (self.request,),
                    cancelled=lambda: self._cancel,
                    progress=self.progressed.emit,
                )
            self.succeeded.emit(result)
        except SimCancelled:
            self.was_cancelled.emit()
        except Exception as exc:
            self.failed.emit(exc)

    def _simulate(self) -> SimResult:
        return run_simulation(
            self.request, progress=self.progressed.emit, cancelled=lambda: self._cancel
        )

    def _simulate_and_check(self, worker: WorkerProcess) -> SimResult:
        """檢查完才交出結果，失真的計數才不會先顯示出來、過一下才補上警告。"""
        with ThreadPoolExecutor(max_workers=1) as pool:
            check = pool.submit(self._estimate_fidelity, worker)
            try:
                result = self._simulate()
            except Exception:
                self.cancel()  # 沒有結果可以檢查了：不要讓取消或錯誤訊息等它算完
                raise
            if not check.done():
                self.progressed.emit(1.0, "truncation")
            result.mps_fidelity = check.result()
        return result

    def _estimate_fidelity(self, worker: WorkerProcess) -> MpsFidelity | None:
        """計數不靠這項檢查，所以做不完（取消、行程當掉）就當成沒有檢查，不能讓執行失敗。"""
        try:
            options = resolve_backend(self.request.experiment.backend).aer_options
            return worker.run_blocking(
                "qcs.core.sim.truncation:estimate_mps_fidelity",
                (self.request, options),
                cancelled=lambda: self._cancel,
            )
        except SimCancelled:
            return None
        except Exception:
            log.warning("MPS 截斷檢查沒有完成", exc_info=True)
            return None


class MitigationJob(QThread):
    """讀取錯誤緩解：跑兩個校正電路再還原分布。和執行結果分開算，開關緩解不必重新模擬。"""

    done = Signal(object)  # MitigationOutcome
    failed = Signal(object)  # MitigationError 或其他例外

    def __init__(self, circuit: dict[str, Any], experiment: Any, result: Any) -> None:
        super().__init__()
        self.circuit, self.experiment, self.result = circuit, experiment, result

    def run(self) -> None:
        try:
            self.done.emit(mitigate_result(self.circuit, self.experiment, self.result))
        except Exception as exc:
            self.failed.emit(exc)


class StateJob(QThread):
    done = Signal(int, object)  # (revision, 狀態向量或 None)
    failed = Signal(object)

    def __init__(self, revision: int, snapshot: dict[str, Any]) -> None:
        super().__init__()
        self.revision, self.snapshot = revision, snapshot

    def run(self) -> None:
        try:
            self.done.emit(self.revision, compute_statevector(self.snapshot))
        except Exception as exc:
            self.failed.emit(exc)


class JobRunner(QObject):
    experiment_starting = Signal()  # 通過後端與記憶體檢查，尚未啟動背景工作

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self._closed = False
        self.job: SimJob | None = None
        self.worker: WorkerProcess | None = None
        self._state_job: StateJob | None = None
        self._state_pending = False
        self._mitigation_job: MitigationJob | None = None
        self._last_run: tuple[dict[str, Any], Any] | None = (
            None  # （電路快照, 實驗）：緩解要用同一份
        )
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SV_DEBOUNCE_MS)
        self._timer.timeout.connect(self._start_state_job)
        self._document_revision = ctx.document.revision
        ctx.document.changed.connect(self._on_document_changed)
        ctx.settings.changed.connect(
            lambda k: self.request_mitigation() if k == "sim.mitigate_readout" else None
        )
        ctx.settings.changed.connect(self._prestart_for_backend)
        self.schedule_statevector()

    def _prestart_for_backend(self, key: str) -> None:
        """選了假後端，或會截斷的 MPS：按下執行時要用到工作行程。"""
        if (key == "sim.noise_source" and self.ctx.settings.get(key)) or (
            key == "sim.backend" and self._may_truncate()
        ):
            self._prestart_worker()

    def _may_truncate(self) -> bool:
        backend = resolve_backend(effective_backend_id(self.ctx.settings.get("sim.backend")))
        return backend.may_truncate(self.ctx.document.model.num_qubits)

    def _prestart_worker(self) -> None:
        """先把工作行程開好（開行程要 1～3 秒），按 F5 時就不必等。"""
        if self._closed or self.worker is not None:
            return
        worker = WorkerProcess()
        try:
            worker.start()
        except (OSError, RuntimeError):
            log.warning("無法預先啟動模擬行程，執行時會再試一次", exc_info=True)
        else:
            self.worker = worker

    # ── 精確狀態向量（自動）────────────────────────────
    def _on_document_changed(self, revision: int) -> None:
        """存檔、改斷點也會送出 changed，但 revision 沒變：電路一樣，不必重算、面板也不必重畫。"""
        if revision != self._document_revision:
            self._document_revision = revision
            self.schedule_statevector()

    def schedule_statevector(self) -> None:
        if not self._closed:
            self._timer.start()

    def _start_state_job(self) -> None:
        if self._closed:
            return
        if self._state_job is not None and self._state_job.isRunning():
            self._state_pending = True  # 等目前這個算完，再用最新的電路重算
            return
        doc = self.ctx.document
        over = doc.model.num_qubits >= self.ctx.settings.get("sim.process_over_qubits")
        if over or self._may_truncate():
            self._prestart_worker()  # 在電路編輯暫停後預載，讓首次執行也能直接提交到常駐行程
        job = StateJob(doc.revision, doc.model.snapshot())
        job.done.connect(self._on_state_done)
        job.failed.connect(lambda exc: log.warning("狀態向量計算失敗：%s", exc))
        job.finished.connect(self._on_state_finished)
        self._state_job = job
        job.start()

    def _on_state_done(self, revision: int, vector: Any) -> None:
        if self._closed:
            return
        self.ctx.results.accept_statevector(revision, vector, self.ctx.document.revision)

    def _on_state_finished(self) -> None:
        if self._state_pending:
            self._state_pending = False
            self._start_state_job()

    # ── 取樣＋雜訊（手動）──────────────────────────────
    def run_experiment(self) -> bool:
        # A finished thread may still have a queued result using _job_hash and _pending_run.
        if (
            self._closed
            or self.ctx.results.running
            or (self.job is not None and self.job.isRunning())
        ):
            return False
        ctx = self.ctx
        experiment = experiment_from_settings(ctx.settings)
        if ctx.settings.get("sim.random_seed"):
            # 每次執行換一個種子；實際用的種子會顯示在結果的數字面板，要重現就把它填回去
            experiment = replace(experiment, seed=random.SystemRandom().randrange(2**31))
        n = ctx.document.model.num_qubits
        try:  # 選的取樣後端能不能處理這個實驗（例如不支援雜訊）：工作開始前就用白話說明
            check_supported(
                experiment.backend,
                noise_enabled=experiment.noise.enabled,
                num_qubits=n,
                title=ctx.backend_title(resolve_backend(experiment.backend)),
            )
        except BackendError as exc:
            self._notify("sim.backend.title", str(exc))
            return False
        if experiment.noise.enabled and n <= MAX_FIDELITY_QUBITS:
            method = "density_matrix"
        elif n <= MAX_STATEVECTOR_QUBITS:
            method = "statevector"  # 不管用哪個後端取樣，都會另外算精確狀態
        else:
            method = resolve_backend(experiment.backend).aer_method
        verdict = check_memory(n, method, available_memory())
        if verdict.level == "block":
            self._notify(
                "memory.title",
                ctx.tr(
                    "memory.block",
                    needed=format_bytes(verdict.needed),
                    available=format_bytes(verdict.available),
                ),
            )
            return False
        if verdict.level == "warn" and not self._confirm(
            "memory.title",
            ctx.tr(
                "memory.warn",
                needed=format_bytes(verdict.needed),
                available=format_bytes(verdict.available),
            ),
        ):
            return False

        self._job_hash = ctx.current_config_hash()  # 執行當下的「電路＋設定」，結果回來時記在結果上
        request = SimRequest(ctx.document.model.snapshot(), experiment, ctx.document.revision)
        self._pending_run = (request.circuit, experiment)
        # 假後端的雜訊模型要花 1～4 秒用 Python 建出來（大後端更久），在執行緒裡會和介面搶 GIL、
        # 讓介面一頓一頓；所以用假後端時也放到工作行程裡算
        use_process = (
            n >= ctx.settings.get("sim.process_over_qubits")
            or bool(experiment.noise.enabled and fake_backend_name(experiment.noise.source))
        ) and experiment.backend == DEFAULT_BACKEND  # 外掛的後端在工作行程裡沒有載入：一律用執行緒
        needs_worker = use_process or may_truncate(request)
        if needs_worker and self.worker is None:
            self.worker = WorkerProcess()
        job = SimJob(request, self.worker if needs_worker else None)
        job.progressed.connect(self._on_progress)
        job.succeeded.connect(self._on_success)
        job.failed.connect(self._on_failure)
        job.was_cancelled.connect(self._on_cancelled)
        job.finished.connect(lambda: self._on_finished(job))
        self.job = job
        self.experiment_starting.emit()
        ctx.results.set_message(None)
        ctx.results.set_running(True)
        job.start()
        return True

    def cancel(self) -> None:
        if self.job is not None and self.job.isRunning():
            self.job.cancel()

    def _on_progress(self, fraction: float, stage: str) -> None:
        if not self._closed:
            self.ctx.results.set_progress(fraction, stage)

    def _on_finished(self, job: SimJob) -> None:
        if not self._closed and self.job is job:
            self.ctx.results.set_running(False)

    def _on_success(self, result: Any) -> None:
        if self._closed:
            return
        result.config_hash = getattr(self, "_job_hash", "")
        if self.ctx.results.accept_result(result, self.ctx.document.revision):
            self._last_run = getattr(self, "_pending_run", None)
            self.request_mitigation()
            self.ctx.results.set_message(None)
            notify = self.ctx.services.get("notify_status")
            if notify is not None:
                notify("status.run_done", elapsed=f"{result.elapsed:.2f}")

    # ── 讀取錯誤緩解 ───────────────────────────────────
    def request_mitigation(self) -> None:
        """開關打開、或有了新結果：背景算緩解。關掉時清掉顯示。"""
        ctx = self.ctx
        results = ctx.results
        if self._closed:
            return
        if not ctx.settings.get("sim.mitigate_readout"):
            if (
                results.mitigation_running
                or results.mitigation is not None
                or results.mitigation_error is not None
            ):
                results.set_mitigation(None)
            return
        result = results.result
        if result is None or self._last_run is None:
            return  # 還沒有結果：等執行完會再進來
        if results.current_mitigation() is not None:
            return
        if self._mitigation_job is not None:
            return  # 算完會再檢查一次（結果可能又換了）
        circuit, experiment = self._last_run
        job = MitigationJob(circuit, experiment, result)
        job.done.connect(lambda outcome, j=job: self._on_mitigation_done(j, outcome))
        job.failed.connect(lambda exc, j=job: self._on_mitigation_failed(j, exc))
        job.finished.connect(self._on_mitigation_finished)
        self._mitigation_job = job
        results.set_mitigation(None, None, running=True)
        job.start()

    def _on_mitigation_finished(self) -> None:
        job, self._mitigation_job = self._mitigation_job, None
        results = self.ctx.results
        # 切換開關可能在 done 與 finished 之間清除結果。真正失敗時不無限重試。
        if job is not None and (
            results.result is not job.result
            or (results.current_mitigation() is None and results.mitigation_error is None)
        ):
            self.request_mitigation()

    def _mitigation_still_valid(self, job: MitigationJob) -> bool:
        return self.ctx.results.result is job.result and bool(
            self.ctx.settings.get("sim.mitigate_readout")
        )

    def _on_mitigation_done(self, job: MitigationJob, outcome: Any) -> None:
        if self._closed:
            return
        if self._mitigation_still_valid(job):
            self.ctx.results.set_mitigation(outcome)
        else:
            self.ctx.results.set_mitigation(None)

    def _on_mitigation_failed(self, job: MitigationJob, exc: Exception) -> None:
        if self._closed:
            return
        if not self._mitigation_still_valid(job):
            self.ctx.results.set_mitigation(None)
            return
        if isinstance(exc, MitigationError):
            self.ctx.results.set_mitigation(None, (exc.code or "other", str(exc)))
        else:
            log.warning("讀取錯誤緩解失敗：%s", exc, exc_info=exc)
            self.ctx.results.set_mitigation(None, ("other", f"{type(exc).__name__}: {exc}"))

    def _on_failure(self, exc: Exception) -> None:
        if self._closed:
            return
        self.ctx.results.set_running(False)
        self.ctx.report_error("sim.run", exc)

    def _on_cancelled(self) -> None:
        if self._closed:
            return
        self.ctx.results.set_running(False)
        self.ctx.results.set_message("status.run_cancelled")

    # ── 對話框（可在測試中替換）────────────────────────
    # 訊息要指定主視窗：沒有的話，在主視窗上點一下就把它蓋到後面，看起來像按了執行卻沒有反應
    def _notify(self, title_key: str, text: str) -> None:
        box = QMessageBox(
            QMessageBox.Icon.Warning,
            self.ctx.tr(title_key),
            text,
            parent=self.ctx.services.get("window"),
        )
        release_when_closed(box)
        box.open()

    def _confirm(self, title_key: str, text: str) -> bool:
        window = self.ctx.services.get("window")
        reply = QMessageBox.question(window, self.ctx.tr(title_key), text)
        return reply == QMessageBox.StandardButton.Yes

    # ── 結束 ───────────────────────────────────────────
    def shutdown(self) -> None:
        # wait() 只等執行緒結束，已排進 GUI 事件佇列的訊號仍會送達。關窗時先結束
        # 進度顯示；之後的回呼不能再通知已銷毀的面板，也不要彈出錯誤視窗。
        self._closed = True
        self._timer.stop()
        if self.ctx.results.running:
            self.ctx.results.set_running(False)
        if self.ctx.results.mitigation_running:
            self.ctx.results.set_mitigation(None)
        if self.job is not None and self.job.isRunning():
            self.job.cancel()
            self.job.wait(10000)
        if self._state_job is not None and self._state_job.isRunning():
            self._state_job.wait(10000)
        if self._mitigation_job is not None and self._mitigation_job.isRunning():
            self._mitigation_job.wait(10000)
        if self.worker is not None:
            self.worker.stop()
