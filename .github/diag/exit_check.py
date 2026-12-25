"""暫時的：真的執行 main.py，照一般方式關閉視窗，看 Windows 的結束代碼。

修正前後各啟動兩次。第一次會有「想從哪一種介面開始？」對話框，順便看它開著時主視窗收到關閉會怎樣。
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes as w
from pathlib import Path

AFTER = Path(__file__).resolve().parents[2]
BEFORE = AFTER / "before"
WM_CLOSE, GW_OWNER = 0x0010, 4

user32 = ctypes.WinDLL("user32", use_last_error=True)
Visit = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user32.EnumWindows.argtypes = (Visit, w.LPARAM)
user32.GetWindowThreadProcessId.argtypes = (w.HWND, ctypes.POINTER(w.DWORD))
user32.GetWindow.argtypes = (w.HWND, w.UINT)
user32.GetWindow.restype = w.HWND
for name in ("IsWindowVisible", "IsWindowEnabled"):
    getattr(user32, name).argtypes = (w.HWND,)
user32.GetWindowTextW.argtypes = (w.HWND, w.LPWSTR, ctypes.c_int)
user32.GetWindowRect.argtypes = (w.HWND, ctypes.POINTER(w.RECT))
user32.PostMessageW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)


def windows_of(pid: int) -> list[dict]:
    """這個程式看得到的最上層視窗。"""
    found = []

    def visit(hwnd, _):
        owner = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(200)
            user32.GetWindowTextW(hwnd, title, 200)
            rect = w.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            found.append(
                {
                    "hwnd": hwnd,
                    "title": title.value,
                    "width": rect.right - rect.left,
                    "enabled": bool(user32.IsWindowEnabled(hwnd)),
                    "owned": bool(user32.GetWindow(hwnd, GW_OWNER)),
                }
            )
        return True

    user32.EnumWindows(Visit(visit), 0)
    return found


def describe(items: list[dict]) -> str:
    return "；".join(
        f"{'對話框' if i['owned'] else '視窗'}「{i['title']}」可操作 {i['enabled']}" for i in items
    )


def ready(pid: int, first: bool) -> bool:
    """主視窗出現了（啟動畫面只有 720 寬）；第一次啟動還要等對話框。"""
    items = windows_of(pid)
    return any(i["width"] > 900 for i in items) and (not first or any(i["owned"] for i in items))


def wait_for(condition, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


def close(items: list[dict]) -> None:
    for item in items:
        user32.PostMessageW(item["hwnd"], WM_CLOSE, 0, 0)


def start(tag: str, root: Path) -> dict:
    out = (root / "exit-check.txt").open("wb")
    env = {**os.environ, "PYTHONFAULTHANDLER": "1"}
    process = subprocess.Popen(
        [sys.executable, "main.py"], cwd=root, env=env, stdout=out, stderr=subprocess.STDOUT
    )
    return {"tag": tag, "root": root, "process": process}


def finish(app: dict, turn: int) -> bool:
    tag, process = app["tag"], app["process"]
    say = lambda text: print(f"[{tag} 第 {turn} 次] {text}", flush=True)  # noqa: E731
    say(describe(windows_of(process.pid)) or "沒有看得到的視窗")
    dialogs = [i for i in windows_of(process.pid) if i["owned"]]
    if dialogs:
        killed = subprocess.run(["taskkill", "/PID", str(process.pid)], capture_output=True)
        text = (killed.stdout + killed.stderr).decode("mbcs", "replace").strip()
        time.sleep(2)
        say(f"taskkill：{text} → {describe(windows_of(process.pid))}")
        close([i for i in windows_of(process.pid) if not i["owned"]])
        time.sleep(2)
        say(f"對話框開著，只對主視窗送關閉 → {describe(windows_of(process.pid))}")
        close(dialogs)
        wait_for(lambda: not any(i["owned"] for i in windows_of(process.pid)), 5)
        say(f"關掉對話框 → {describe(windows_of(process.pid))}")
    begin = time.monotonic()
    close([i for i in windows_of(process.pid) if not i["owned"]])
    wait_for(lambda: process.poll() is not None, 30)
    code = process.poll()
    say(f"關閉主視窗 → 結束代碼 {code}，{time.monotonic() - begin:.1f} 秒")
    if code is None:
        process.kill()  # 只停這個腳本自己啟動的程式
    if code != 0:
        print((app["root"] / "exit-check.txt").read_text("utf-8", "replace")[-3000:])
        for log in sorted((app["root"] / "data").rglob("*.log")):
            print(log.name, *log.read_text("utf-8", "replace").splitlines()[-6:], sep="\n    ")
    return code == 0


if __name__ == "__main__":
    good = []
    for turn in (1, 2):
        apps = [start("修正後", AFTER), start("修正前", BEFORE)]
        for app in apps:
            pid = app["process"].pid
            shown = wait_for(lambda pid=pid, turn=turn: ready(pid, turn == 1), 90)
            print(
                f"[{app['tag']} 第 {turn} 次] 主視窗{'已出現' if shown else '沒有出現'}", flush=True
            )
        time.sleep(12)  # 等 Aer 載入完
        good += [finish(app, turn) for app in apps]
    print(f"共 {len(good)} 次，結束代碼是 0 的有 {sum(good)} 次")
