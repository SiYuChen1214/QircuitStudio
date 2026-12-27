"""把例外轉成白話說明：標題、原因、解法，技術細節另外收起來。

每一種常見的錯誤都有自己的說明（記憶體不足、找不到檔案、沒有權限、檔案格式不對、Qiskit 拒絕
電路、計算行程意外結束…）；沒有預料到的才用通用的說明。我們自己丟的 ValueError 訊息本來就是寫給人
看的（例如「至少要保留一個量子位元」「電路裡還有用到外掛的閘」），所以會直接顯示在說明裡，
不會只藏在「詳細資料」。
"""

from __future__ import annotations

import json
import traceback
from dataclasses import dataclass, replace

from qcs.app.secrets import scrub
from qcs.core.messages import lmsg

MAX_MESSAGE = 600  # 顯示在說明裡的訊息最長幾個字，太長的留在詳細資料


@dataclass(frozen=True)
class ErrorInfo:
    title_key: str
    cause_key: str
    fix_key: str
    detail: str  # 技術細節（例外類型、訊息、traceback），介面預設收起
    message: str = ""  # 寫給使用者看的具體訊息（我們自己丟的例外），顯示在原因前面


def _from_qiskit(exc: BaseException) -> bool:
    return type(exc).__module__.split(".")[0].startswith("qiskit")


def _says_out_of_memory(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "memory" in text or "記憶體" in text


def _detail(exc: BaseException) -> str:
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    remote = getattr(exc, "remote_traceback", "")  # 背景計算行程裡的 traceback
    return lmsg("app.errors.01", text=text, remote=remote) if remote else text


def explain(exc: BaseException) -> ErrorInfo:
    """例外 → 白話說明。技術細節與訊息在輸出前先洗掉已登記的祕密值（token）。"""
    info = _explain(exc)
    return ErrorInfo(
        info.title_key, info.cause_key, info.fix_key, scrub(info.detail), scrub(info.message)
    )


def _explain(exc: BaseException) -> ErrorInfo:
    detail = _detail(exc)

    def info(kind: str, message: str = "", extra: str = "") -> ErrorInfo:
        return ErrorInfo(
            f"error.{kind}.title",
            f"error.{kind}.cause",
            f"error.{kind}.fix",
            f"{extra}{detail}",
            message,
        )

    from qcs.core.sim.backends import SimulationFailed
    from qcs.core.sim.worker import (
        WorkerError,
    )  # 延遲 import：worker 模組不需要在載入錯誤說明時就讀進來

    if isinstance(exc, MemoryError):
        return info("memory")
    if isinstance(exc, SimulationFailed):  # Aer 回報的原因直接顯示，不只藏在技術細節
        return info("memory" if _says_out_of_memory(exc) else "qiskit", _short(exc))
    if isinstance(exc, WorkerError):
        if exc.original is not None:  # 說明和在主程式裡出錯時一樣，技術細節多了背景行程的 traceback
            return replace(_explain(exc.original), detail=detail)
        return info("memory") if _says_out_of_memory(exc) else info("worker")
    if isinstance(exc, json.JSONDecodeError):  # 它是 ValueError 的一種，要排在 ValueError 前面
        return info("format")
    if isinstance(exc, TimeoutError):  # 它是 OSError 的一種，要排在 OSError 前面
        return info("timeout")
    if isinstance(exc, FileNotFoundError):
        return info("file_missing", _short(exc))
    if isinstance(exc, PermissionError):
        return info("file_denied", _short(exc))
    if isinstance(exc, OSError):
        return info("file_io", _short(exc))
    if isinstance(exc, RecursionError):
        return info("too_complex")
    if isinstance(exc, ValueError):
        # 我們自己丟的 ValueError 訊息是寫給人看的：直接顯示
        return info("invalid", _short(exc), extra=f"{exc}\n\n")
    if _from_qiskit(exc):
        return info("memory") if _says_out_of_memory(exc) else info("qiskit")
    return info("unexpected")


def _short(exc: BaseException) -> str:
    text = str(exc).strip()
    return text if len(text) <= MAX_MESSAGE else text[:MAX_MESSAGE].rstrip() + "…"
