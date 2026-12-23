"""在獨立行程裡扮演「主程式」，給 test_worker_orphan.py 強制結束用。

用法：python -m tests.core._worker_host <starting|idle|computing|computing-alone> <標記檔>
開好工作行程、停在指定的狀態，並印一行 JSON（主程式與工作行程的 PID）。
一分鐘後會自己正常離開，所以就算測試中途被打斷，也不會一直留在背景。
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import time
from pathlib import Path

from qcs.core.sim import worker as worker_module
from qcs.core.sim.worker import WorkerProcess

LIFETIME = 60  # 秒


def hold_gil(marker: str, seconds: int) -> bytes:
    """（在工作行程執行）和 Aer 一樣，在原生程式碼裡握著 GIL 不放；ctypes.PyDLL 的呼叫不釋放 GIL。

    傳回的結果比管線的緩衝區大：沒有人收的時候，佇列的傳送執行緒會卡住。
    """
    Path(marker).touch()
    if sys.platform == "win32":
        ctypes.PyDLL("kernel32").Sleep(seconds * 1000)
    else:
        ctypes.PyDLL(None).sleep(seconds)
    return bytes(1 << 20)


def loop_alone(*args) -> None:
    """（在工作行程執行）假裝作業系統的機制不能用，只剩工作行程自己監看。"""
    worker_module.die_with_main_program = lambda: None
    worker_module._loop(*args)


def main() -> None:
    state, marker = sys.argv[1:]
    seconds = LIFETIME
    if state == "computing-alone":
        seconds = 2
        worker_module._loop = loop_alone
        worker_module.bind_to_this_process = lambda _worker: None
    workers = [WorkerProcess(warm=state == "starting")]
    if state == "computing":  # 真正的程式會同時開好幾個；Windows 把它們放進同一個 Job Object
        workers.append(WorkerProcess(warm=False))
    if state == "starting":  # 不等它就緒：這時它正要匯入 Qiskit
        workers[0].start()
        pids = [workers[0]._proc.pid]
    else:
        pids = [worker.run_blocking("os:getpid", ()) for worker in workers]
    print(json.dumps({"main": os.getpid(), "workers": pids}), flush=True)
    if state.startswith("computing"):
        for number, worker in enumerate(workers):
            job = ("tests.core._worker_host:hold_gil", (f"{marker}-{number}", seconds))
            threading.Thread(target=worker.run_blocking, args=job, daemon=True).start()
    time.sleep(LIFETIME)


if __name__ == "__main__":
    main()
