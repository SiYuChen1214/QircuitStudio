"""重新啟動程式：關掉目前的視窗、等單一執行個體的鎖放掉，再開一個新的行程。

用原始碼執行（`pythonw main.py`）時，新行程會重新讀取磁碟上的程式碼，所以改過程式之後
「重新啟動」就會套用更新。打包成 exe 時只會再開一次同一個 exe（要更新得重新打包）。
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("qcs")

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def launch_command() -> tuple[list[str], Path]:
    """（指令, 工作資料夾）。原始碼模式優先用 pythonw，才不會跳出終端機視窗。"""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        return [str(exe)], exe.parent
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if sys.platform == "win32" and pythonw.exists():
        exe = pythonw
    return [str(exe), str(PROJECT_ROOT / "main.py")], PROJECT_ROOT


def spawn_new_instance() -> bool:
    """必須在舊行程放掉鎖（instance.release()）之後呼叫，否則新行程會當成「已經開著」而退出。"""
    command, cwd = launch_command()
    flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    try:
        subprocess.Popen(
            command,
            cwd=cwd,
            creationflags=flags,
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        log.exception("重新啟動失敗：無法開啟新的行程 %s", command)
        return False
    return True
