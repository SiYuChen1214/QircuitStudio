"""主程式被強制結束或當掉時，讓工作行程跟著結束，不留在背景占記憶體。

正常關閉會呼叫 `WorkerProcess.stop()`。主程式被強制結束時來不及呼叫；工作行程自己也拿著佇列的
寫入端，所以等不到佇列的結尾，要另外得知主程式消失了：

- 沒在計算：`watch_main_program` 的執行緒等到主程式消失，就結束行程。
- 計算中：Aer 握著 GIL，那條執行緒輪不到執行，由作業系統直接結束行程。
  Linux 用 `die_with_main_program`，Windows 用 `bind_to_this_process`。
- 作業系統的機制失效，或是其他平台：等這次 Aer 算完、放開 GIL，那條執行緒就會結束行程。
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import logging
import multiprocessing as mp
import os
import signal
import sys
import threading
from multiprocessing.process import BaseProcess
from typing import Any

log = logging.getLogger(__name__)


# ── 在工作行程執行 ─────────────────────────────────────
def watch_main_program() -> None:
    """（一開始呼叫）用一條執行緒等主程式消失，等到就結束這個行程。"""

    def wait_then_exit() -> None:
        mp.parent_process().join()
        # 不能只讓主迴圈 return：Python 正常結束前會等佇列把結果送完，已經沒有人收，結果大一點就永遠卡住
        os._exit(1)

    threading.Thread(target=wait_then_exit, name="watch-main-program", daemon=True).start()


def die_with_main_program() -> None:
    """（每次計算前呼叫）Linux：主程式在計算途中消失，核心就立刻結束這個行程。

    `parent_process().sentinel` 是一條管線的讀取端，寫入端只有主程式拿著；主程式不論怎麼結束，
    核心都會關掉它。設了 O_ASYNC，核心會在那一刻直接送出訊號，不必等這裡的 Python 執行。

    - 不用 PR_SET_PDEATHSIG：它看的是「開行程的執行緒」。面板在 QThread 裡開行程，
      那條執行緒一結束，還要繼續用的行程就會被誤殺。
    - 收到工作才設定，不提早：主程式開行程時會把啟動資料寫進同一條管線，寫入也會觸發訊號。
      收到工作，就表示主程式早就寫完了。
    """
    if sys.platform != "linux":
        return
    import fcntl

    main = mp.parent_process()
    with contextlib.suppress(OSError):  # 核心不支援就算了，還有上面的執行緒
        fcntl.fcntl(main.sentinel, fcntl.F_SETOWN, os.getpid())
        fcntl.fcntl(main.sentinel, fcntl.F_SETSIG, signal.SIGKILL)
        flags = fcntl.fcntl(main.sentinel, fcntl.F_GETFL)
        fcntl.fcntl(main.sentinel, fcntl.F_SETFL, flags | os.O_ASYNC)
    if not main.is_alive():  # 設定好之前就消失了，不會再有訊號
        os._exit(1)


# ── 在主程式執行 ───────────────────────────────────────
def bind_to_this_process(worker: BaseProcess) -> None:
    """（開好工作行程後呼叫）Windows：放進 Job Object，主程式一消失，Windows 就結束工作行程。"""
    if sys.platform != "win32":
        return
    try:
        kernel32, job = _job_object()
        if not kernel32.AssignProcessToJobObject(job, worker.sentinel):
            raise ctypes.WinError(ctypes.get_last_error())
    except OSError:
        log.warning("無法把工作行程放進 Job Object，主程式被強制結束時它會先算完", exc_info=True)


@functools.cache
def _job_object() -> tuple[Any, int]:
    """整個主程式共用一個 Job Object。

    控制代碼刻意不關：主程式消失時由 Windows 關掉，最後一個控制代碼關閉時，裡面的行程會一起結束。
    """
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    )
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
    job = kernel32.CreateJobObjectW(None, None)
    if not job or not kernel32.SetInformationJobObject(
        job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return kernel32, job


_EXTENDED_LIMIT_INFORMATION = 9  # JobObjectExtendedLimitInformation
_KILL_ON_JOB_CLOSE = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE


class _BasicLimits(ctypes.Structure):  # JOBOBJECT_BASIC_LIMIT_INFORMATION
    _fields_ = (
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    )


class _ExtendedLimits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = (
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    )
