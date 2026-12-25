"""電路檢視器的背景計算：介面執行緒不呼叫 Aer（鐵則 7）。

編輯後稍等一下（合併連續的編輯）才算；計算中又改了電路，就取消舊的、算新的。結果帶 revision，
到達時文件已經不是那一版就丟棄（StepInspector.accept）。

糾纏曲線（CurveJob）也在這裡：時間軸算好之後、「糾纏」頁要看的時候才算；鍵是（時間軸流水號, 二分），
時間軸換新或二分改了就取消舊的。它只用 Timeline.iter_states（不碰介面執行緒在用的重算快取）。
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from qcs.app.context import AppContext
from qcs.app.experiment import experiment_from_settings
from qcs.app.step_inspector import CurveData, inspector_of
from qcs.core.inspector import IDEAL, NOISY, Timeline, TimelineCancelled, build_timeline
from qcs.core.inspector.entanglement import CurveCancelled, entanglement_curve
from qcs.core.inspector.timeline import MAX_IDEAL_QUBITS

log = logging.getLogger(__name__)

DEBOUNCE_MS = 150
_JOBS: set[QThread] = set()


def wait_for_jobs() -> None:
    for job in list(_JOBS):
        job.wait(10000)


class TimelineJob(QThread):
    done = Signal(int, object, object)  # (revision, Timeline 或 None, 錯誤代碼或訊息)

    def __init__(self, revision: int, circuit: dict[str, Any], noise: Any) -> None:
        super().__init__()
        self.revision, self.circuit, self.noise = revision, circuit, noise
        self._cancel = False
        _JOBS.add(self)
        self.finished.connect(lambda: _JOBS.discard(self))

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            if self.circuit["num_qubits"] > MAX_IDEAL_QUBITS:
                self.done.emit(self.revision, None, "size")
                return
            timeline = build_timeline(
                self.circuit, self.noise, self.revision, cancelled=lambda: self._cancel
            )
            self.done.emit(self.revision, timeline, None)
        except TimelineCancelled:
            pass
        except Exception as exc:  # 白話化由 explain 負責；這裡留下技術細節
            log.warning("逐步時間軸計算失敗：%s", exc, exc_info=True)
            self.done.emit(self.revision, None, f"{type(exc).__name__}: {exc}")


class CurveJob(QThread):
    done = Signal(object, object, object)  # (鍵, CurveData 或 None, 錯誤訊息)

    def __init__(self, key: tuple, timeline: Timeline, subsystem: tuple[int, ...]) -> None:
        super().__init__()
        self.key, self.timeline, self.subsystem = key, timeline, subsystem
        self._cancel = False
        _JOBS.add(self)
        self.finished.connect(lambda: _JOBS.discard(self))

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        def cancelled() -> bool:
            return self._cancel

        tl = self.timeline
        try:
            ideal = entanglement_curve(tl.iter_states(IDEAL, cancelled), self.subsystem, cancelled)
            noisy = None
            if tl.has_noisy:
                noisy = entanglement_curve(
                    tl.iter_states(NOISY, cancelled), self.subsystem, cancelled
                )
            self.done.emit(self.key, CurveData(self.subsystem, ideal, noisy), None)
        except (CurveCancelled, TimelineCancelled):
            pass
        except Exception as exc:
            log.warning("糾纏曲線計算失敗：%s", exc, exc_info=True)
            self.done.emit(self.key, None, f"{type(exc).__name__}: {exc}")


class InspectorRunner(QObject):
    """檢視器面板開著時，電路或雜訊設定一改就重算時間軸。"""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.inspector = inspector_of(ctx)
        self._job: TimelineJob | None = None
        self._restart = False  # 目前的工作結束後，再用最新的電路算一次
        self._curve_job: CurveJob | None = None
        self._noise_key: str | None = None  # 目前時間軸是用哪份雜訊設定算的
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self._start)
        self._document_revision = ctx.document.revision
        ctx.document.changed.connect(self._on_document_changed)
        self.inspector.timeline_changed.connect(self._cancel_curve)
        ctx.settings.changed.connect(self._on_setting)

    def _on_document_changed(self, revision: int) -> None:
        if revision != self._document_revision:
            self._document_revision = revision
            self.schedule()

    def _noise(self):
        return experiment_from_settings(self.ctx.settings).noise

    def _on_setting(self, key: str) -> None:
        relevant = key.startswith(("sim.", "noise.")) and self.inspector.timeline is not None
        if relevant and repr(self._noise()) != self._noise_key:
            self.inspector.invalidate()
            self.schedule()

    def schedule(self) -> None:
        if self.inspector.active and self.inspector.num_steps > 0:
            self._timer.start()

    def ensure_built(self) -> None:
        """面板剛變成可見：沒有對得上的時間軸就算一份。"""
        if self.inspector.needs_build():
            self.schedule()

    def _start(self) -> None:
        ins = self.inspector
        if not ins.active or ins.num_steps == 0:
            return
        if self._job is not None and self._job.isRunning():
            self._job.cancel()  # 舊的作廢；它結束後再用最新的電路算
            self._restart = True
            return
        noise = self._noise()
        revision = self.ctx.document.revision
        job = TimelineJob(revision, self.ctx.document.model.snapshot(), noise)
        key = repr(noise)
        job.done.connect(lambda rev, tl, err, k=key: self._on_done(rev, tl, err, k))
        # 開始前就接好：等發現「還在跑」才接，工作可能剛好在接上之前結束，就再也不會重算
        job.finished.connect(self._on_finished)
        self._job = job
        job.start()

    def _on_done(self, revision: int, timeline: Any, error: Any, key: str) -> None:
        if self.inspector.accept(revision, timeline, error):
            self._noise_key = key
            if key != repr(self._noise()):  # 算的時候雜訊設定又改了：這份不是最新的，重算
                self.inspector.invalidate()
                self.schedule()

    def _on_finished(self) -> None:
        if self._restart:
            self._restart = False
            self.schedule()

    def ensure_curve(self) -> None:
        """「糾纏」頁要畫：目前的（時間軸, 二分）還沒有曲線、也沒有在算，就開始算。"""
        ins = self.inspector
        key = ins.curve_key()
        if key is None or ins.curve_ready() or ins.curve_failed():
            return
        job = self._curve_job
        if job is not None and job.isRunning():
            if job.key == key:
                return  # 正在算的就是要的
            job.cancel()  # 舊的作廢，不等它（結果到了也會因為鍵對不上被丟棄）
        assert ins.timeline is not None
        job = CurveJob(key, ins.timeline, ins.partition)
        # 接到 runner 自己的方法（runner 在介面執行緒）：結果一定排隊回到介面執行緒才處理
        job.done.connect(self._on_curve_done)
        self._curve_job = job
        job.start()

    def _on_curve_done(self, key: Any, data: Any, error: Any) -> None:
        self.inspector.accept_curve(key, data, error)

    def _cancel_curve(self) -> None:
        """時間軸換新：還在算舊曲線的工作沒有用了。"""
        job = self._curve_job
        if job is not None and job.isRunning() and job.key != self.inspector.curve_key():
            job.cancel()

    def curve_running(self) -> bool:
        job = self._curve_job
        return job is not None and job.isRunning() and job.key == self.inspector.curve_key()

    def shutdown(self) -> None:
        self._timer.stop()
        for job in (self._job, self._curve_job):
            if job is not None and job.isRunning():
                job.cancel()
                job.wait(10000)
