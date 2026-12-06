"""電路檢視器的背景計算：介面執行緒不呼叫 Aer（鐵則 7）。

編輯後稍等一下（合併連續的編輯）才算；計算中又改了電路，就取消舊的、算新的。結果帶 revision，
到達時文件已經不是那一版就丟棄（StepInspector.accept）。
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from qcs.app.context import AppContext
from qcs.app.experiment import experiment_from_settings
from qcs.app.step_inspector import inspector_of
from qcs.core.inspector import TimelineCancelled, build_timeline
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


class InspectorRunner(QObject):
    """檢視器面板開著時，電路或雜訊設定一改就重算時間軸。"""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.inspector = inspector_of(ctx)
        self._job: TimelineJob | None = None
        self._noise_key: str | None = None  # 目前時間軸是用哪份雜訊設定算的
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self._start)
        ctx.document.changed.connect(lambda _r: self.schedule())
        ctx.settings.changed.connect(self._on_setting)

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
            self._job.finished.connect(self.schedule)
            return
        noise = self._noise()
        revision = self.ctx.document.revision
        job = TimelineJob(revision, self.ctx.document.model.snapshot(), noise)
        key = repr(noise)
        job.done.connect(lambda rev, tl, err, k=key: self._on_done(rev, tl, err, k))
        self._job = job
        job.start()

    def _on_done(self, revision: int, timeline: Any, error: Any, key: str) -> None:
        if self.inspector.accept(revision, timeline, error):
            self._noise_key = key
            if key != repr(self._noise()):  # 算的時候雜訊設定又改了：這份不是最新的，重算
                self.inspector.invalidate()
                self.schedule()

    def shutdown(self) -> None:
        self._timer.stop()
        if self._job is not None and self._job.isRunning():
            self._job.cancel()
            self._job.wait(10000)
