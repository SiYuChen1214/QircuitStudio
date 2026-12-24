"""暫時的驗收腳本：在真的 Windows 桌面上用鍵盤滑鼠操作 Qircuit Studio，從外面量視窗有沒有回應。

用法：python drive.py 輸出資料夾 程式資料夾 要做的項目（逗號分隔） 啟動指令…
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

ctypes.windll.shcore.SetProcessDpiAwareness(2)  # 要在載入 pyautogui 之前，座標才是真正的像素

import psutil  # noqa: E402
import pyautogui  # noqa: E402
import pyperclip  # noqa: E402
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
user32.SystemParametersInfoW(0x0025, 1, None, 2)  # 拖動時顯示視窗內容：伺服器版 Windows 預設關閉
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


def paste(text: str) -> None:
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")


def slide(x: int, y: int) -> None:
    """送出真的滑鼠移動。pyautogui 只改游標的座標，拖動視窗時不一定算數。"""
    width, height = pyautogui.size()
    user32.mouse_event(0x8001, x * 65535 // (width - 1), y * 65535 // (height - 1), 0, 0)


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
        """這段時間裡最長的一次。"""
        return max((d for s, d in list(self.log) if s + d >= begin and s <= end), default=0.0)

    def top(self, begin: float, end: float) -> list[list[float]]:
        """最長的 3 次：［停多久, 按下 F5 後第幾秒開始停］。"""
        inside = [(d, s - begin) for s, d in list(self.log) if s + d >= begin and s <= end]
        return [[round(d, 2), round(s, 2)] for d, s in sorted(inside, reverse=True)[:3]]

    def answered_since(self, moment: float) -> bool:
        return bool(self.log) and self.log[-1][0] + self.log[-1][1] > moment


class App:
    def __init__(self, out: Path, command: list[str], cwd: Path) -> None:
        self.out, self.data, self.closed = out, {}, False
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

    def cpu(self, processes: list[psutil.Process] | None = None) -> float:
        """用掉的處理器時間（秒），預設是主程式加上所有工作行程。"""
        total = 0.0
        for p in processes or [self.main, *self.children()]:
            with contextlib.suppress(psutil.Error):
                t = p.cpu_times()
                total += t.user + t.system
        return total

    def rest(self, limit: float = 60) -> None:
        """等到整個程式閒下來。"""
        quiet, before, end = 0, self.cpu(), now() + limit
        while quiet < 4 and now() < end:
            time.sleep(0.5)
            after = self.cpu()
            quiet, before = (quiet + 1 if after - before < 0.15 else 0), after

    def loaded(self, enough: float = 0.75) -> bool:
        """正在大量計算：半秒內用掉這麼多秒以上的處理器時間。"""
        before = self.cpu()
        time.sleep(0.5)
        return self.cpu() - before > enough

    def shot(self, name: str) -> None:
        time.sleep(0.1)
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

    def find(self, name: str, inside: Callable = lambda _b: True) -> tuple[int, int]:
        """有這個名字的元件現在的中心位置。"""
        return center(self.locate()[name], inside)

    def move(self, spot: tuple[int, int]) -> None:
        slide(*self.place(*spot))

    def hover(self, spot: tuple[int, int], name: str) -> None:
        """滑鼠停在元件上等提示出現，截圖後移開。"""
        self.move((spot[0] - 4, spot[1]))
        time.sleep(0.1)
        self.move(spot)
        time.sleep(1.6)
        self.shot(name)
        self.move((560, 17))
        time.sleep(0.5)

    def scroll_to(self, name: str, at: tuple[int, int], top: int, bottom: int) -> tuple[int, int]:
        """滑鼠放在 at，用滾輪捲到這個元件落在 top～bottom 之間；回傳它的位置。"""
        for _ in range(30):
            spot = self.find(name, lambda b: b[0] < 900)
            if top <= spot[1] <= bottom:
                return spot
            self.move(at)
            pyautogui.scroll(-120 if spot[1] > bottom else 120)
            time.sleep(0.25)
        raise AssertionError(f"捲不到「{name}」，最後在 {spot}")

    def command(self, text: str) -> None:
        """從命令面板（Ctrl+P）執行。"""
        pyautogui.hotkey("ctrl", "p")
        time.sleep(0.8)
        paste(text)
        time.sleep(0.8)
        pyautogui.press("enter")
        time.sleep(1.2)

    def value(self, name: str) -> str | None:
        """有這個名字的欄位現在的值。"""
        with uiautomation.UIAutomationInitializerInThread():
            root = uiautomation.ControlFromHandle(self.hwnd)
            for control, _depth in uiautomation.WalkControl(root, includeTop=False, maxDepth=25):
                if control.Name != name:
                    continue
                for pattern in (
                    uiautomation.PatternId.ValuePattern,
                    uiautomation.PatternId.RangeValuePattern,
                ):
                    with contextlib.suppress(Exception):
                        return str(control.GetPattern(pattern).Value)
        return None

    def numbers(self, left: int) -> list[list]:
        """視窗裡 x 大於 left 的數字框與滑桿，現在的值（由上到下）。"""
        base, found = rect_of(self.hwnd)[0], []
        kinds = (uiautomation.ControlType.SpinnerControl, uiautomation.ControlType.SliderControl)
        with uiautomation.UIAutomationInitializerInThread():
            root = uiautomation.ControlFromHandle(self.hwnd)
            for control, _depth in uiautomation.WalkControl(root, includeTop=False, maxDepth=25):
                r = control.BoundingRectangle
                if control.ControlType not in kinds or r.left - base < left:
                    continue
                for pattern in (
                    uiautomation.PatternId.RangeValuePattern,
                    uiautomation.PatternId.ValuePattern,
                ):
                    with contextlib.suppress(Exception):
                        value = control.GetPattern(pattern).Value
                        found.append([control.ControlTypeName, control.Name, str(value)])
                        break
        return found

    def dialog(self) -> bool:
        return any(text_of(user32.GetClassNameW, h) == "#32770" for h in self._windows())

    def color(self, spot: tuple[int, int]) -> tuple[int, int, int]:
        x, y = self.place(*spot)  # pyautogui.pixel 遇到較大的裝置代碼會出錯，改用截圖
        return ImageGrab.grab(bbox=(x, y, x + 1, y + 1)).getpixel((0, 0))

    def drag(self, handle: tuple[int, int], dx: int, dy: int, seconds: float = 1.0) -> dict:
        """按住標題列拖動，看視窗跟不跟得上滑鼠。"""
        x, y = self.place(*handle)
        left, top, _right, _bottom = rect_of(self.hwnd)
        slide(x, y)
        time.sleep(0.1)
        pyautogui.mouseDown()
        time.sleep(0.1)
        behind, steps = [], 40
        for k in range(1, steps + 1):
            slide(x + dx * k // steps, y + dy * k // steps)
            time.sleep(seconds / steps)
            behind.append(abs(rect_of(self.hwnd)[0] - left - dx * k // steps))
        moved = rect_of(self.hwnd)
        pyautogui.mouseUp()
        time.sleep(0.4)
        later = rect_of(self.hwnd)
        return {
            "滑鼠移動": [dx, dy],
            "放開前視窗移動": [moved[0] - left, moved[1] - top],
            "放開後視窗移動": [later[0] - left, later[1] - top],
            "途中最多落後（像素）": max(behind[5:]),
        }

    def answer(self, name: str) -> bool:
        """按下對話框裡叫這個名字的按鈕；還沒出現就回傳 False。"""
        for hwnd in self._windows():
            if hwnd == self.hwnd:
                continue
            with uiautomation.UIAutomationInitializerInThread():
                root = uiautomation.ControlFromHandle(hwnd)
                for control, _depth in uiautomation.WalkControl(root, maxDepth=12):
                    if control.Name == name:
                        r = control.BoundingRectangle
                        pyautogui.click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
                        return True
        return False

    def close(self, button: tuple[int, int] | None = None, reply: str | None = None) -> None:
        """關閉視窗：有給位置就用滑鼠按右上角的 ✕，否則送關閉訊息。

        reply：程式會問要不要儲存時，要按的按鈕。"""
        if self.closed:
            return
        self.closed, kids = True, self.children()
        if button is None:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        else:
            self.click(button)
        if reply is not None:
            time.sleep(1.5)
            self.shot("close-asks")
            say(f"按「{reply}」", wait(lambda: self.answer(reply), 15, 0.3))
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
    say("開檔視窗", wait(app.dialog, 20))
    time.sleep(1)
    pyautogui.write(str(path), interval=0.01)
    app.shot("0-open-dialog")
    pyautogui.press("enter")
    entered = time.time()
    # 電路大的話，程式會先開好工作行程：從開始到它閒下來（Qiskit 載完）花多久
    if wait(app.children, 5) is not None:
        kid = app.children()[0]
        used, last = 0.0, time.time()
        while time.time() - last < 1.5 and time.time() - entered < 40:
            time.sleep(0.05)
            if (cpu := app.cpu([kid])) > used:
                used, last = cpu, time.time()
        app.data["工作行程開好花的時間（秒）"] = round(last - kid.create_time(), 1)
    app.rest()


class Panel:
    """要操作的元件，以及「正在執行」怎麼看：取消鈕的底色和閒置時不一樣。"""

    def __init__(self, app: App) -> None:
        named = app.locate()
        (app.out / "controls.json").write_text(
            json.dumps(named, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        self.app = app
        self.close_button = center(named["✕"])
        self.cancel = center(named["取消計算"])
        self.corner = (self.cancel[0] - 28, self.cancel[1] + 14)  # 避開圖示與文字，只看底色
        self.tabs = {
            name: center(named[name], lambda b: b[1] > 300) for name in ("數值", "機率直方圖")
        }
        self.idle = app.color(self.corner)
        say("取消鈕", self.cancel, "閒置底色", self.idle, "分頁", self.tabs)
        self.probe = Probe(app.hwnd)
        self.probe.start()

    def running(self) -> bool:
        color = self.app.color(self.corner)
        return sum(abs(a - b) for a, b in zip(color, self.idle, strict=True)) > 60

    def run(self) -> float:
        """按 F5，等到真的開始算；回傳按下的時刻。"""
        say("最前面的視窗是不是它", user32.GetForegroundWindow() == self.app.hwnd)
        begin = now()
        pyautogui.press("f5")
        started = wait(lambda: self.running() or self.app.loaded(), 10)
        say("按下 F5 後多久開始算", started, "底色", self.app.color(self.corner))
        return begin

    def finish(self) -> bool:
        """等到算完；回傳 Windows 有沒有判定過「沒有回應」。"""
        hung = threading.Event()

        def finished() -> bool:
            if user32.IsHungAppWindow(self.app.hwnd):
                hung.set()
            return not self.running() and self.probe.answered_since(now() - 0.2)

        say("算完", wait(finished, 180, 0.05))
        return hung.is_set()


def respond(app: App) -> None:
    """取樣時視窗要有回應，按取消要立刻停。"""
    data, panel = app.data, Panel(app)
    probe, running, cancel, tabs = panel.probe, panel.running, panel.cancel, panel.tabs
    handle = (560, 17)
    data["記憶體（開檔後閒置）"] = app.memory()
    data["閒置時拖動"] = [app.drag(handle, 240, 90), app.drag(handle, -240, -90)]

    # 第一次：算到一半拖動視窗、切分頁，再按取消
    begin = panel.run()
    first = {"拖動": [app.drag(handle, 240, 90)]}
    app.shot("2-running-moved")
    first["拖動"].append(app.drag(handle, -240, -90))
    first["Windows 判定沒有回應"] = bool(user32.IsHungAppWindow(app.hwnd))
    app.click(tabs["數值"])
    time.sleep(0.7)
    app.shot("3-running-numbers-tab")
    app.click(tabs["機率直方圖"])
    time.sleep(0.5)
    first["按取消時還在算"] = running() or app.loaded()
    first["工作行程數"] = len(app.children())
    pressed = now()
    app.click(cancel)
    pyautogui.moveTo(*app.place(560, 700))
    stopped = wait(lambda: probe.answered_since(pressed) and not running(), 90)
    first["按取消到恢復（秒）"] = stopped and round(stopped, 2)
    say("取消花了", stopped)
    app.shot("4-cancelled")
    first["視窗最長沒有回應（秒）"] = round(probe.longest(begin, now()), 2)
    first["按取消前就算了（秒）"] = round(pressed - begin, 1)
    data["第一次執行（中途取消）"] = first
    app.rest()

    # 第二次：讓它算完
    begin = panel.run()
    hung = panel.finish()
    second = {"算完花的時間（秒）": round(now() - begin, 1)}
    time.sleep(1.5)
    second["視窗最長沒有回應（秒）"] = round(probe.longest(begin, now()), 2)
    second["Windows 判定沒有回應"] = hung
    app.shot("5-finished")
    data["第二次執行（算完）"] = second
    data["記憶體（算完後）"] = app.memory()
    probe.stopped = True


def mitigate(app: App) -> None:
    """打開讀取錯誤緩解：執行完接著算校正，兩段期間視窗都要有回應。"""
    panel = Panel(app)
    begin = panel.run()
    hung = panel.finish()
    sampled = now()
    app.rest(90)  # 校正算完，整個程式才會閒下來
    hung |= bool(user32.IsHungAppWindow(app.hwnd))
    app.data["取樣（秒）"] = round(sampled - begin, 1)
    app.data["視窗最長沒有回應：取樣時（秒）"] = round(panel.probe.longest(begin, sampled), 2)
    app.data["視窗最長沒有回應：算校正時（秒）"] = round(panel.probe.longest(sampled, now()), 2)
    app.data["Windows 判定沒有回應"] = hung
    app.shot("5-finished")
    app.data["記憶體（算完後）"] = app.memory()
    panel.probe.stopped = True


def mps(app: App) -> None:
    """取樣後端是 Aer MPS、電路會失真：兩個分頁和入門模式都要看得到提示。"""
    panel = Panel(app)
    begin = panel.run()
    panel.finish()
    time.sleep(1.5)
    app.data["算完後又等 1.5 秒，這時是按下 F5 後第幾秒"] = round(now() - begin, 1)
    app.data["最長的 3 次停頓［停多久, 第幾秒開始］"] = panel.probe.top(begin, now())
    panel.probe.stopped = True
    app.shot("5-histogram")
    app.click(app.find("數值", lambda b: b[1] > 300))  # 有結果後面板變高，分頁往上移了
    time.sleep(1)
    app.shot("6-numbers")
    app.click(center(app.locate()["入門"]))
    time.sleep(2)
    app.shot("7-beginner")


def close_sampling(app: App) -> None:
    """取樣到一半，用滑鼠按視窗右上角的 ✕。"""
    panel = Panel(app)
    panel.run()
    time.sleep(4)
    close_now(app, panel)


def close_mitigating(app: App) -> None:
    """取樣完、校正算到一半，用滑鼠按視窗右上角的 ✕。"""
    panel = Panel(app)
    panel.run()
    panel.finish()
    time.sleep(2)
    close_now(app, panel)


def kill_sampling(app: App) -> None:
    """取樣到一半強制結束主程式（等同工作管理員的「結束工作」）：工作行程要跟著消失。"""
    panel = Panel(app)
    panel.run()
    time.sleep(3)
    kids = app.children()
    app.data["強制結束時還在算"] = app.loaded()
    app.data["強制結束時的工作行程數"] = len(kids)
    app.shot("5-before-kill")
    panel.probe.stopped = app.closed = True
    app.main.kill()
    took = wait(lambda: not any(p.is_running() for p in kids), 15, 0.01)
    app.data["工作行程全部消失花的時間（秒）"] = None if took is None else round(took, 2)
    for p in kids:
        with contextlib.suppress(psutil.Error):
            p.kill()


def close_now(app: App, panel: Panel) -> None:
    app.data["按關閉時還在算"] = app.loaded(0.3)  # 緩解只用一個核心
    app.data["按關閉時的工作行程數"] = len(app.children())
    app.shot("5-before-close")
    panel.probe.stopped = True
    app.close(panel.close_button)


def model(app: App) -> None:
    """模型面板：MPS 選項、限制說明，以及超過 16 與 30 位元時停用的按鈕和提示。"""
    beside, column = (100, 600), 540  # 滾輪停在欄位名稱上，才不會轉到數字；欄位都在右半邊
    app.click(app.find("結果", lambda b: b[1] < 30))
    time.sleep(1.5)
    app.command("顯示面板：模型")
    app.shot("2-opened")

    def button(name: str) -> tuple[int, int]:
        return app.find(name, lambda b: b[1] > 380)  # 功能區也有同名的按鈕

    def qubits(count: int) -> None:
        _x, y = app.scroll_to("量子位元", beside, 430, 630)
        app.click((column, y))
        pyautogui.hotkey("ctrl", "a")
        pyautogui.write(str(count), interval=0.05)
        pyautogui.press("tab")
        time.sleep(0.6)

    def top() -> None:
        app.move(beside)
        for _ in range(25):
            pyautogui.scroll(120)
        time.sleep(0.5)

    exact = {
        "ground": "基態",
        "scan": "能階掃描",
        "entropy": "熵曲線",
        "circuit": "以 Trotter 電路取代",
    }
    qubits(17)
    top()
    app.shot("3-exact-17")
    for key, name in exact.items():
        app.hover(button(name), f"3-exact-17-{key}")
    qubits(31)
    top()
    app.hover(button(exact["circuit"]), "4-exact-31-circuit")

    _x, y = app.scroll_to("時間演化法", beside, 430, 630)
    app.click((column, y))
    time.sleep(0.6)
    app.shot("5-methods")
    pyautogui.press("end")
    pyautogui.press("enter")
    time.sleep(0.8)
    app.scroll_to("MPS 截斷門檻", beside, 430, 640)
    app.shot("6-mps-options")
    qubits(40)
    top()
    app.shot("7-mps-40")
    for key in ("ground", "scan", "circuit"):
        app.hover(button(exact[key]), f"7-mps-40-{key}")
    app.hover(button("MPS 時間演化"), "7-mps-40-run")

    probe = Probe(app.hwnd)
    probe.start()
    begin = now()
    app.click(button("MPS 時間演化"))

    def status() -> str | None:
        return next((n for n in app.locate() if n.startswith("MPS 演化完成")), None)

    took = wait(status, 120, 0.2)
    app.data["MPS 演化 40 位元"] = status()
    say("演化完成", took)
    app.move((560, 17))
    time.sleep(1.5)
    app.data["視窗最長沒有回應（秒）"] = round(probe.longest(begin, now()), 2)
    probe.stopped = True
    app.shot("8-result")
    app.move(beside)
    for _ in range(4):  # 滑鼠停在圖上，用滾輪看圖表的下半部
        pyautogui.scroll(-120)
        time.sleep(0.1)
    time.sleep(0.6)
    app.shot("9-result-lower")
    app.move((800, 436))  # 換到按鈕列右邊的空白處再試一次
    for _ in range(12):
        pyautogui.scroll(-120)
        time.sleep(0.1)
    time.sleep(0.6)
    app.shot("9-result-lower-beside")
    app.close(center(app.locate()["✕"]), "不儲存")  # 模型參數算專案的一部分，改過就會問


TYPED = Path("C:/qcs-check/typed40.qcs")


def show_model(app: App) -> None:
    app.click(app.find("結果", lambda b: b[1] < 30))
    time.sleep(1.5)
    app.command("顯示面板：模型")


def changed(app: App, before) -> int:
    """結果面板有多少像素和之前不同。"""
    after = ImageGrab.grab(bbox=rect_of(app.hwnd)).crop((20, 410, 880, 660)).convert("L")
    return sum(abs(a - b) > 24 for a, b in zip(before.getdata(), after.getdata(), strict=True))


def look(app: App):
    return ImageGrab.grab(bbox=rect_of(app.hwnd)).crop((20, 410, 880, 660)).convert("L")


def fixed(app: App) -> None:
    """修正後：打 40 個位元，存檔再打開；滑鼠停在圖上，用滾輪看完整張圖。"""
    beside, column = (100, 600), 540
    show_model(app)
    _x, y = app.scroll_to("量子位元", beside, 430, 630)
    app.click((column, y))
    pyautogui.hotkey("ctrl", "a")
    pyautogui.write("40", interval=0.05)
    pyautogui.press("tab")
    time.sleep(0.6)
    app.shot("1-typed")
    app.data["打完後的位元數"] = app.value("量子位元")
    TYPED.unlink(missing_ok=True)
    pyautogui.hotkey("ctrl", "s")
    say("存檔視窗", wait(app.dialog, 20))
    time.sleep(1)
    pyautogui.write(str(TYPED), interval=0.01)
    pyautogui.press("enter")
    assert wait(TYPED.exists, 20) is not None, "沒有存出專案檔"
    time.sleep(1)
    saved = json.loads(TYPED.read_text(encoding="utf-8"))
    app.data["檔案裡的格式與模型"] = {
        k: saved.get(k) for k in ("format_version", "hamiltonian", "hamiltonian_full")
    }
    app.shot("2-saved")
    pyautogui.hotkey("ctrl", "n")
    time.sleep(2)
    app.data["新增專案後的位元數"] = app.value("量子位元")
    app.shot("3-new")
    open_file(app, TYPED)
    app.data["重新打開後的位元數"] = app.value("量子位元")
    app.shot("4-reopened")

    _x, y = app.scroll_to("時間演化法", beside, 430, 630)
    app.click((column, y))
    time.sleep(0.6)
    pyautogui.press("end")
    pyautogui.press("enter")
    time.sleep(0.8)
    app.move(beside)
    for _ in range(25):
        pyautogui.scroll(120)
    time.sleep(0.5)
    app.click(app.find("MPS 時間演化", lambda b: b[1] > 380))
    done = wait(lambda: any(n.startswith("MPS 演化完成") for n in app.locate()), 120, 0.2)
    say("演化完成", done)
    app.move((400, 620))  # 停在圖上，之後滑鼠都不移動
    time.sleep(1.5)
    app.shot("5-result")
    start = look(app)

    def state() -> dict:
        return {
            "狀態": next((n for n in app.locate() if n.startswith("MPS 演化完成")), "結果不見了"),
            "哈密頓量": app.value("哈密頓量"),
            "量子位元": app.value("量子位元"),
        }

    app.data["滾動前"] = state()
    ticks = 0
    for more in (3, 3, 3, 8):
        for _ in range(more):
            pyautogui.scroll(-120)
            time.sleep(0.15)
        ticks += more
        time.sleep(0.5)
        app.shot(f"6-chart-down-{ticks}")
    app.data["往下滾 17 格後"] = state()
    app.data["在模型圖上往下滾，變了幾個像素"] = changed(app, start)
    for _ in range(22):
        pyautogui.scroll(120)
        time.sleep(0.1)
    time.sleep(0.6)
    app.shot("6-chart-back-up")
    app.data["滾回最上面後"] = state()
    app.data["滾回最上面後，和原本差幾個像素"] = changed(app, start)
    for title, key in (("狀態向量", "7-statevector"), ("布洛赫球", "8-bloch")):
        app.command(f"顯示面板：{title}")
        time.sleep(1.5)
        app.move((430, 560))
        time.sleep(0.8)
        app.shot(f"{key}-before")
        start = look(app)
        for _ in range(2):
            pyautogui.scroll(-120)
            time.sleep(0.2)
        time.sleep(0.8)
        app.data[f"在{title}的圖上往下滾兩格，變了幾個像素"] = changed(app, start)
        app.shot(f"{key}-after")
    app.command("顯示面板：變分量子求解")
    time.sleep(1.5)
    app.shot("9-vqe")
    app.click(app.find("使用專案的哈密頓量"))
    time.sleep(0.6)
    app.click(app.scroll_to(VQE_RUN, beside, 430, 640))
    note = wait(lambda: any(n.startswith("VQE 未完成") for n in app.locate()), 40, 0.3)
    say("VQE 的說明", note)
    app.data["VQE 的說明"] = [n for n in app.locate() if n.startswith("VQE")]
    app.shot("9-vqe-limit")
    app.close(center(app.locate()["✕"]))


def noise(app: App) -> None:
    """雜訊面板：滑鼠停在滑桿上方的空白處，不移動，一路滾到底再滾回來。數值都不能變。"""
    app.click(app.find("結果", lambda b: b[1] < 30))
    time.sleep(1.5)
    app.move((1200, 317))
    time.sleep(0.6)
    before = app.numbers(900)
    app.shot("1-before")
    for name, delta in (("2-down", -120), ("3-back-up", 120)):
        for _ in range(16):
            pyautogui.scroll(delta)
            time.sleep(0.12)
        time.sleep(0.6)
        app.shot(name)
    after = app.numbers(900)
    app.data |= {"滾動前": before, "滾動後": after, "都沒變": before == after and len(before) > 0}


def old_opens(app: App) -> None:
    """已發佈的 v1.0.3 開啟新版存的大模型。"""
    show_model(app)
    open_file(app, TYPED)
    app.data["v1.0.3 打開後的位元數"] = app.value("量子位元")
    app.shot("1-opened-in-v1.0.3")


def record(app: App) -> None:
    """執行紀錄：展開、複製、另存 .py，再用全新的 Python 環境重跑，計數要完全相同。"""
    panel = Panel(app)
    panel.run()
    panel.finish()
    panel.probe.stopped = True
    time.sleep(1)
    app.shot("2-histogram")
    app.click(app.find("數值", lambda b: b[1] > 300))
    time.sleep(1)
    app.shot("3-numbers")
    copy = app.scroll_to("複製紀錄", (420, 600), 380, 500)
    app.shot("4-record")
    app.click(copy)
    time.sleep(0.3)
    app.shot("5-record-copied")
    text = pyperclip.paste()
    (app.out / "record.txt").write_text(text, encoding="utf-8")
    app.data["複製的紀錄"] = text.splitlines()
    app.click(app.find("複製數值", lambda b: b[1] < 100))
    time.sleep(0.5)
    numbers = pyperclip.paste()
    (app.out / "numbers.txt").write_text(numbers, encoding="utf-8")

    x, title = app.find("程式碼", lambda b: b[1] > 100)
    app.click((x + 60, title + 39))  # 語言選單沒有名稱可以找，它在「程式碼」分頁的正下方
    time.sleep(0.6)
    pyautogui.press("end")
    pyautogui.press("enter")
    time.sleep(1)
    app.shot("6-script")
    app.click(app.find("另存 .py…"))
    say("存檔視窗", wait(app.dialog, 20))
    time.sleep(1)
    script = Path("C:/qcs-check/exported.py")
    script.unlink(missing_ok=True)
    pyautogui.write(str(script), interval=0.01)
    app.shot("7-save-dialog")
    pyautogui.press("enter")
    assert wait(script.exists, 20) is not None, "沒有存出腳本"
    time.sleep(1)
    app.shot("8-saved")
    shutil.copy(script, app.out / "exported.py")

    app.click(app.find("入門"))
    time.sleep(2)
    app.shot("9-beginner")
    app.click(app.find("顯示執行紀錄"))
    time.sleep(1.2)
    app.shot("10-beginner-record")
    app.close()
    app.data |= rerun(script, numbers)


def rerun(script: Path, numbers: str) -> dict:
    """照檔頭寫的指令裝在全新的環境裡重跑，和程式複製出來的計數逐項比較。"""
    line = next(t for t in script.read_text(encoding="utf-8").splitlines() if "pip install" in t)
    packages = line.split("pip install ")[1].split()
    home = Path("C:/qcs-check/own-python")
    python = home / "Scripts" / "python.exe"
    subprocess.run([sys.executable, "-m", "venv", "--clear", str(home)], check=True)
    subprocess.run([str(python), "-m", "pip", "install", "-q", *packages], check=True)
    say("全新環境裝好", packages)
    environment = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    done = subprocess.run(
        [str(python), "-X", "utf8", str(script)], capture_output=True, env=environment, timeout=300
    )
    printed = done.stdout.decode("utf-8", "replace")
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    last = next(t for t in printed.splitlines() if t.startswith("RESULT_JSON "))
    script_counts = {
        (basis, kind, state): count
        for basis, entry in json.loads(last.removeprefix("RESULT_JSON "))["bases"].items()
        for kind in ("ideal", "noisy")
        for state, count in entry[f"{kind}_counts"].items()
    }
    names = {"理想": "ideal", "雜訊": "noisy"}
    app_counts = {  # 介面的 q0 在最左邊，腳本照 Qiskit 的慣例在最右邊
        (basis, names[kind], state[::-1]): int(count)
        for kind, basis, state, count in re.findall(
            r"^(理想|雜訊) (\w) 基底 計數 ([01]+)\t(\d+)", numbers, re.MULTILINE
        )
    }
    return {
        "檔頭的安裝指令": packages,
        "比較的計數筆數": len(app_counts),
        "計數合計": sum(app_counts.values()),
        "和畫面上的計數完全相同": app_counts == script_counts and len(app_counts) > 0,
        "不反轉位元順序時也相同": {(b, k, s[::-1]): n for (b, k, s), n in app_counts.items()}
        == script_counts,
    }


VQE_RUN = "執行 VQE"
MITIGATE = {"sim.mitigate_readout": True}
DARK = {"sim.backend": "aer_mps", "appearance.theme": "studio-dark"}
ITEMS = {  # 名稱：（操作, 設定, 專案檔）
    "respond": (respond, {}, "respond"),
    "mitigate": (mitigate, MITIGATE, "mitigate"),
    "mps": (mps, {"sim.backend": "aer_mps"}, "mps"),
    "mps-dark": (mps, DARK, "mps"),
    "model": (model, {}, None),
    "model-dark": (model, {"appearance.theme": "studio-dark"}, None),
    "record": (record, {}, "record"),
    "fixed": (fixed, {}, None),
    "fixed-dark": (fixed, {"appearance.theme": "studio-dark"}, None),
    "old-opens": (old_opens, {}, None),
    "noise": (noise, {}, None),
    "close-sampling": (close_sampling, {}, "respond"),
    "close-mitigating": (close_mitigating, MITIGATE, "mitigate"),
    "kill-sampling": (kill_sampling, {}, "respond"),
}


def operate(name: str, out: Path, program: Path, command: list[str]) -> None:
    say(f"======== {name}")
    out.mkdir(parents=True, exist_ok=True)
    act, extra, sample = ITEMS[name]
    plain = Path(f"C:/qcs-check/{sample}.qcs")  # 路徑只用英文，才能直接用鍵盤輸入
    plain.parent.mkdir(exist_ok=True)
    if sample is not None:
        shutil.copy(Path(__file__).with_name(f"{sample}.qcs"), plain)
    settings = {"ui.language": "zh_TW", "ui.mode": "research", "window.start_filled": False}
    settings |= extra
    shutil.rmtree(program / "data", ignore_errors=True)  # 不要留下前一項的版面
    (program / "data").mkdir()
    (program / "data" / "settings.json").write_text(
        json.dumps({"format_version": 1, "values": settings}), encoding="utf-8"
    )
    app = App(out, command, program)
    try:
        user32.MoveWindow(app.hwnd, 60, 40, 1280, 720, True)
        time.sleep(1)
        say("視窗", rect_of(app.hwnd))
        app.shot("0-started")
        if sample is not None:
            open_file(app, plain)
            app.shot("1-opened")
        act(app)
    finally:
        ImageGrab.grab().save(out / "last.png")
        app.close()
        text = json.dumps(app.data, ensure_ascii=False, indent=1)
        (out / "result.json").write_text(text, encoding="utf-8")
        print(text, flush=True)


def main() -> None:
    out, program = (Path(a).resolve() for a in sys.argv[1:3])
    say("螢幕", pyautogui.size(), "核心數", psutil.cpu_count())
    failed = []
    for name in sys.argv[3].split(","):
        try:
            operate(name, out / name, program, sys.argv[4:])
        except Exception:  # 一項失敗，其他項目照樣做
            failed.append(name)
            traceback.print_exc()
    sys.exit(f"沒做完：{failed}" if failed else 0)


if __name__ == "__main__":
    main()
