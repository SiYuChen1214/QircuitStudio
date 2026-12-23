"""暫時的驗收腳本：在真的 Windows 桌面上用鍵盤滑鼠操作 Qircuit Studio，從外面量視窗有沒有回應。

用法：python drive.py 輸出資料夾 程式資料夾 專案檔 啟動指令…
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

ctypes.windll.shcore.SetProcessDpiAwareness(2)  # 要在載入 pyautogui 之前，座標才是真正的像素

import psutil  # noqa: E402
import pyautogui  # noqa: E402
import uiautomation  # noqa: E402
from PIL import ImageGrab  # noqa: E402

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0
user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
]  # fmt: skip
user32.SendMessageTimeoutW.restype = wintypes.LPARAM
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.MoveWindow.argtypes = [wintypes.HWND, *[ctypes.c_int] * 4, wintypes.BOOL]
user32.IsHungAppWindow.argtypes = user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.GetWindowTextW.argtypes = user32.GetClassNameW.argtypes = [
    wintypes.HWND, wintypes.LPWSTR, ctypes.c_int,
]  # fmt: skip
ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
WM_NULL, WM_CLOSE = 0x0000, 0x0010
T0 = time.perf_counter()


def now() -> float:
    return time.perf_counter() - T0


def say(*parts: object) -> None:
    print(f"[{now():7.2f}]", *parts, flush=True)


def text_of(get: Callable, hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    get(hwnd, buffer, 256)
    return buffer.value


def rect_of(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def wait(done: Callable[[], object], limit: float, every: float = 0.02) -> float | None:
    """等到 done() 成立，回傳等了幾秒；超過時限回傳 None。"""
    start = time.perf_counter()
    while time.perf_counter() - start < limit:
        if done():
            return time.perf_counter() - start
        time.sleep(every)
    return None


class Probe(threading.Thread):
    """一直向視窗送空訊息，記下每次多久才有回應。視窗停住時，回應會等到它恢復。"""

    def __init__(self, hwnd: int) -> None:
        super().__init__(daemon=True)
        self.hwnd, self.log, self.stopped = hwnd, [], False

    def run(self) -> None:
        answer = ctypes.c_size_t()
        while not self.stopped:
            start = now()
            user32.SendMessageTimeoutW(self.hwnd, WM_NULL, 0, 0, 0, 90000, ctypes.byref(answer))
            self.log.append((start, now() - start))
            time.sleep(0.01)

    def longest(self, begin: float, end: float) -> float:
        """這段時間裡最長的一次。還沒回來的那一次也要算。"""
        return max((d for s, d in list(self.log) if s + d >= begin and s <= end), default=0.0)


class App:
    def __init__(self, out: Path, command: list[str], cwd: Path) -> None:
        self.out, self.data = out, {}
        self.process = subprocess.Popen(command, cwd=cwd)
        self.main = psutil.Process(self.process.pid)
        say("啟動", command)
        found = wait(self._find_window, 180, 0.1)
        assert found is not None, "等不到主視窗"
        self.data["啟動到出現主視窗（秒）"] = round(found, 1)
        say("主視窗", text_of(user32.GetWindowTextW, self.hwnd), rect_of(self.hwnd))
        self.rest()

    def _windows(self) -> list[int]:
        pids, found = {self.main.pid, *(p.pid for p in self.children())}, []

        def each(hwnd: int, _: int) -> bool:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
            if pid.value in pids and user32.IsWindowVisible(hwnd):
                found.append(hwnd)
            return True

        user32.EnumWindows(ENUM(each), 0)
        return found

    def _find_window(self) -> bool:
        assert self.process.poll() is None, "程式自己結束了"
        for hwnd in self._windows():
            left, top, right, bottom = rect_of(hwnd)
            if right - left >= 800 and bottom - top >= 500:
                self.hwnd = hwnd
                return True
        return False

    def children(self) -> list[psutil.Process]:
        try:
            return self.main.children(recursive=True)
        except psutil.Error:
            return []

    def memory(self) -> dict[str, list[int]]:
        """［實體記憶體, 提交的記憶體］，單位 MB。"""

        def of(p: psutil.Process) -> list[int]:
            m = p.memory_info()
            return [round(m.rss / 1e6), round(m.private / 1e6)]

        kids = {}
        for p in self.children():
            with contextlib.suppress(psutil.Error):
                kids[f"工作行程 {p.pid}"] = of(p)
        return {"主程式": of(self.main), **kids}

    def rest(self, limit: float = 60) -> None:
        """等到整個程式閒下來。"""

        def busy() -> float:
            total = 0.0
            for p in [self.main, *self.children()]:
                with contextlib.suppress(psutil.Error):
                    t = p.cpu_times()
                    total += t.user + t.system
            return total

        quiet, before, end = 0, busy(), now() + limit
        while quiet < 4 and now() < end:
            time.sleep(0.5)
            after = busy()
            quiet, before = (quiet + 1 if after - before < 0.15 else 0), after

    def shot(self, name: str) -> None:
        ImageGrab.grab(bbox=rect_of(self.hwnd)).save(self.out / f"{name}.png")
        say("截圖", name)

    def place(self, x: int, y: int) -> tuple[int, int]:
        """視窗裡的位置換成螢幕座標。"""
        left, top, _right, _bottom = rect_of(self.hwnd)
        return left + x, top + y

    def click(self, spot: tuple[int, int]) -> None:
        pyautogui.click(*self.place(*spot))

    def locate(self) -> dict[str, list[tuple[int, int, int, int]]]:
        """用 Windows 的無障礙介面找出有名字的元件，位置以視窗左上角為準。"""
        left, top, _right, _bottom = rect_of(self.hwnd)
        found: dict[str, list[tuple[int, int, int, int]]] = {}
        with uiautomation.UIAutomationInitializerInThread():
            root = uiautomation.ControlFromHandle(self.hwnd)
            for control, _depth in uiautomation.WalkControl(root, includeTop=False, maxDepth=25):
                r = control.BoundingRectangle
                if control.Name and r.width() > 0 and r.height() > 0:
                    box = (r.left - left, r.top - top, r.width(), r.height())
                    found.setdefault(control.Name, []).append(box)
        return found

    def color(self, spot: tuple[int, int]) -> tuple[int, int, int]:
        return pyautogui.pixel(*self.place(*spot))

    def drag(self, handle: tuple[int, int], dx: int, dy: int, seconds: float = 1.0) -> dict:
        """按住標題列拖動，看視窗跟不跟得上滑鼠。"""
        x, y = self.place(*handle)
        left, top, _right, _bottom = rect_of(self.hwnd)
        pyautogui.moveTo(x, y)
        time.sleep(0.05)
        pyautogui.mouseDown()
        behind, steps = [], 40
        for k in range(1, steps + 1):
            pyautogui.moveTo(x + dx * k // steps, y + dy * k // steps)
            time.sleep(seconds / steps)
            behind.append(abs(rect_of(self.hwnd)[0] - left - dx * k // steps))
        pyautogui.mouseUp()
        moved = rect_of(self.hwnd)
        return {
            "滑鼠移動": [dx, dy],
            "放開時視窗移動": [moved[0] - left, moved[1] - top],
            "途中最多落後（像素）": max(behind[5:]),
        }

    def close(self) -> None:
        kids = self.children()
        user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        took = wait(lambda: self.process.poll() is not None, 40)
        time.sleep(1)
        self.data["關閉花的時間（秒）"] = took and round(took, 2)
        self.data["關閉後殘留的行程"] = sum(p.is_running() for p in kids)
        for p in [*kids, self.main]:
            if p.is_running():
                p.kill()


def center(boxes: list[tuple[int, int, int, int]], inside: Callable = lambda _b: True):
    """同名的元件取面積最大的那一個。"""
    x, y, width, height = max((b for b in boxes if inside(b)), key=lambda b: b[2] * b[3])
    return x + width // 2, y + height // 2


def open_file(app: App, path: Path) -> None:
    app.click((560, 700))  # 點一下狀態列，讓視窗取得鍵盤焦點
    pyautogui.hotkey("ctrl", "o")
    dialog = wait(
        lambda: any(text_of(user32.GetClassNameW, h) == "#32770" for h in app._windows()), 20
    )
    say("開檔視窗", dialog)
    time.sleep(1)
    pyautogui.write(str(path), interval=0.01)
    app.shot("0-open-dialog")
    pyautogui.press("enter")
    time.sleep(1)
    app.rest()


def try_it(app: App) -> None:
    data = app.data
    named = app.locate()
    (app.out / "controls.json").write_text(
        json.dumps(named, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    cancel = center(named["取消計算"])
    corner = (cancel[0] - 28, cancel[1] + 14)  # 避開按鈕上的圖示與文字，只看底色
    tabs = {name: center(named[name], lambda b: b[1] > 300) for name in ("數值", "機率直方圖")}
    handle = (560, 17)
    say("取消鈕", cancel, "分頁", tabs)
    data["記憶體（開檔後閒置）"] = app.memory()

    probe = Probe(app.hwnd)
    probe.start()
    data["閒置時拖動"] = [app.drag(handle, 240, 90), app.drag(handle, -240, -90)]
    idle = app.color(corner)

    def running() -> bool:
        return sum(abs(a - b) for a, b in zip(app.color(corner), idle, strict=True)) > 60

    # 第一次：算到一半拖動視窗、切分頁，再按取消
    begin = now()
    pyautogui.press("f5")
    shown = wait(running, 20)
    say("按下 F5 後多久顯示執行中", shown, "底色", idle, "→", app.color(corner))
    first = {"按下 F5 到顯示執行中（秒）": shown and round(shown, 2)}
    first["拖動"] = [app.drag(handle, 240, 90)]
    app.shot("2-running-moved")
    first["拖動"].append(app.drag(handle, -240, -90))
    first["Windows 判定沒有回應"] = bool(user32.IsHungAppWindow(app.hwnd))
    app.click(tabs["數值"])
    time.sleep(0.7)
    app.shot("3-running-numbers-tab")
    app.click(tabs["機率直方圖"])
    time.sleep(0.5)
    first["按取消時還在算"] = running()
    first["工作行程數"] = len(app.children())
    pressed = now()
    app.click(cancel)
    pyautogui.moveTo(*app.place(560, 700))
    stopped = wait(lambda: not running(), 90)
    first["按取消到恢復（秒）"] = stopped and round(stopped, 2)
    say("取消花了", stopped)
    app.shot("4-cancelled")
    first["視窗最長沒有回應（秒）"] = round(probe.longest(begin, now()), 2)
    first["按取消前就算了（秒）"] = round(pressed - begin, 1)
    data["第一次執行（中途取消）"] = first
    app.rest()

    # 第二次：讓它算完
    begin = now()
    pyautogui.press("f5")
    wait(running, 20)
    hung = threading.Event()

    def finished() -> bool:
        if user32.IsHungAppWindow(app.hwnd):
            hung.set()
        return not running()

    took = wait(finished, 180, 0.05)
    say("算完", took)
    second = {"算完花的時間（秒）": round(now() - begin, 1)}
    time.sleep(1.5)
    second["視窗最長沒有回應（秒）"] = round(probe.longest(begin, now()), 2)
    second["Windows 判定沒有回應"] = hung.is_set()
    app.shot("5-finished")
    data["第二次執行（算完）"] = second
    data["記憶體（算完後）"] = app.memory()
    probe.stopped = True


def main() -> None:
    out, program, sample = (Path(a).resolve() for a in sys.argv[1:4])
    out.mkdir(parents=True, exist_ok=True)
    plain = Path("C:/qcs-check/respond.qcs")  # 路徑只用英文，才能直接用鍵盤輸入
    plain.parent.mkdir(exist_ok=True)
    shutil.copy(sample, plain)
    settings = {"ui.language": "zh_TW", "ui.mode": "research", "window.start_filled": False}
    (program / "data").mkdir(exist_ok=True)
    (program / "data" / "settings.json").write_text(
        json.dumps({"format_version": 1, "values": settings}), encoding="utf-8"
    )
    say("螢幕", pyautogui.size(), "核心數", psutil.cpu_count())
    ImageGrab.grab().save(out / "desktop.png")
    app = App(out, sys.argv[4:], program)
    try:
        user32.MoveWindow(app.hwnd, 60, 40, 1280, 720, True)
        time.sleep(1)
        say("視窗", rect_of(app.hwnd))
        app.shot("0-started")
        open_file(app, plain)
        app.shot("1-opened")
        try_it(app)
    finally:
        ImageGrab.grab().save(out / "last.png")
        app.close()
        text = json.dumps(app.data, ensure_ascii=False, indent=1)
        (out / "result.json").write_text(text, encoding="utf-8")
        print(text, flush=True)


if __name__ == "__main__":
    main()
