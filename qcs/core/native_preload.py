"""在主執行緒先載入 Qiskit 的原生元件，避開 mimalloc 3.3.x 的當機錯誤。

為什麼需要：Qiskit 的 Rust 元件 `_accelerate` 內建記憶體配置器 mimalloc。3.3.0～3.3.2 版
會把「第一個載入它的執行緒」當成主執行緒；那條執行緒結束時，會把其他執行緒還在用的
資料一起清掉，之後別的執行緒再配置記憶體就可能 access violation（0xC0000005），
整個程式直接關閉（上游 microsoft/mimalloc#1287，3.4.0 修正；Qiskit 2.6.3 仍是 3.3.2）。

Qircuit 為了讓啟動畫面不卡，在短命的背景執行緒 import qiskit，正好踩到這個條件。
這裡只用 ctypes 把那個 DLL 載入（約幾毫秒，不執行 qiskit/__init__.py），讓 mimalloc 認定
整個程式存活期間都在的主執行緒；之後背景執行緒 import qiskit 時，系統直接沿用已載入的 DLL。

等 Qiskit 改用 mimalloc ≥ 3.4.0 之後，這個模組就可以拿掉。
"""

from __future__ import annotations

import ctypes
import importlib.util
import logging
import sys
import threading
from pathlib import Path

log = logging.getLogger(__name__)

_PATTERNS = ("_accelerate*.pyd", "_accelerate*.so")


def find_accelerate() -> Path | None:
    """找出 qiskit/_accelerate 的原生檔，但不 import qiskit（import 要 1～3 秒）。"""
    try:
        spec = importlib.util.find_spec("qiskit")
    except (ImportError, ValueError):
        return None
    if spec is None:
        return None
    folders = [Path(p) for p in (spec.submodule_search_locations or [])]
    if getattr(sys, "frozen", False):  # PyInstaller：原生檔在 _internal\qiskit
        folders.append(Path(getattr(sys, "_MEIPASS", "")) / "qiskit")
    for folder in folders:
        for pattern in _PATTERNS:
            found = next(iter(sorted(folder.glob(pattern))), None)
            if found is not None:
                return found
    return None


def preload_qiskit_native() -> bool:
    """在主執行緒載入 Qiskit 的原生元件。成功回傳 True。

    失敗不丟例外（只寫日誌）：載不到頂多回到原本的風險，不該讓程式開不起來。"""
    if "qiskit._accelerate" in sys.modules:
        return True  # 已經載入過，第一個載入的執行緒早就決定了
    if threading.current_thread() is not threading.main_thread():
        log.warning("preload_qiskit_native 應該在主執行緒呼叫，這次略過")
        return False
    path = find_accelerate()
    if path is None:
        log.warning("找不到 qiskit 的 _accelerate 原生檔，略過預先載入")
        return False
    try:
        ctypes.CDLL(str(path))
    except OSError as exc:
        log.warning("預先載入 %s 失敗：%s", path, exc)
        return False
    return True
