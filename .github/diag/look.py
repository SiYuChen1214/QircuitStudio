"""暫時的：在真的 Windows 桌面（1920 × 1080、100% 縮放）上走一遍改過的面板，存下螢幕上的畫面。

看完就移除，不併入 main。不帶參數：逐一開子行程跑每種外觀。帶參數：跑一種外觀。
圖用 base64 印在記錄裡，因為開發環境只讀得到記錄。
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

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get("DIAG_OUT", ROOT / "output" / "diag"))
WINDOWS = sys.platform == "win32"
VARIANTS = {
    "zh-light": {"language": "zh_TW", "theme": "studio-light"},
    "en-dark": {"language": "en", "theme": "studio-dark"},
}
EXE = ROOT / "dist" / "QircuitStudio" / "QircuitStudio.exe"


def child(name: str) -> None:
    spec = VARIANTS[name]
    sys.path.insert(0, str(ROOT))
    from qcs.gui.startup import load_qiskit

    load_qiskit()
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint
    from PySide6.QtWidgets import QApplication

    app = QApplication([])
    app.setStyle("Fusion")
    from qcs.app.edits import AddOperation, AddRegister, CreateCompositeGate, LoadTemplate
    from qcs.app.paths import AppPaths
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context
    from qcs.gui.dialogs.appearance_dialog import AppearanceDialog
    from qcs.gui.dialogs.export_dialog import ExportDialog
    from qcs.gui.main_window import MainWindow
    from qcs.gui.theme.engine import ThemeEngine
    from tests.preset import apply_bell_noise_preset

    def settle(seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            time.sleep(0.005)

    def wait(done, seconds: float = 60) -> None:
        end = time.time() + seconds
        while not done():
            if time.time() > end:
                raise TimeoutError
            settle(0.05)
        settle(0.8)

    paths = AppPaths(ROOT, Path(tempfile.mkdtemp()) / "data", used_fallback=False)
    paths.ensure_dirs()
    first, _ = build_context(paths, gui=True)  # 語言在載入設定時才套用
    first.settings.set("ui.language", spec["language"])
    first.settings.save()
    ctx, _ = build_context(paths, gui=True)
    load_user_data(ctx)
    for key, value in {
        "ui.mode": "research",
        "ui.language": spec["language"],
        "appearance.motion": "off",
        "appearance.theme": spec["theme"],
    }.items():
        ctx.settings.set(key, value)
    engine = ThemeEngine(app, ctx, safe_mode=False)
    engine.apply()
    win = MainWindow(ctx, restore_layout=False)
    win.resize(1280, 720)
    win.move(0, 0)
    win.show()
    win.show_engine_versions()
    settle(0.8)
    print(name, app.platformName(), "dpr", win.devicePixelRatioF(), app.font().families()[:3])
    print("字型", engine.tokens["font.ui"], engine.tokens["font.cjk"], engine.tokens["font.mono"])

    def shot(step: str) -> None:
        settle(0.5)
        if WINDOWS:
            corner = win.mapToGlobal(QPoint(0, 0))
            image = win.screen().grabWindow(0, corner.x(), corner.y(), win.width(), win.height())
        else:
            image = win.grab()
        image.save(str(OUT / f"{name}-{step}.png"))

    def panel(panel_id: str):
        assert ctx.run_command(f"view.show_panel.{panel_id}"), panel_id
        settle(0.5)
        return win.docking.docks[panel_id].widget()

    def simulate() -> None:
        assert ctx.run_command("sim.run")
        wait(lambda: ctx.results.result is not None and not ctx.results.running)

    def canvas() -> None:
        for register in ("ancilla", "error_syndrome"):
            ctx.document.execute(AddRegister("q", register, 1))
        ctx.document.execute(AddRegister("c", "syndrome", 2))
        ctx.document.execute(AddOperation("rx", (0,), params=("-3*pi/4",)))
        ctx.document.execute(AddOperation("h", (1,)))
        ctx.document.execute(AddOperation("cx", (0, 1)))
        ids = {op.id for op in ctx.document.model.operations[-2:]}
        ctx.document.execute(CreateCompositeGate("bell_pair", ids))
        ctx.document.execute(AddOperation("measure", (2,), clbits=(1,)))
        ctx.document.execute(AddOperation("x", (3,), condition=(1, 1)))

    def histogram() -> None:
        apply_bell_noise_preset(ctx)
        simulate()
        panel("results.histogram")

    def compare() -> None:
        shown = panel("results.compare")
        assert shown.run()
        wait(lambda: not shown.running and shown._result is not None)

    def fresh() -> None:
        """還沒有執行過模擬，直接打開「比較」。"""
        apply_bell_noise_preset(ctx)
        compare()

    def scan() -> None:
        shown = panel("results.scan")
        shown.axis_box.setCurrentIndex(shown._axes.index(("noise", "p2")))
        shown.points.setValue(7)
        assert shown.run(), shown.note.text()
        wait(lambda: not shown.running and shown._result is not None)

    def vqe() -> None:
        shown = panel("results.vqe")
        shown._start()
        wait(lambda: shown.job is None, 120)

    def model() -> None:
        shown = panel("physics.model")
        for action in ("ground", "entropy"):
            shown.start(action)
            wait(lambda: shown._job is None, 120)

    def seven() -> None:
        ctx.document.execute(LoadTemplate("ghz", {"n": 7}))
        for q in range(7):
            ctx.document.execute(AddOperation("h", (q,)))
        simulate()
        panel("results.statevector")

    def info() -> None:
        panel("results.info")

    def numbers() -> None:
        panel("results.numbers")

    def bloch() -> None:
        panel("results.bloch")

    def inspect() -> None:
        panel("results.steps")
        ctx.run_command("inspect.mode_before_after")
        ctx.run_command("inspect.step_end")
        settle(1.5)

    steps = (
        canvas,
        fresh,
        histogram,
        numbers,
        bloch,
        inspect,
        scan,
        vqe,
        model,
        seven,
        info,
    )
    for step in steps:
        try:
            step()
            shot(step.__name__)
        except Exception:
            print("失敗", name, step.__name__)
            traceback.print_exc()
    for step, make in (("export", ExportDialog), ("appearance", AppearanceDialog)):
        dialog = make(ctx, win)
        if step == "export":
            dialog.folder.setText("C:\\")
        dialog.show()
        settle(0.8)
        shot(step)
        dialog.close()
        settle(0.3)
    sys.stdout.flush()
    os._exit(0)


def packaged() -> None:
    """打包好的程式真的開起來，看桌面上的畫面（資源、字型、圖示有沒有少）。"""
    from PIL import ImageGrab

    program = subprocess.Popen([str(EXE)], cwd=EXE.parent)
    time.sleep(40)
    print("還在執行" if program.poll() is None else f"已經結束 {program.returncode}")
    ImageGrab.grab().save(OUT / "packaged.png")
    subprocess.run(["taskkill", "/PID", str(program.pid), "/T", "/F"], capture_output=True)
    send("packaged")


def send(name: str) -> None:
    from PIL import Image

    path = OUT / f"{name}.png"
    if not path.exists():
        print("沒有圖", name)
        return
    image = Image.open(path).convert("RGB")
    data = io.BytesIO()
    image.save(data, "PNG", optimize=True)
    text = base64.b64encode(data.getvalue()).decode()
    print(f"@@SIZE {name} {image.size} {len(text)}")
    if WINDOWS:
        for i in range(0, len(text), 3000):
            print(f"@@IMG {name} {i // 3000} {text[i : i + 3000]}")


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


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    if WINDOWS:
        set_resolution(1920, 1080)
    if "--packaged" in sys.argv:
        packaged()
        return
    for name in VARIANTS:
        env = {**os.environ, "QT_QPA_PLATFORM": "windows" if WINDOWS else "offscreen"}
        try:
            done = subprocess.run(
                [sys.executable, __file__, name],
                env=env,
                timeout=420,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            print(done.stdout[-3000:], done.stderr[-3000:])
        except subprocess.TimeoutExpired as exc:
            print("逾時", name, (exc.stdout or b"")[-1500:])
        for path in sorted(OUT.glob(f"{name}-*.png")):
            send(path.stem)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in VARIANTS:
        child(sys.argv[1])
    else:
        main()
