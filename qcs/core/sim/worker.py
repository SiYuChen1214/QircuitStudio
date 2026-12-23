"""常駐工作行程（D2）：大計算放在獨立行程，「取消」就是直接結束那個行程，立即生效。

為什麼需要：Aer 一旦開始算就停不下來，執行緒只能在階段之間取消；
放在行程裡，當機或記憶體爆掉也不會拖垮主程式。
「常駐」：行程先開好並預先 import Qiskit，下次提交工作時不必再等 1～3 秒。
這個模組不依賴 Qt，GUI 層在自己的執行緒裡呼叫 run_blocking，主執行緒不會被擋住。
"""

from __future__ import annotations

import importlib
import multiprocessing as mp
import os
import queue
import traceback
from collections.abc import Callable
from typing import Any

from qcs.core.messages import lmsg
from qcs.core.sim.orphan import (
    bind_to_this_process,
    die_with_main_program,
    watch_main_program,
)
from qcs.core.sim.service import SimCancelled


class WorkerError(Exception):
    """工作行程裡的函式丟出了例外。"""

    def __init__(self, message: str, remote_traceback: str = "") -> None:
        super().__init__(message)
        self.remote_traceback = remote_traceback


def _resolve(path: str) -> Callable[..., Any]:
    module, _, name = path.partition(":")
    return getattr(importlib.import_module(module), name)


def _loop(requests: Any, results: Any, warm: bool) -> None:  # 在子行程執行
    watch_main_program()
    if warm:
        import qiskit  # noqa: F401
        import qiskit_aer  # noqa: F401
    results.put(("ready",))
    while True:
        msg = requests.get()
        if msg is None:
            return
        die_with_main_program()
        job_id, func_path, args = msg
        try:
            func = _resolve(func_path)
            if func_path.endswith(
                (":run_simulation", ":run_comparison", ":run_scan", ":run_vqe_input")
            ):
                value = func(
                    *args, progress=lambda f, m, j=job_id: results.put(("progress", j, f, m))
                )
            else:
                value = func(*args)
            results.put(("done", job_id, value))
        except BaseException as exc:
            results.put(("error", job_id, f"{type(exc).__name__}: {exc}", traceback.format_exc()))


class WorkerProcess:
    def __init__(self, *, warm: bool = True) -> None:
        self._ctx = mp.get_context("spawn")  # Windows 只有 spawn；明確指定讓各平台行為一致
        self._warm = warm
        self._proc: Any = None
        self._requests: Any = None
        self._results: Any = None
        self._next_job = 0

    # ── 生命週期 ───────────────────────────────────────
    def start(self) -> None:
        if self.alive:
            return
        self._requests = self._ctx.Queue()
        self._results = self._ctx.Queue()
        self._proc = self._ctx.Process(
            target=_loop, args=(self._requests, self._results, self._warm), daemon=True
        )
        # 工作行程的 OpenBLAS 只用 1 個執行緒：每個執行緒會在 Windows 上多提交約 0.17 GB 虛擬記憶體，
        # 預設（每個核心一個）的行程光是載入 Qiskit 就提交約 3 GB，開幾個就把提交上限（記憶體加分頁檔）
        # 用完、Windows 會讓程式當掉。Aer 的主要計算用 OpenMP，不受影響。
        # 子行程繼承啟動當下的環境變數，所以只在 start() 期間設定，之後還原。
        previous = os.environ.get("OPENBLAS_NUM_THREADS")
        os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
        try:
            self._proc.start()
        finally:
            if previous is None:
                os.environ.pop("OPENBLAS_NUM_THREADS", None)
            else:
                os.environ["OPENBLAS_NUM_THREADS"] = previous
        bind_to_this_process(self._proc)

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.is_alive()

    def stop(self) -> None:
        if self._proc is None:
            return
        if self._proc.is_alive():
            self._proc.kill()
        self._proc.join(timeout=5)
        self._proc = None

    # ── 執行 ───────────────────────────────────────────
    def run_blocking(
        self,
        func_path: str,
        args: tuple[Any, ...],
        *,
        cancelled: Callable[[], bool] = lambda: False,
        progress: Callable[[float, str], None] | None = None,
        poll: float = 0.05,
    ) -> Any:
        """在工作行程執行「模組:函式」並等待結果。取消時結束行程並丟出 SimCancelled。

        會阻塞呼叫它的執行緒，所以只能在背景執行緒呼叫。
        """
        self.start()
        self._next_job += 1
        job_id = self._next_job
        self._requests.put((job_id, func_path, args))
        while True:
            if cancelled():
                self.stop()  # 立即取消：直接結束行程。下一次提交會自動重新開一個
                raise SimCancelled
            try:
                msg = self._results.get(timeout=poll)
            except queue.Empty:
                if not self.alive:
                    raise WorkerError(lmsg("core.sim.worker.01")) from None
                continue
            kind = msg[0]
            if kind == "progress" and msg[1] == job_id and progress is not None:
                progress(msg[2], msg[3])
            elif kind == "done" and msg[1] == job_id:
                return msg[2]
            elif kind == "error" and msg[1] == job_id:
                raise WorkerError(msg[2], msg[3])
