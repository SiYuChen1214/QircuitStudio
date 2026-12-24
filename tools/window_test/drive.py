r"""從外面操作真正的 Qircuit Studio 視窗，量取樣與緩解讀取錯誤時視窗有沒有停住。

用法（在專案資料夾）：
    .venv\Scripts\python.exe tools\window_test\drive.py --app <程式資料夾> --out <輸出資料夾>

<程式資料夾>是解壓縮後的打包版，或一份原始碼的副本。裡面不能已經有 data\：測試要寫自己的設定，
不能碰到使用者正在用的那一份。

測試約 2 分鐘，期間會真的移動滑鼠、按鍵盤，請不要同時操作電腦。
要提早停止，就關掉測試開的那個 Qircuit Studio 視窗。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
from PIL import ImageGrab

HERE = Path(__file__).resolve().parent
PLUGIN = "com.qcircuitstudio.window-test"
MARK = "window-test.txt"  # 有這個檔案的 data 資料夾才是測試建立的，可以刪掉重來
now = time.perf_counter
# 用到的按鍵：Windows 的虛擬鍵碼、X11 的名稱
VIRTUAL_KEYS = {"f5": 0x74, "enter": 0x0D, "ctrl": 0x11, "o": 0x4F, "s": 0x53, ".": 0xBE}
X11_KEYS = {"enter": "Return", "f5": "F5", ".": "period"}


# ── 滑鼠、鍵盤與視窗 ─────────────────────────────────────
class Windows:
    """直接呼叫 Win32。滑鼠和鍵盤走 SendInput，和真的裝置一樣從系統的輸入佇列進來。"""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes as w

        self.c, self.w = ctypes, w
        self.user = user = ctypes.WinDLL("user32", use_last_error=True)

        class Mouse(ctypes.Structure):
            _fields_ = [
                ("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD),
                ("flags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t),
            ]  # fmt: skip

        class Keyboard(ctypes.Structure):
            _fields_ = [
                ("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("extra", ctypes.c_size_t),
            ]  # fmt: skip

        class Both(ctypes.Union):
            _fields_ = [("mouse", Mouse), ("keyboard", Keyboard)]

        class Input(ctypes.Structure):
            _fields_ = [("type", w.DWORD), ("u", Both)]

        self.Mouse, self.Keyboard, self.Both, self.Input = Mouse, Keyboard, Both, Input
        user.SendInput.argtypes = (w.UINT, ctypes.POINTER(Input), ctypes.c_int)
        user.SendMessageTimeoutW.argtypes = (
            w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t),
        )  # fmt: skip
        user.SendMessageTimeoutW.restype = ctypes.c_ssize_t
        user.SetWindowPos.argtypes = (
            w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT,
        )  # fmt: skip
        user.GetForegroundWindow.restype = w.HWND
        for name in ("IsWindow", "IsWindowVisible", "IsHungAppWindow", "SetForegroundWindow"):
            getattr(user, name).argtypes = (w.HWND,)
        user.GetWindowRect.argtypes = (w.HWND, ctypes.POINTER(w.RECT))
        user.ClientToScreen.argtypes = (w.HWND, ctypes.POINTER(w.POINT))
        user.GetWindowThreadProcessId.argtypes = (w.HWND, ctypes.POINTER(w.DWORD))
        self.EnumProc = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        user.EnumWindows.argtypes = (self.EnumProc, w.LPARAM)
        # 用實際像素工作（每個螢幕各自的縮放），截圖、滑鼠、視窗位置才會是同一套座標
        user.SetProcessDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
        user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

    def describe(self) -> str:
        import platform

        size = self.size()
        full = self.c.c_int()
        self.user.SystemParametersInfoW(0x26, 0, self.c.byref(full), 0)
        return f"{platform.platform()}，螢幕 {size[0]}×{size[1]}，拖曳時顯示視窗內容={bool(full.value)}"

    def size(self) -> tuple[int, int]:
        return self.user.GetSystemMetrics(0), self.user.GetSystemMetrics(1)

    def _send(self, *inputs) -> None:
        array = (self.Input * len(inputs))(*inputs)
        if self.user.SendInput(len(inputs), array, self.c.sizeof(self.Input)) != len(inputs):
            raise OSError(f"SendInput 失敗（{self.c.get_last_error()}）：可能被鎖定畫面或權限擋住")

    def _mouse(self, flags: int, dx: int = 0, dy: int = 0):
        return self.Input(0, self.Both(mouse=self.Mouse(dx, dy, 0, flags, 0, 0)))

    def _key(self, vk: int = 0, scan: int = 0, flags: int = 0):
        return self.Input(1, self.Both(keyboard=self.Keyboard(vk, scan, flags, 0, 0)))

    def move(self, x: int, y: int) -> None:
        left, top, width, height = (self.user.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        dx = round((x - left) * 65535 / (width - 1))
        dy = round((y - top) * 65535 / (height - 1))
        self._send(self._mouse(0x8000 | 0x4000 | 0x0001, dx, dy))  # 絕對座標、所有螢幕、移動

    def button(self, down: bool) -> None:
        self._send(self._mouse(0x0002 if down else 0x0004))

    def key(self, combo: str) -> None:
        codes = [VIRTUAL_KEYS[k] for k in combo.split("+")]
        self._send(*[self._key(vk) for vk in codes])
        self._send(*[self._key(vk, flags=0x0002) for vk in reversed(codes)])

    def text(self, text: str) -> None:
        for ch in text:  # 用 Unicode 輸入，不受輸入法影響
            self._send(self._key(scan=ord(ch), flags=0x0004), self._key(scan=ord(ch), flags=0x0006))

    def origin(self, handle: int) -> tuple[int, int]:
        point = self.w.POINT(0, 0)
        self.user.ClientToScreen(handle, self.c.byref(point))
        return point.x, point.y

    def rect(self, handle: int) -> tuple[int, int, int, int]:
        r = self.w.RECT()
        self.user.GetWindowRect(handle, self.c.byref(r))
        return r.left, r.top, r.right, r.bottom

    def raise_window(self, handle: int) -> None:
        self.user.SetWindowPos(handle, -1, 0, 0, 0, 0, 0x0002 | 0x0001)  # 測試期間保持在最上層
        self.user.SetForegroundWindow(handle)

    def is_foreground(self, handle: int) -> bool:
        return self.user.GetForegroundWindow() == handle

    def visible(self, handle: int) -> bool:
        return bool(self.user.IsWindow(handle) and self.user.IsWindowVisible(handle))

    def hung(self, handle: int) -> bool:
        return bool(self.user.IsHungAppWindow(handle))

    def ping(self, handle: int) -> bool:
        """請視窗回一個空訊息，等到它回為止。視窗停住時會一直等，等多久就是停多久。"""
        answer = self.c.c_size_t()
        return bool(
            self.user.SendMessageTimeoutW(handle, 0, 0, 0, 0, 120_000, self.c.byref(answer))
        )

    def windows_of(self, pid: int) -> list[int]:
        found = []

        def each(handle, _param):
            owner = self.w.DWORD()
            self.user.GetWindowThreadProcessId(handle, self.c.byref(owner))
            if owner.value == pid and self.user.IsWindowVisible(handle):
                found.append(handle)
            return True

        self.user.EnumWindows(self.EnumProc(each), 0)
        return found

    def grab(self, box: tuple[int, int, int, int]):
        return ImageGrab.grab(box, all_screens=True)


class X11:
    """只用來在 Linux 的虛擬桌面試跑流程，量不到「沒有回應」。"""

    def _run(self, *args: object) -> str:
        done = subprocess.run(["xdotool", *map(str, args)], capture_output=True, text=True)
        return done.stdout

    def describe(self) -> str:
        return "Linux（X11，只試跑流程）"

    def size(self) -> tuple[int, int]:
        width, height = self._run("getdisplaygeometry").split()
        return int(width), int(height)

    def move(self, x: int, y: int) -> None:
        self._run("mousemove", x, y)

    def button(self, down: bool) -> None:
        self._run("mousedown" if down else "mouseup", 1)

    def key(self, combo: str) -> None:
        self._run("key", "+".join(X11_KEYS.get(k, k) for k in combo.split("+")))

    def text(self, text: str) -> None:
        self._run("type", text)

    def rect(self, handle: int) -> tuple[int, int, int, int]:
        out = self._run("getwindowgeometry", "--shell", handle)
        values = dict(line.split("=") for line in out.split())
        x, y, width, height = (int(values.get(k, 0)) for k in ("X", "Y", "WIDTH", "HEIGHT"))
        return x, y, x + width, y + height

    def origin(self, handle: int) -> tuple[int, int]:
        return self.rect(handle)[:2]

    def raise_window(self, handle: int) -> None:
        self._run("windowactivate", "--sync", handle)

    def is_foreground(self, handle: int) -> bool:
        return self._run("getactivewindow").strip() == str(handle)

    def visible(self, handle: int) -> bool:
        return str(handle) in self._run("search", "--onlyvisible", "--name", ".").split()

    def hung(self, handle: int) -> bool:
        return False

    def ping(self, handle: int) -> bool:
        return False

    def windows_of(self, pid: int) -> list[int]:
        return [int(x) for x in self._run("search", "--onlyvisible", "--pid", pid).split()]

    def grab(self, box: tuple[int, int, int, int]):
        return ImageGrab.grab(box, xdisplay=os.environ["DISPLAY"])


# ── 被測的程式 ───────────────────────────────────────────
class App:
    def __init__(self, folder: Path, out: Path, scale: str | None = None) -> None:
        self.folder, self.out = folder, out
        self.screen = Windows() if sys.platform == "win32" else X11()
        self.log = out / "events.jsonl"
        self.log.unlink(missing_ok=True)
        self.events: list[dict] = []
        self._read = 0
        self.pings: list[tuple[float, float]] = []  # （送出, 收到回覆）
        self.hangs: list[float] = []  # Windows 判定「沒有回應」的時間點
        self.cpu: dict[int, list[tuple[float, float]]] = {}  # 行程 → （時間, 用掉的 CPU 秒數）
        self.notes: list[str] = []
        self.numbers: dict[str, object] = {}
        self.stopping = threading.Event()
        exe = folder / "QircuitStudio.exe"
        command = [exe] if exe.exists() else [sys.executable, folder / "main.py"]
        env = {
            k: v for k, v in os.environ.items() if k not in ("QT_QPA_PLATFORM", "QT_SCALE_FACTOR")
        }
        env["QCS_WINDOW_TEST_LOG"] = str(self.log)
        if scale:
            env["QT_SCALE_FACTOR"] = scale
        self.started = now()
        self.process = subprocess.Popen([str(c) for c in command], cwd=folder, env=env)

    def say(self, text: str) -> None:
        line = f"[{now() - self.started:6.2f}] {text}"
        print(line, flush=True)
        self.notes.append(line)

    # ── 事件 ───────────────────────────────────────────
    def refresh(self) -> None:
        if not self.log.exists():
            return
        with self.log.open("rb") as fh:
            fh.seek(self._read)
            chunk = fh.read()
        complete = chunk[: chunk.rfind(b"\n") + 1]  # 最後一行可能還沒寫完
        self._read += len(complete)
        self.events += [json.loads(line) for line in complete.splitlines()]

    def wait(self, event: str, since: float = 0.0, limit: float = 120.0, **want) -> dict:
        """等到出現符合的事件（since 之後的第一筆）。"""
        deadline = now() + limit
        while True:
            self.refresh()
            for e in self.events:
                if (
                    e["event"] == event
                    and e["t"] >= since
                    and all(e.get(k) == v for k, v in want.items())
                ):
                    return e
            if self.process.poll() is not None:
                raise RuntimeError(
                    f"程式提早結束（代碼 {self.process.returncode}），在等 {event} {want}"
                )
            if now() > deadline:
                raise TimeoutError(f"等了 {limit:.0f} 秒還沒有 {event} {want}")
            time.sleep(0.01)

    def state(self, event: str) -> dict:
        self.refresh()
        return next((e for e in reversed(self.events) if e["event"] == event), {})

    # ── 量反應 ─────────────────────────────────────────
    def watch(self) -> None:
        def ping() -> None:
            while not self.stopping.is_set():
                sent = now()
                if not self.screen.ping(self.handle):
                    return  # 視窗已經關掉
                self.pings.append((sent, now()))
                time.sleep(0.005)

        def hang() -> None:
            while not self.stopping.is_set():
                if self.screen.hung(self.handle):
                    if not self.hangs:
                        self.shot("not-responding")
                    self.hangs.append(now())
                time.sleep(0.1)

        def load() -> None:
            family, looked = [self.main], 0.0
            while not self.stopping.is_set():
                if now() - looked > 2:  # 找子行程要列出整台電腦的行程，不能太常做
                    family, looked = [self.main, *self.helpers()], now()
                for p in family:
                    try:
                        used = sum(p.cpu_times()[:2])
                    except psutil.Error:
                        continue
                    self.cpu.setdefault(p.pid, []).append((now(), used))
                time.sleep(0.25)

        for target in (ping, hang, load):
            threading.Thread(target=target, daemon=True).start()

    def longest_pause(self, start: float, end: float) -> float | None:
        """這段時間裡，視窗最久多久沒有回應（只有 Windows 量得到）。"""
        during = [
            (max(a, start), min(b, end)) for a, b in list(self.pings) if b > start and a < end
        ]
        return max((b - a for a, b in during), default=None)

    def busy(self, start: float, end: float) -> str:
        """這段時間裡，主程式和各工作行程平均用了幾個核心。"""
        parts = []
        for pid, samples in self.cpu.items():
            inside = [(t, used) for t, used in samples if start <= t <= end]
            if len(inside) > 1:
                cores = (inside[-1][1] - inside[0][1]) / (inside[-1][0] - inside[0][0])
                parts.append(f"{'主程式' if pid == self.pid else '工作行程'} {cores:.2f}")
        return "、".join(parts)

    def longest_pauses(self, count: int = 8) -> list[str]:
        """最長的幾次停頓，以及那時剛發生什麼事。"""
        rows = []
        longest = sorted(list(self.pings), key=lambda p: p[0] - p[1])[:count]
        for sent, got in sorted(longest):
            near = [e for e in self.events if e["event"] != "window" and e["t"] <= got]
            what = ""
            if near:
                e = near[-1]
                state = {k: v for k, v in e.items() if k in ("running", "done", "ops", "dirty")}
                what = f"，{got - e['t']:.2f} 秒前是 {e['event']} {state}"
            rows.append(f"第 {sent - self.started:.2f} 秒停 {got - sent:.3f} 秒{what}")
        return rows

    # ── 操作 ───────────────────────────────────────────
    def attach(self) -> None:
        info = self.wait("window", limit=180)
        self.handle, self.pid, self.scale = info["handle"], info["pid"], info["scale"]
        self.spots = {k: info[k] for k in ("close", "gate", "drag")}
        self.main = psutil.Process(self.pid)
        self.say(f"視窗出現（{info['size'][0]}×{info['size'][1]}，縮放 {self.scale:.0%}）")
        self.screen.raise_window(self.handle)
        time.sleep(0.3)
        left, top, right, bottom = self.screen.rect(self.handle)
        width, height = self.screen.size()
        if left < 0 or top < 0 or right > width or bottom > height:
            raise RuntimeError(
                f"螢幕 {width}×{height} 放不下測試視窗（{left}, {top}）到（{right}, {bottom}）"
            )
        self.click("drag")  # 點一下標題列的空白處：真正的點擊一定會讓視窗取得焦點
        time.sleep(0.7)
        if not self.screen.is_foreground(self.handle):
            raise RuntimeError("測試視窗沒有取得焦點，鍵盤會打到別的程式，先停止")
        self.watch()

    def at(self, spot: str) -> tuple[int, int]:
        x, y = self.screen.origin(self.handle)
        dx, dy = self.spots[spot]
        return round(x + dx * self.scale), round(y + dy * self.scale)

    def click(self, spot: str) -> float:
        self.screen.move(*self.at(spot))
        time.sleep(0.05)
        self.screen.button(True)
        time.sleep(0.03)
        clicked = now()
        self.screen.button(False)
        return clicked

    def press(self, combo: str) -> float:
        if not self.screen.is_foreground(self.handle):
            raise RuntimeError("測試視窗失去焦點，先停止，避免按鍵打到別的程式")
        pressed = now()
        self.screen.key(combo)
        return pressed

    def drag(self, label: str, step: tuple[int, int], steps: int = 20) -> None:
        """按住標題列空白處拖曳，滑鼠一直動，看視窗最久隔多久才跟著動一次。"""
        x, y = self.at("drag")
        first = before = self.screen.rect(self.handle)
        self.screen.move(x, y)
        time.sleep(0.05)
        self.screen.button(True)
        last = pressed = now()
        gaps, i = [], 0
        while len(gaps) < steps and now() - pressed < 90:
            i += 1
            k = steps - abs(steps - i % (2 * steps))  # 0 → steps → 0：停很久也不會拖出螢幕
            self.screen.move(x + step[0] * k, y + step[1] * k)
            time.sleep(0.015)
            after = self.screen.rect(self.handle)
            if after != before:
                gaps.append(now() - last)
                before, last = after, now()
        self.screen.button(False)
        slowest = max([*gaps, now() - last])
        moved = [before[0] - first[0], before[1] - first[1]]
        self.numbers[f"drag.{label}"] = {"slowest": slowest, "followed": len(gaps), "moved": moved}
        self.say(
            f"{label}拖曳視窗：跟著滑鼠移動 {len(gaps)} 次，到 ({moved[0]}, {moved[1]})，"
            f"最久隔 {slowest:.3f} 秒才動"
        )

    def shot(self, name: str) -> None:
        try:
            self.screen.grab(self.screen.rect(self.handle)).save(self.out / f"{name}.png")
        except OSError as exc:
            self.say(f"截圖 {name} 失敗：{exc}")

    # ── 行程 ───────────────────────────────────────────
    def helpers(self) -> list[psutil.Process]:
        """程式自己開的工作行程。"""
        found = []
        try:
            family = self.main.children(recursive=True)
        except psutil.Error:  # 程式已經結束
            return []
        for p in family:
            try:
                line = " ".join(p.cmdline())
            except psutil.Error:
                continue
            if "spawn_main" in line or "--multiprocessing-fork" in line:
                found.append(p)
        return found

    def settle(self, quiet: float = 1.0, limit: float = 30.0) -> None:
        """等到工作行程都不再用 CPU（開好了，或停下來了）。"""
        begin = last = now()
        used = -1.0
        while now() - begin < limit and (now() - last < quiet or now() - begin < 2.5):
            total = 0.0
            for p in self.helpers():
                try:
                    total += sum(p.cpu_times()[:2])
                except psutil.Error:
                    continue
            if total != used:
                used, last = total, now()
            time.sleep(0.05)

    def ready_times(self, quiet: float = 1.0, limit: float = 60.0) -> None:
        """工作行程開好要多久：從行程建立，到它載完 Qiskit、不再用 CPU。"""
        begin, seen = now(), {}
        clock = time.time() - now()  # 行程的建立時間是日期時間，換成同一個時鐘
        while now() - begin < limit:
            for p in self.helpers():
                try:
                    used = sum(p.cpu_times()[:2])
                    old = seen.get(p.pid)
                    if old is None or used > old["cpu"]:
                        seen[p.pid] = {"born": p.create_time() - clock, "cpu": used, "last": now()}
                except psutil.Error:
                    continue
            idle = all(now() - s["last"] > quiet for s in seen.values())
            if now() - begin > 3.0 and idle:
                break
            time.sleep(0.05)
        ready = sorted(s["last"] - s["born"] for s in seen.values())
        self.numbers["workers.ready"] = ready
        self.say(
            f"工作行程 {len(ready)} 個，開好各花 {'、'.join(f'{r:.1f}' for r in ready)} 秒"
            if ready
            else "沒有工作行程（這一版在主程式裡計算）"
        )
        self.memory("開好後")

    def memory(self, label: str) -> None:
        rows = []
        for p in [self.main, *self.helpers()]:
            try:
                info = p.memory_info()
            except psutil.Error:
                continue
            private = getattr(info, "private", None)  # Windows 才有：已提交的私有記憶體
            rows.append({"rss": info.rss, "private": private, "main": p.pid == self.pid})
        self.numbers[f"memory.{label}"] = rows
        self.say(
            f"記憶體（{label}）："
            + "；".join(
                f"{'主程式' if r['main'] else '工作行程'} 使用 {r['rss'] / 2**20:.0f} MB"
                + (f"、提交 {r['private'] / 2**20:.0f} MB" if r["private"] else "")
                for r in rows
            )
        )

    # ── 收尾 ───────────────────────────────────────────
    def kill(self) -> None:
        """不管成功或失敗，都不留下這個測試開的行程。"""
        self.stopping.set()
        try:
            family = psutil.Process(self.process.pid).children(recursive=True)
        except psutil.Error:
            family = []
        for p in [*family, self.process]:
            try:
                p.kill()
            except (psutil.Error, OSError):
                continue


# ── 測試流程 ─────────────────────────────────────────────
def prepare(folder: Path) -> Path:
    """在這份程式旁邊建立測試專用的設定：打開緩解、關掉更新檢查，並啟用記錄外掛。"""
    if not any((folder / name).is_file() for name in ("QircuitStudio.exe", "main.py")):
        raise SystemExit(f"{folder} 裡沒有 QircuitStudio.exe 或 main.py，請確認路徑。")
    data = folder / "data"
    if (data / MARK).is_file():  # 上次測試自己建立的，重來一次就好
        shutil.rmtree(data)
    if data.exists():
        raise SystemExit(f"{data} 已經存在。請換一份沒有用過的程式資料夾，測試不會動到既有的設定。")
    (data / "plugins").mkdir(parents=True)
    (data / MARK).write_text(
        "tools/window_test/drive.py 建立的測試設定，可以刪除。\n", encoding="utf-8"
    )
    shutil.copytree(HERE / "recorder", data / "plugins" / "window_test")
    values = {
        "sim.mitigate_readout": True,
        "ui.mode": "research",
        "ui.language": "zh_TW",
        "updates.check": False,
        "whatsnew.seen": "1.0.3",
        "window.start_filled": False,
    }
    settings = {"format_version": 1, "values": values}
    (data / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    state = {"enabled": {PLUGIN: True}}
    (data / "plugin-state.json").write_text(json.dumps(state), encoding="utf-8")
    project = data / "ghz10.qcs"
    shutil.copy2(HERE / "ghz10.qcs", project)
    return project


def idle(app: App) -> None:
    """等到沒有在取樣、也沒有在校正。"""
    while app.state("run").get("running") or app.state("mitigation").get("running"):
        time.sleep(0.05)
        if app.process.poll() is not None:
            raise RuntimeError("程式提早結束")


def scenario(app: App, project: Path) -> None:
    n = app.numbers
    app.attach()
    n["start"] = now() - app.started

    app.press("ctrl+o")
    deadline = now() + 30
    while not (dialogs := [h for h in app.screen.windows_of(app.pid) if h != app.handle]):
        if now() > deadline:
            raise TimeoutError("開啟檔案的視窗沒有出現")
        time.sleep(0.05)
    time.sleep(1.0)
    app.shot("0-open-dialog")
    if not app.screen.is_foreground(dialogs[0]):
        app.say("開啟檔案的視窗不在最前面，仍試著輸入路徑")
    app.screen.text(str(project))
    time.sleep(0.2)
    app.screen.key("enter")
    app.wait("document", ops=10)
    app.say("用 Ctrl+O 開啟 10 個位元的 GHZ 電路（1,000,000 次取樣、有雜訊、打開緩解）")
    app.ready_times()
    app.shot("1-opened")

    # 第一次執行：取樣時拖視窗，校正中再拖、再編輯、再按一次 F5
    t = app.press("f5")
    run = app.wait("run", t, running=True)
    n["f5"] = run["t"] - t
    app.drag("取樣中", (3, 1))
    result = app.wait("run", run["t"], running=False)
    begun = app.wait("mitigation", run["t"], running=True)
    n["sampling"] = {"took": result["t"] - run["t"], "pause": app.longest_pause(t, result["t"])}
    app.say(f"取樣 {result['t'] - run['t']:.2f} 秒，視窗最久停 {seconds(n['sampling']['pause'])}")
    time.sleep(0.4)
    app.shot("2-calibrating")
    app.drag("校正中", (-3, -1))  # 拖回原位
    app.shot("3-calibrating-moved")
    t = app.click("gate")
    edited = app.wait("document", t, ops=11)
    n["edit"] = edited["t"] - t
    time.sleep(0.3)
    app.shot("4-calibrating-edited")
    t = app.press("f5")
    again = app.wait("run", t, running=True)
    n["f5.again"] = again["t"] - t
    first = app.state("mitigation")
    n["still.calibrating"] = {
        "edit": not ended(app, begun, edited["t"]),
        "f5": not ended(app, begun, again["t"]),
    }
    app.say(
        f"校正中點閘清單加一個 X：{n['edit']:.3f} 秒後電路更新（當時還在校正：{yes(n, 'edit')}）；"
        f"再按 F5：{n['f5.again']:.3f} 秒後開始（當時還在校正：{yes(n, 'f5')}）"
    )
    second = app.wait("run", again["t"], running=False)
    done = app.wait("mitigation", second["t"], done=True, result=second["result"], limit=180)
    stop = next(
        (
            e["t"]
            for e in app.events
            if e["event"] == "mitigation" and e["t"] > begun["t"] and not e["running"]
        ),
        done["t"],
    )
    n["calibrating"] = {
        "took": stop - begun["t"],
        "pause": app.longest_pause(begun["t"], stop),
        "pause.until.done": app.longest_pause(begun["t"], done["t"]),
        "error": first.get("error"),
    }
    app.say(
        f"校正 {stop - begun['t']:.2f} 秒，視窗最久停 {seconds(n['calibrating']['pause'])}；"
        f"第二次的結果與緩解都完成，全程最久停 {seconds(n['calibrating']['pause.until.done'])}"
    )
    alone = app.wait("mitigation", second["t"], running=True)
    app.say(
        f"第二次的校正 {done['t'] - alone['t']:.2f} 秒（沒有別的計算同時進行），"
        f"各用了幾個核心：{app.busy(alone['t'], done['t'])}"
    )
    n["calibrating.alone"] = done["t"] - alone["t"]
    time.sleep(0.8)
    app.shot("5-second-done")
    app.memory("算完後")

    t = app.press("ctrl+s")
    app.wait("document", t, dirty=False)
    app.say("Ctrl+S 存檔")

    # 取消：取樣到一半按 Ctrl+.
    t = app.press("f5")
    app.wait("run", t, running=True)
    time.sleep(0.4)
    t = app.press("ctrl+.")
    stopped = app.wait("run", t, running=False)
    time.sleep(0.2)
    cancelled = app.state("run").get("message") == "status.run_cancelled"
    n["cancel"] = {"took": stopped["t"] - t, "cancelled": cancelled}
    app.say(
        f"取樣中按 Ctrl+.：{n['cancel']['took']:.3f} 秒後停止（{'已取消' if cancelled else '沒取消到，已經算完'}）"
    )
    idle(app)
    app.settle()  # 被取消的行程會補開一個

    # 校正到一半按 ✕
    t = app.press("f5")
    run = app.wait("run", t, running=True)
    result = app.wait("run", run["t"], running=False)
    app.wait("mitigation", result["t"], running=True)
    time.sleep(0.5)
    calibrating = bool(app.state("mitigation").get("running"))
    app.shot("6-before-close")
    helpers = app.helpers()
    t = app.click("close")
    while app.screen.visible(app.handle):
        if now() - t > 120:
            raise TimeoutError("按 ✕ 之後 120 秒視窗還在")
        time.sleep(0.005)
    gone = now() - t
    app.process.wait(timeout=120)
    exited = now() - t
    time.sleep(1.0)
    left = [p.pid for p in helpers if alive(p)]
    n["close"] = {
        "calibrating": calibrating, "gone": gone, "exited": exited,
        "workers": len(helpers), "left": len(left), "code": app.process.returncode,
    }  # fmt: skip
    app.say(
        f"校正到一半按 ✕（還在校正：{'是' if calibrating else '否'}）：{gone:.3f} 秒後視窗消失，"
        f"{exited:.2f} 秒後程式結束；{len(helpers)} 個工作行程留下 {len(left)} 個"
    )


def alive(p: psutil.Process) -> bool:
    try:
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


def ended(app: App, begun: dict, moment: float) -> bool:
    """這次校正在 moment 之前就結束了嗎。"""
    return any(
        e["event"] == "mitigation" and begun["t"] < e["t"] < moment and not e["running"]
        for e in app.events
    )


def seconds(value: float | None) -> str:
    return "（量不到）" if value is None else f"{value:.3f} 秒"


def yes(numbers: dict, key: str) -> str:
    return "是" if numbers["still.calibrating"][key] else "否"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scale", help="再放大幾倍，例如 1.25（平常不用給，跟著系統）")
    args = parser.parse_args()
    if not sys.stdout.isatty():  # 被別的程式接走輸出時，Windows 預設用舊編碼，印中文會出錯
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    folder, out = args.app.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    project = prepare(folder)
    app = App(folder, out, args.scale)
    app.say(app.screen.describe())
    code = 0
    try:
        scenario(app, project)
    except Exception as exc:  # 失敗也要留下量到的東西
        app.say(f"沒有做完：{type(exc).__name__}: {exc}")
        if hasattr(app, "handle") and app.screen.visible(app.handle):
            app.shot("failed")
        code = 1
    finally:
        app.kill()
        app.numbers["hung.samples"] = len(app.hangs)
        app.numbers["longest.pauses"] = pauses = app.longest_pauses()
        for line in pauses:
            app.say(line)
        report = {"notes": app.notes, "numbers": app.numbers}
        text = json.dumps(report, ensure_ascii=False, indent=2)
        (out / "report.json").write_text(text, encoding="utf-8")
    if app.hangs:
        app.say(f"Windows 有 {len(app.hangs) / 10:.0f} 秒判定視窗「沒有回應」")
    return code


if __name__ == "__main__":
    sys.exit(main())
