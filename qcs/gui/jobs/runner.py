"""背景計算：介面執行緒絕不呼叫 Aer（CONVENTIONS.md 鐵則 7）。

- 精確狀態向量：電路一改就（稍等一下，合併連續的編輯）在小執行緒算，自動更新（D4）。
- 取樣＋雜訊：按「執行」才算（D4）。很快就算完的用執行緒（取消在階段之間生效），其他用常駐工作行程
  （取消＝結束行程，立即生效，D2）。Aer 計算時會鎖住整個行程，所以怎麼分很重要，見 qcs.core.sim.dispatch。
- 用 MPS 取樣而且可能截斷時，同時在另一個工作行程估計保真度，兩件事都做完才交出結果。
- 讀取錯誤緩解：打開時，有新結果就自動算。算得久的放到自己的工作行程，下一次執行才不必等它。
- 結果都帶 revision，到達時若已過期就丟棄。
"""

from __future__ import annotations

import logging
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import QMessageBox

from qcs.app.context import AppContext
from qcs.app.errors import explain
from qcs.app.experiment import experiment_from_settings
from qcs.core.mitigation import MitigationError, mitigate_result
from qcs.core.resources import available_memory, check_memory, format_bytes
from qcs.core.sim import SimCancelled, SimRequest, compute_statevector, run_simulation
from qcs.core.sim.backends import BackendError, check_supported, resolve_backend
from qcs.core.sim.dispatch import mitigation_takes_long, takes_long, worker_can_run
from qcs.core.sim.service import MAX_FIDELITY_QUBITS, MAX_STATEVECTOR_QUBITS
from qcs.core.sim.worker import WorkerError, WorkerProcess
from qcs.gui.dialogs import release_when_closed

if TYPE_CHECKING:
    from qcs.core.mitigation import MitigationOutcome
    from qcs.core.model.experiment import Experiment
    from qcs.core.sim import SimResult
    from qcs.core.sim.truncation import MpsFidelity

log = logging.getLogger(__name__)

SV_DEBOUNCE_MS = 120


def _started(worker: WorkerProcess | None) -> WorkerProcess | None:
    """先確定行程開得起來。開不起來就改在執行緒算、不檢查截斷，不要讓執行失敗。"""
    if worker is not None:
        try:
            worker.start()
        except (OSError, RuntimeError) as exc:
            log.warning("無法啟動工作行程，這次不用它：%s", exc)
            return None
    return worker


class SimJob(QThread):
    progressed = Signal(float, str)
    succeeded = Signal(object)
    failed = Signal(object)
    was_cancelled = Signal()

    def __init__(
        self, request: SimRequest, worker: WorkerProcess | None, checker: WorkerProcess | None
    ) -> None:
        """worker：整個模擬在這個工作行程裡跑；None 就在執行緒裡跑。
        checker：會截斷的 MPS，取樣的同時用這個行程檢查；None 就不檢查。"""
        super().__init__()
        self.request = request
        self.worker = worker
        self.checker = checker
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            worker, checker = _started(self.worker), _started(self.checker)
            if checker is None:
                result = self._simulate(worker)
            else:
                result = self._simulate_and_check(worker, checker)
            self.succeeded.emit(result)
        except SimCancelled:
            self.was_cancelled.emit()
        except Exception as exc:
            self.failed.emit(exc)

    def _simulate(self, worker: WorkerProcess | None) -> SimResult:
        if worker is None:
            return run_simulation(
                self.request, progress=self.progressed.emit, cancelled=lambda: self._cancel
            )
        return worker.run_blocking(
            "qcs.core.sim.service:run_simulation",
            (self.request,),
            cancelled=lambda: self._cancel,
            progress=self.progressed.emit,
        )

    def _simulate_and_check(
        self, worker: WorkerProcess | None, checker: WorkerProcess
    ) -> SimResult:
        """檢查完才交出結果，失真的計數才不會先顯示出來、過一下才補上警告。"""
        with ThreadPoolExecutor(max_workers=1) as pool:
            check = pool.submit(self._estimate_fidelity, checker)
            try:
                result = self._simulate(worker)
            except Exception:
                self.cancel()  # 沒有結果可以檢查了：不要讓取消或錯誤訊息等它算完
                raise
            if not check.done():
                self.progressed.emit(1.0, "truncation")
            result.mps_fidelity = check.result()
        return result

    def _estimate_fidelity(self, checker: WorkerProcess) -> MpsFidelity | None:
        """計數不靠這項檢查，所以做不完（取消、行程當掉）就當成沒有檢查，不能讓執行失敗。"""
        try:
            options = resolve_backend(self.request.experiment.backend).aer_options
            return checker.run_blocking(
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

    def __init__(
        self,
        circuit: dict[str, Any],
        experiment: Any,
        result: Any,
        worker: WorkerProcess | None = None,
    ) -> None:
        """worker：在這個工作行程裡算；None 就在執行緒裡算。"""
        super().__init__()
        self.circuit, self.experiment, self.result = circuit, experiment, result
        self.worker = worker
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            self.done.emit(self._mitigate(_started(self.worker)))
        except SimCancelled:
            pass  # 只有關閉視窗時才會取消，不必通知
        except Exception as exc:
            self.failed.emit(exc)

    def _mitigate(self, worker: WorkerProcess | None) -> MitigationOutcome:
        if worker is None:
            return mitigate_result(self.circuit, self.experiment, self.result)
        # 緩解只看計數。密度矩陣在 10 個位元時有 16 MB，不必送過去
        counts = replace(self.result, statevector=None, density_matrix=None)
        return worker.run_blocking(
            "qcs.core.mitigation.service:mitigate_result",
            (self.circuit, self.experiment, counts),
            cancelled=lambda: self._cancel,
        )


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
        self.worker: WorkerProcess | None = None  # 模擬用
        self.checker: WorkerProcess | None = None  # 檢查 MPS 截斷用，和模擬同時進行
        self.mitigator: WorkerProcess | None = None  # 緩解讀取錯誤用，可能和下一次模擬同時進行
        self._state_job: StateJob | None = None
        self._state_pending = False
        self._mitigation_job: MitigationJob | None = None
        self._last_run: tuple[dict[str, Any], Any] | None = (
            None  # （電路快照, 實驗）：緩解要用同一份
        )
        # 緩解要用的行程，和 _pending_run、_last_run 成對。在執行緒裡很快就算完的是 None
        self._pending_mitigator: WorkerProcess | None = None
        self._last_mitigator: WorkerProcess | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SV_DEBOUNCE_MS)
        self._timer.timeout.connect(self._start_state_job)
        self._document_revision = ctx.document.revision
        ctx.document.changed.connect(self._on_document_changed)
        ctx.settings.changed.connect(
            lambda k: self.request_mitigation() if k == "sim.mitigate_readout" else None
        )
        ctx.settings.changed.connect(self._prestart_for_setting)
        self.schedule_statevector()

    # ── 工作行程 ───────────────────────────────────────
    def _processes(
        self, experiment: Experiment
    ) -> tuple[WorkerProcess | None, WorkerProcess | None, WorkerProcess | None]:
        """目前的電路做這個實驗要用的行程：（模擬, 檢查 MPS 截斷, 緩解讀取錯誤），不需要的是 None。

        三件事可能同時進行，而一個行程一次只能做一件，所以各用一個。檢查還有另一個理由：它讀的是
        Aer 整個行程共用的記錄，同一個行程正在取樣就會當掉。"""
        model = self.ctx.document.model
        over = model.num_qubits >= self.ctx.settings.get("sim.process_over_qubits")
        away = (over or takes_long(model, experiment)) and worker_can_run(model, experiment)
        check = resolve_backend(experiment.backend).may_truncate(model.num_qubits)
        mitigate = mitigation_takes_long(model, experiment)
        if away and self.worker is None:
            self.worker = WorkerProcess()
        if check and self.checker is None:
            self.checker = WorkerProcess()
        if mitigate and self.mitigator is None:
            # 很快就算完的緩解在執行緒裡算，兩邊的數字要盡量一樣
            self.mitigator = WorkerProcess(keep_blas_threads=True)
        return (
            self.worker if away else None,
            self.checker if check else None,
            self.mitigator if mitigate else None,
        )

    def _prestart_for_setting(self, key: str) -> None:
        if key.startswith("sim."):  # 套用實驗會連續改好幾項：等全部改完再看，不要替中間狀態開行程
            QTimer.singleShot(0, self, self._prestart)

    def _prestart(self) -> None:
        """先把下次執行要用的行程開好（開行程要 1～3 秒），按 F5 時就不必等。"""
        if self._closed or self.ctx.results.running:
            return  # 使用中的行程只能由那次執行來管，它可能正好因為取消而要結束
        settings = self.ctx.settings
        worker, checker, mitigator = self._processes(experiment_from_settings(settings))
        if self._mitigation_job is not None or not settings.get("sim.mitigate_readout"):
            mitigator = None  # 同樣只能由那次緩解來管；沒打開緩解就用不到
        for process in (worker, checker, mitigator):
            if process is None:
                continue
            try:
                process.start()
            except (OSError, RuntimeError):
                log.warning("無法預先啟動模擬行程，執行時會再試一次", exc_info=True)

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
        self._prestart()  # 在電路編輯暫停後預載，讓首次執行也能直接提交到常駐行程
        doc = self.ctx.document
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
        if self._closed or self.ctx.results.running:
            return False
        # 上一次的結果已經送到，執行緒只差結束（不到一毫秒）。不等它的話，剛好這時按執行會沒有反應
        if self.job is not None and not self.job.wait(1000):
            return False
        ctx = self.ctx
        code_panel = ctx.services.get("code_panel")
        if code_panel is not None:
            code_panel.flush_pending()
        experiment = experiment_from_settings(ctx.settings)
        if ctx.settings.get("sim.random_seed"):
            # 每次執行換一個種子；實際用的種子會顯示在結果的數字面板，要重現就把它填回去
            experiment = replace(experiment, seed=random.SystemRandom().randrange(2**31))
        n = ctx.document.model.num_qubits
        try:  # 選的取樣後端能不能處理這個實驗（例如不支援雜訊）：工作開始前就用白話說明
            backend = resolve_backend(experiment.backend)
            check_supported(
                experiment.backend,
                noise_enabled=experiment.noise.enabled,
                num_qubits=n,
                title=ctx.backend_title(backend),
            )
        except BackendError as exc:
            self._notify("sim.backend.title", str(exc))
            return False
        # 看最耗記憶體的那一步：保真度的密度矩陣、精確狀態向量（這兩項和取樣後端無關），或取樣
        if experiment.noise.enabled and n <= MAX_FIDELITY_QUBITS:
            method = "density_matrix"
        elif n > MAX_STATEVECTOR_QUBITS and backend.max_bond_dimension is not None:
            method = "matrix_product_state"
        else:
            method = "statevector"
        verdict = check_memory(
            n, method, available_memory(), bond_dimension=backend.max_bond_dimension
        )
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
        self._job_non_noise_hash = ctx.current_non_noise_hash()
        request = SimRequest(ctx.document.model.snapshot(), experiment, ctx.document.revision)
        self._pending_run = (request.circuit, experiment)
        worker, checker, self._pending_mitigator = self._processes(experiment)
        job = SimJob(request, worker, checker)
        job.progressed.connect(self._on_progress)
        job.succeeded.connect(self._on_success)
        job.failed.connect(self._on_failure)
        job.was_cancelled.connect(self._on_cancelled)
        job.finished.connect(self._on_finished)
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

    @Slot()
    def _on_finished(self) -> None:
        if not self._closed and self.job is self.sender():
            self.ctx.results.set_running(False)
            self._prestart()  # 取消或當掉的行程先補開

    def _on_success(self, result: Any) -> None:
        if self._closed:
            return
        result.config_hash = getattr(self, "_job_hash", "")
        result.non_noise_hash = getattr(self, "_job_non_noise_hash", "")
        if self.ctx.results.accept_result(result, self.ctx.document.revision):
            self._last_run = getattr(self, "_pending_run", None)
            self._last_mitigator = self._pending_mitigator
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
            if not results.mitigation_running:  # 關掉又打開：上次那一份還在算
                results.set_mitigation(None, None, running=True)
            return  # 算完會再檢查一次（結果可能又換了）
        circuit, experiment = self._last_run
        job = MitigationJob(circuit, experiment, result, self._last_mitigator)
        job.done.connect(self._on_mitigation_done)
        job.failed.connect(self._on_mitigation_failed)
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

    @Slot(object)
    def _on_mitigation_done(self, outcome: Any) -> None:
        job = self._mitigation_job
        if self._closed or job is None or job is not self.sender():
            return
        if self._mitigation_still_valid(job):
            self.ctx.results.set_mitigation(outcome)
        else:
            self.ctx.results.set_mitigation(None)

    @Slot(object)
    def _on_mitigation_failed(self, exc: Exception) -> None:
        job = self._mitigation_job
        if self._closed or job is None or job is not self.sender():
            return
        if not self._mitigation_still_valid(job):
            self.ctx.results.set_mitigation(None)
            return
        cause = getattr(exc, "original", None) or exc  # 在工作行程裡出錯時，說明和在執行緒裡一樣
        if isinstance(cause, MitigationError):
            self.ctx.results.set_mitigation(None, (cause.code or "other", str(cause)))
            return
        log.warning("讀取錯誤緩解失敗：%s", explain(exc).detail)
        # 行程自己結束的訊息本來就是寫給人看的，不必加上例外的名稱
        text = str(cause) if isinstance(cause, WorkerError) else f"{type(cause).__name__}: {cause}"
        self.ctx.results.set_mitigation(None, ("other", text))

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
            self._mitigation_job.cancel()
            self._mitigation_job.wait(10000)
        for process in (self.worker, self.checker, self.mitigator):
            if process is not None:
                process.stop()
