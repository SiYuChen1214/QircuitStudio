"""暫時的：在真的 Windows 桌面上開著動態效果切換主題，檢查程式碼框底緣的漸淡和框的底色一不一樣。

操作程式和錄螢幕分成兩個行程，錄到的是使用者看到的畫面。修正前、修正後各跑一次，確認這個方法抓得到原本的錯誤。
看完就刪掉這個分支，不併入 main。

  python fade_check.py                               依序跑全部，把數字和圖（base64）印出來
  python fade_check.py app <程式資料夾> <名稱>        開程式、切換主題、比對
  python fade_check.py record <x> <y> <寬> <高> <檔>   錄螢幕，直到出現 <檔>.stop
"""

import base64
import ctypes
import io
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve()
WINDOWS = sys.platform == "win32"
OUT = Path(os.environ.get("FADE_OUT", tempfile.gettempdir())) / "fade-check"
AFTER = Path(os.environ.get("FADE_AFTER", HERE.parents[2]))
BEFORE = Path(os.environ.get("FADE_BEFORE", HERE.parents[2] / "before"))
RUNS = (
    ("after", AFTER, "1"),
    ("before", BEFORE, "1"),
    ("after150", AFTER, "1.5"),
    ("after175", AFTER, "1.75"),
)
LIMIT = 4  # 每個色版差這麼多以內算一樣，和專案的測試相同


# ── 錄螢幕 ─────────────────────────────────────────────
def record(x: int, y: int, w: int, h: int, name: str) -> None:
    """一直抓螢幕上的一塊，只留和上一張不同的，連同時刻存起來。"""
    import numpy as np
    from PySide6.QtGui import QGuiApplication, QImage

    app = QGuiApplication([])
    screen = app.primaryScreen()
    frames, times, count = [], [], 0
    end = time.time() + 40
    while time.time() < end:
        shot = screen.grabWindow(0, x, y, w, h).toImage()
        now = time.time()
        shot = shot.convertToFormat(QImage.Format.Format_RGB888)
        rows = np.frombuffer(shot.constBits(), np.uint8).reshape(shot.height(), shot.bytesPerLine())
        pixels = rows[:, : shot.width() * 3].reshape(shot.height(), shot.width(), 3).copy()
        count += 1
        if not frames or not np.array_equal(pixels, frames[-1]):
            frames.append(pixels)
            times.append(now)
        if count == 1:
            Path(name + ".ready").touch()
        if Path(name + ".stop").exists() or len(frames) >= 400:
            break
        time.sleep(0.002)
    np.savez(name, frames=np.stack(frames), times=np.array(times), count=count)


# ── 操作程式 ───────────────────────────────────────────
def app_main(root: Path, tag: str) -> None:
    sys.path.insert(0, str(root))
    from qcs.gui.startup import load_qiskit

    load_qiskit()
    import numpy as np
    from PySide6.QtCore import QEventLoop, QPoint, QTimer
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication([])
    app.setStyle("Fusion")
    import qcs
    from qcs.app.edits import AddOperation
    from qcs.app.paths import resolve_paths
    from qcs.app.startup import load_user_data
    from qcs.gui import motion
    from qcs.gui.app import build_context
    from qcs.gui.early import prepare_application
    from qcs.gui.main_window import MainWindow
    from qcs.gui.theme.engine import ThemeEngine
    from qcs.gui.widgets import scroll_fade

    assert Path(qcs.__file__).resolve().parents[1] == root.resolve(), qcs.__file__
    prepare_application()
    ctx, _ = build_context(resolve_paths(program=Path(tempfile.mkdtemp())), gui=True)
    load_user_data(ctx)
    ctx.settings.set_many(
        {
            "appearance.motion": "on",
            "appearance.theme": "studio-light",
            "appearance.follow_system": False,
        }
    )
    ThemeEngine(app, ctx).apply()
    win = MainWindow(ctx, restore_layout=False)
    win.files.prompt_unsaved = lambda: "discard"
    big = tag in ("after", "before")
    size = (1360, 820) if big else (1024, 640)
    corner = (0, -28) if tag == "after175" else (0, 0)  # 放大 1.75 倍後比螢幕高一點
    win.resize(*size)
    win.move(*corner)
    win.show()
    if WINDOWS:  # 放到最上層，不要被別的視窗擋住
        place = ctypes.windll.user32.SetWindowPos
        place.argtypes = [ctypes.c_void_p, ctypes.c_void_p, *[ctypes.c_int] * 4, ctypes.c_uint]
        place(int(win.winId()), -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def pump(seconds: float, act=None) -> None:
        """跑真正的事件迴圈。只用 processEvents 的話，該刪除的元件不會刪，會越來越慢。"""
        loop, wrong = QEventLoop(), []

        def run() -> None:
            try:
                act()
            except Exception as exc:
                wrong.append(exc)
            QTimer.singleShot(round(seconds * 1000), loop.quit)

        if act is None:
            QTimer.singleShot(round(seconds * 1000), loop.quit)
        else:
            QTimer.singleShot(0, run)
        loop.exec()
        if wrong:
            raise wrong[0]

    def busy() -> bool:
        from PySide6.QtWidgets import QWidget

        return bool(motion._transition_active(win)) or any(
            isinstance(w.graphicsEffect(), motion._MotionEffect)
            for w in win.findChildren(QWidget)
            if w.isVisible()
        )

    def settle() -> None:
        pump(0.2)
        end = time.perf_counter() + 10
        while time.perf_counter() < end and busy():
            pump(0.03)
        pump(0.4)

    win.show_engine_versions()  # 告訴各面板 Qiskit 已經載入，程式碼才會出現
    settle()
    ctx.run_command("template.load.bell.phi_plus")
    for i in range(40):
        ctx.document.execute(AddOperation("h", (i % 2,)))
    dock = win.docking.docks["code.view"]
    dock.toggleView(True)
    dock.raise_()
    settle()
    ratio = win.devicePixelRatioF()
    screen = win.screen()
    print(
        f"[{tag}] 平台 {app.platformName()}，縮放 {ratio}，螢幕 {screen.size().toTuple()}，"
        f"視窗 {win.size().toTuple()}，位置 {win.pos().toTuple()}，字型 {app.font().families()[:2]}"
    )

    def fade_of():
        """程式碼框底緣的漸淡。沒有出現的話，比對就沒有意義，直接算失敗。"""
        end = time.time() + 20
        while True:
            for f in scroll_fade._ALIVE.values():
                if f.match_background and f.edge == "bottom" and f.isVisible():
                    return f
            assert time.time() < end, "漸淡沒有出現"
            pump(0.1)

    MARGIN = 6  # 框的下面多錄幾個像素：換主題時框可能移動一點點

    def rows(fade):
        """要錄的範圍（框的下半部），以及漸淡最底一列、框的內距那一列、沒有文字的那幾欄。都是螢幕上的像素。"""
        area, view = fade.area, fade.area.viewport().geometry()
        top = max(0, view.bottom() - 110)
        at = area.mapTo(win, QPoint(0, 0)) + win.mapToGlobal(QPoint(0, 0))
        x, y = at.x() * ratio, at.y() * ratio
        edge = y + (view.bottom() + 1) * ratio
        padding = (area.height() - view.bottom() - 1) * ratio
        box = (
            round(x),
            round(y + top * ratio),
            round(area.width() * ratio),
            round((area.height() - top + MARGIN) * ratio),
        )
        last = round(edge) - (1 if ratio == 1 else 2)  # 縮放有小數時，交界那一列是混色的
        inside = round(edge + padding / 2)
        # 只看右側沒有文字的部分：最底下那行字會從漸淡底下透出一點點
        start = x + (view.left() + view.width() * 0.55) * ratio
        across = slice(round(start), round(x + (view.right() - 12) * ratio))
        return box, last, inside, across

    def gap(frame, last: int, inside: int, across: slice) -> int:
        """漸淡最底一列和它正下方的內距，每個色版最多差多少。一樣的話就看不到帶子。"""
        a, b = frame[last, across].astype(int), frame[inside, across].astype(int)
        return int(np.abs(a - b).max())

    results = []

    def play(title: str, name: str, act, *, whole: bool = True) -> None:
        """錄下 act 前後的螢幕，逐格比對。whole=False：一開始框還沒顯示，只看最後的樣子。"""
        was = rows(fade_of())
        box = was[0]
        path = str(OUT / f"{tag}-{name}")
        env = {k: v for k, v in os.environ.items() if k != "QT_SCALE_FACTOR"}
        recorder = subprocess.Popen(
            [sys.executable, str(HERE), "record", *map(str, box), path], env=env
        )
        end = time.time() + 30
        while not Path(path + ".ready").exists():
            assert time.time() < end and recorder.poll() is None, "錄影沒有開始"
            pump(0.02)
        pump(0.15)
        begin = time.time()
        pump(0, act)
        done = time.time()
        settle()
        now = rows(fade_of())
        Path(path + ".stop").touch()
        assert recorder.wait(60) == 0
        data = np.load(path + ".npz")
        frames, times = data["frames"], (data["times"] - begin) * 1000

        def local(place):
            """螢幕上的位置換成錄影裡的位置。"""
            _box, last, inside, across = place
            inside, last = inside - box[1], last - box[1]
            assert 0 < last < inside < frames.shape[1], (last, inside, frames.shape)
            return last, inside, slice(across.start - box[0], across.stop - box[0])

        # 切換前用原本的位置，切換後用新的位置
        gaps = [gap(f, *local(was if t <= 0 else now)) for f, t in zip(frames, times, strict=True)]
        judged = gaps if whole else gaps[-1:]
        ok = max(judged) <= LIMIT
        results.append(ok)
        last, inside, across = local(now)
        color = "#%02x%02x%02x" % tuple(frames[-1][last, across.start])
        want = "#%02x%02x%02x" % tuple(frames[-1][inside, across.start])
        print(
            f"[{tag}] {'相符' if ok else '不符'}｜{title}｜螢幕上 {len(frames)} 種畫面（抓了 {int(data['count'])} 次），"
            f"最大差 {max(judged)}，最後差 {gaps[-1]}，最後漸淡 {color}、框的底色 {want}"
        )
        if now[:3] != was[:3]:
            print(f"        框在過場中移動了：錄影範圍與取樣列 {was[:3]} → {now[:3]}")
        print(
            f"        指令花了 {round((done - begin) * 1000)} ms；"
            + "、".join(f"{round(t)} ms 差 {g}" for t, g in zip(times, gaps, strict=True))[:900]
        )
        moving = [i for i, t in enumerate(times) if t > 0] or [len(frames) - 1]
        some = [moving[0] - 1] if moving[0] else []
        some += [moving[round(k * (len(moving) - 1) / 5)] for k in range(6)]
        some = sorted(set(some))
        line = np.full((8, frames.shape[2], 3), (255, 0, 255), np.uint8)
        stack = [part for i in some for part in (frames[i], line)][:-1]
        save(np.concatenate(stack), f"{tag}-{name}")
        print(f"        圖 {tag}-{name}：" + "、".join(f"{round(times[i])} ms" for i in some))

    def save(array, name: str) -> None:
        array = np.ascontiguousarray(array)
        h, w = array.shape[:2]
        QImage(array.tobytes(), w, h, w * 3, QImage.Format.Format_RGB888).save(
            str(OUT / f"{name}.png")
        )

    def still(name: str) -> None:
        """整個視窗在螢幕上的樣子。"""
        settle()
        spot = win.mapToGlobal(QPoint(0, 0))
        screen.grabWindow(0, spot.x(), spot.y(), win.width(), win.height()).save(
            str(OUT / f"{tag}-{name}.png")
        )

    def toggle() -> None:
        assert ctx.run_command("view.toggle_theme")

    def reset(theme: str, mode: str) -> None:
        """回到漸淡正確的狀態：修正前的程式要改變框的大小，顏色才會恢復。"""
        ctx.settings.set("appearance.motion", "off")
        ctx.settings.set("appearance.theme", theme)
        settle()
        win.resize(size[0], size[1] + 6)
        settle()
        win.resize(*size)
        settle()
        ctx.settings.set("appearance.motion", mode)
        settle()

    def twice() -> None:
        toggle()
        pump(0.08)
        toggle()

    def step(work) -> None:
        try:
            work()
        except Exception:
            results.append(False)
            print(f"[{tag}] 失敗")
            traceback.print_exc()

    label = {"on": "動態效果開", "reduced": "動態效果減少"}
    for mode in ("on", "reduced"):
        reset("studio-light", mode)
        step(lambda m=mode: play(f"{label[m]}，淺 → 深", f"{m}-dark", toggle))
        if big and mode == "on":
            still("window-dark")
        reset("studio-dark", mode)
        step(lambda m=mode: play(f"{label[m]}，深 → 淺", f"{m}-light", toggle))
        if big and mode == "on":
            still("window-light")
    reset("studio-light", "on")
    step(lambda: play("過場還沒結束又切換一次", "twice", twice))

    def report() -> None:
        area = fade_of().area
        assert win.workspaces.switch("builtin.report")
        settle()
        theme = ctx.settings.get("appearance.theme")
        print(f"        報告截圖：主題 {theme}，看得到程式碼框 {area.isVisible()}")
        assert ctx.run_command("workspace.leave_report")

    if big:
        reset("studio-dark", "on")
        step(lambda: play("深色主題進出「報告截圖」工作區", "report", report, whole=False))
    if tag == "after":  # 1280 × 720，入門與完整模式的整個視窗
        size = (1280, 720)
        win.resize(*size)
        for ui in ("research", "beginner"):
            ctx.settings.set("ui.mode", ui)
            settle()
            if ui == "beginner":
                win.workspaces.switch("builtin.beginner")
                settle()
            dock.toggleView(True)
            dock.raise_()
            reset("studio-light", "on")
            step(lambda u=ui: play(f"1280 × 720，{u}，淺 → 深", f"720-{u}-dark", toggle))
            still(f"720-{ui}-dark")
            reset("studio-dark", "on")
            step(lambda u=ui: play(f"1280 × 720，{u}，深 → 淺", f"720-{u}-light", toggle))
            still(f"720-{ui}-light")
    print(f"[{tag}] 共 {len(results)} 項，相符 {sum(results)}，不符 {len(results) - sum(results)}")
    sys.stdout.flush()
    if tag != "after150":
        os._exit(0)
    win.close()  # 這個情境照正常方式關閉，對照結束代碼
    pump(1)
    print(f"[{tag}] 視窗已關閉：{not win.isVisible()}")
    sys.stdout.flush()


def real_exit() -> None:
    """真的執行 main.py，等視窗出現後照正常方式關閉，看結束代碼。"""
    env = {**os.environ, "QT_QPA_PLATFORM": "windows"}
    program = subprocess.Popen([sys.executable, str(AFTER / "main.py")], cwd=AFTER, env=env)
    time.sleep(30)
    print("main.py 執行 30 秒後：", "還在執行" if program.poll() is None else program.returncode)
    from PIL import ImageGrab

    ImageGrab.grab().save(OUT / "main-window.png")
    for _ in range(20):  # 第一次啟動有歡迎對話框，要關兩次
        if program.poll() is not None:
            break
        subprocess.run(["taskkill", "/PID", str(program.pid)], capture_output=True)
        time.sleep(1.5)
    print("main.py 正常關閉的結束代碼：", program.poll())
    if program.poll() is None:
        subprocess.run(["taskkill", "/PID", str(program.pid), "/T", "/F"], capture_output=True)


# ── 全部跑一遍 ─────────────────────────────────────────
def set_resolution(width: int, height: int) -> None:
    from ctypes import wintypes as w

    class Mode(ctypes.Structure):
        _fields_ = [
            ("name", ctypes.c_wchar * 32),
            ("spec", w.WORD),
            ("driver", w.WORD),
            ("size", w.WORD),
            ("extra", w.WORD),
            ("fields", w.DWORD),
            ("position", w.LONG * 2),
            ("rotate", w.DWORD),
            ("fixed", w.DWORD),
            ("printer", w.SHORT * 5),
            ("form", ctypes.c_wchar * 32),
            ("pixels", w.WORD),
            ("bits", w.DWORD),
            ("width", w.DWORD),
            ("height", w.DWORD),
            ("rest", w.DWORD * 10),
        ]

    user, mode = ctypes.WinDLL("user32"), Mode()
    mode.size = ctypes.sizeof(Mode)
    user.EnumDisplaySettingsW(None, -1, ctypes.byref(mode))
    mode.width, mode.height, mode.fields = width, height, 0x80000 | 0x100000
    print("改解析度（0 是成功）", user.ChangeDisplaySettingsW(ctypes.byref(mode), 0))


def send(path: Path) -> None:
    from PIL import Image

    data = io.BytesIO()
    Image.open(path).convert("RGB").save(data, "PNG", optimize=True)
    text = base64.b64encode(data.getvalue()).decode()
    print(f"@@SIZE {path.stem} {len(text)}")
    for i in range(0, len(text), 3000):
        print(f"@@IMG {path.stem} {i // 3000} {text[i : i + 3000]}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.iterdir():
        old.unlink()
    if WINDOWS:
        set_resolution(1920, 1080)
        print("系統", sys.getwindowsversion())
    for tag, root, scale in RUNS:
        env = {**os.environ, "QT_QPA_PLATFORM": "windows" if WINDOWS else "xcb"}
        if scale != "1":
            env["QT_SCALE_FACTOR"] = scale
        begin = time.time()
        try:
            done = subprocess.run(
                [sys.executable, str(HERE), "app", str(root), tag],
                env=env,
                timeout=420,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            print(done.stdout[-40000:])
            print(f"[{tag}] 結束代碼 {done.returncode}，用時 {round(time.time() - begin)} 秒")
            print(done.stderr[-3000:])
        except subprocess.TimeoutExpired as exc:
            print("逾時", tag, (exc.stdout or b"")[-6000:])
    if WINDOWS:
        real_exit()
    if os.environ.get("FADE_SEND", "1") == "1":
        for path in sorted(OUT.glob("*.png")):
            send(path)


if __name__ == "__main__":
    if sys.argv[1:2] == ["record"]:
        record(*map(int, sys.argv[2:6]), sys.argv[6])
    elif sys.argv[1:2] == ["app"]:
        app_main(Path(sys.argv[2]), sys.argv[3])
    else:
        main()
