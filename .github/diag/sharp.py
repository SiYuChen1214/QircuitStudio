"""暫時的：在真的 Windows 桌面上以 100% 縮放開啟程式，比較字型與畫法的清晰度。看完就移除，不併入 main。

不帶參數：印出系統資訊，再逐一開子行程跑每個變化。帶參數：跑一個變化，把螢幕上的畫面存成圖。
裁切圖用 base64 印在記錄裡，因為開發環境只讀得到記錄。
"""

import base64
import ctypes
import glob
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(os.environ.get("DIAG_OUT", ROOT / "output" / "diag"))
VARIANTS = {
    "noto": {},
    "noto-nohint": {"hint": "PreferNoHinting"},
    "noto-vertical": {"hint": "PreferVerticalHinting"},
    "noto-gdi": {"platform": "windows:fontengine=gdi"},
    "noto-freetype": {"platform": "windows:fontengine=freetype"},
    "jhenghei": {"cjk": "Microsoft JhengHei UI"},
    "segoe-jhenghei": {"ui": "Segoe UI", "cjk": "Microsoft JhengHei UI"},
    "noto-125": {"scale": "1.25"},
    "noto-150": {"scale": "1.5"},
}
# 邏輯座標：功能區、左欄、結果區、右欄
CROPS = [(0, 0, 480, 104), (0, 118, 280, 130), (280, 360, 480, 130), (905, 118, 370, 130)]


def system_info() -> None:
    user = ctypes.WinDLL("user32")
    value = ctypes.c_int()
    for name, code in (
        ("字型平滑", 0x4A),
        ("平滑種類（2 是 ClearType）", 0x200A),
        ("ClearType", 0x1048),
    ):
        user.SystemParametersInfoW(code, 0, ctypes.byref(value), 0)
        print(name, value.value)
    user.SystemParametersInfoW(0x4B, 1, None, 0)
    user.SystemParametersInfoW(0x200B, 0, ctypes.c_void_p(2), 0)
    user.SystemParametersInfoW(0x1049, 0, ctypes.c_void_p(1), 0)
    print("螢幕", user.GetSystemMetrics(0), user.GetSystemMetrics(1))
    print("Windows", sys.getwindowsversion())
    folder = r"C:\Windows\Fonts"
    print("Noto：", [Path(f).name for f in glob.glob(folder + r"\Noto*")])
    from fontTools.ttLib import TTCollection, TTFont

    for name in ("NotoSansTC-VF.ttf", "msjh.ttc", "segoeui.ttf", "SegUIVar.ttf"):
        path = Path(folder, name)
        if not path.exists():
            print(name, "沒有")
            continue
        font = TTCollection(path).fonts[-1] if name.endswith("ttc") else TTFont(path)
        cmap = font.getBestCmap()
        text = "機率直方圖量子位元電路畫布執行模擬" if ord("機") in cmap else "Qircuit Studio"
        hinted = 0
        for ch in text.replace(" ", ""):
            glyph = font["glyf"][cmap[ord(ch)]] if "glyf" in font else None
            program = getattr(glyph, "program", None)
            hinted += bool(program and program.getBytecode())
        print(
            name,
            font["name"].getDebugName(1),
            "| 可變" if "fvar" in font else "| 靜態",
            "| gasp",
            dict(font["gasp"].gaspRange) if "gasp" in font else None,
            f"| 有 hinting 指令的字 {hinted}/{len(text.replace(' ', ''))}",
            "| 內嵌點陣" if "EBDT" in font else "",
        )


def child(name: str) -> None:
    spec = VARIANTS[name]
    sys.path.insert(0, str(ROOT))
    from qcs.gui.startup import load_qiskit

    load_qiskit()
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint
    from PySide6.QtGui import QFont, QFontInfo, QRawFont
    from PySide6.QtWidgets import QApplication

    if "hint" in spec:
        want, setter = getattr(QFont.HintingPreference, spec["hint"]), QFont.setHintingPreference
        QFont.setHintingPreference = lambda self, _value: setter(self, want)
    app = QApplication([])
    app.setStyle("Fusion")
    from qcs.app.edits import LoadTemplate
    from qcs.app.paths import resolve_paths
    from qcs.gui.app import build_context
    from qcs.gui.main_window import MainWindow
    from qcs.gui.theme import fonts
    from qcs.gui.theme.engine import ThemeEngine

    if "cjk" in spec:
        fonts.UI_FONTS[:] = [spec["cjk"], *(f for f in fonts.UI_FONTS if f != spec["cjk"])]

    def settle(seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            time.sleep(0.005)

    ctx, _ = build_context(resolve_paths(Path(tempfile.mkdtemp())), gui=True)
    for key, value in {
        "ui.mode": "research",
        "ui.language": "zh_TW",
        "appearance.motion": "off",
    }.items():
        ctx.settings.set(key, value)
    if "ui" in spec:
        ctx.settings.set("appearance.font_ui", spec["ui"])
    engine = ThemeEngine(app, ctx, safe_mode=False)
    engine.apply()
    win = MainWindow(ctx, restore_layout=False)
    win.resize(1280, 720)
    win.move(0, 0)
    win.show()
    settle(0.6)
    ctx.document.execute(LoadTemplate("ghz", {"n": 3}))
    ctx.run_command("sim.run")
    end = time.time() + 40
    while (ctx.results.result is None or ctx.results.running) and time.time() < end:
        settle(0.05)
    settle(1.0)
    win.raise_()
    settle(0.4)
    user = ctypes.WinDLL("user32")
    user.GetWindowDpiAwarenessContext.restype = ctypes.c_void_p
    context = ctypes.c_void_p(user.GetWindowDpiAwarenessContext(ctypes.c_void_p(int(win.winId()))))
    font = app.font()
    raw = [
        QRawFont.fromFont(font, system).familyName()
        for system in (font_system("Latin"), font_system("TraditionalChinese"))
    ]
    print(
        json.dumps(
            {
                "variant": name,
                "platform": app.platformName(),
                "dpr": win.devicePixelRatioF(),
                "dpi": user.GetDpiForWindow(ctypes.c_void_p(int(win.winId()))),
                "awareness（2 是每個螢幕各自處理）": user.GetAwarenessFromDpiAwarenessContext(
                    context
                ),
                "families": font.families()[:4],
                "exact": QFontInfo(font).family(),
                "拉丁／中文": raw,
                "px": font.pixelSize(),
                "hint": str(font.hintingPreference()).split(".")[-1],
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    corner = win.mapToGlobal(QPoint(0, 0))
    shot = win.screen().grabWindow(0, corner.x(), corner.y(), win.width(), win.height())
    shot.save(str(OUT / f"{name}.png"))
    win.grab().save(str(OUT / f"{name}-grab.png"))
    sys.stdout.flush()
    os._exit(0)


def font_system(name: str):
    from PySide6.QtGui import QFontDatabase

    return getattr(QFontDatabase.WritingSystem, name)


def send(name: str) -> None:
    from PIL import Image

    path = OUT / f"{name}.png"
    if not path.exists():
        print("沒有圖", name)
        return
    image = Image.open(path).convert("RGB")
    ratio = image.width / 1280
    parts = [
        image.crop(tuple(round(v * ratio) for v in (x, y, x + w, y + h))) for x, y, w, h in CROPS
    ]
    sheet = Image.new(
        "RGB", (parts[0].width + parts[2].width, sum(p.height for p in parts[:2])), "red"
    )
    sheet.paste(parts[0], (0, 0))
    sheet.paste(parts[1], (0, parts[0].height))
    sheet.paste(parts[2], (parts[0].width, 0))
    sheet.paste(parts[3], (parts[0].width, parts[2].height))
    data = io.BytesIO()
    sheet.save(data, "PNG", optimize=True)
    text = base64.b64encode(data.getvalue()).decode()
    print(f"@@SIZE {name} {image.size} {len(text)}")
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


def install_noto() -> None:
    """這台機器沒有 Noto Sans TC：裝 Google Fonts 官方提供的同一套字。"""
    import re
    import urllib.request
    import winreg

    def fetch(url: str) -> bytes:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/4.0"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            return reply.read()

    css = fetch(
        "https://fonts.googleapis.com/css2?family=Noto+Sans+TC:wght@400;500;600;700"
    ).decode()
    found = re.findall(
        r"font-weight: (\d+);\s+src: url\((https://fonts\.gstatic\.com/[^)]+)\)", css
    )
    where = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    gdi = ctypes.WinDLL("gdi32")
    for weight, url in found:
        path = Path(r"C:\Windows\Fonts", f"NotoSansTC-{weight}.ttf")
        path.write_bytes(fetch(url))
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, where, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, f"Noto Sans TC {weight} (TrueType)", 0, winreg.REG_SZ, path.name)
        print("裝字型 Noto Sans TC", weight, gdi.AddFontResourceW(str(path)))
    subprocess.run(["net", "stop", "FontCache"], capture_output=True)
    subprocess.run(["net", "start", "FontCache"], capture_output=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    install_noto()
    set_resolution(1920, 1080)
    system_info()
    names = os.environ.get("DIAG_ONLY", "").split() or list(VARIANTS)
    for name in names:
        spec = VARIANTS[name]
        env = {**os.environ, "QT_QPA_PLATFORM": spec.get("platform", "windows")}
        if "scale" in spec:
            env["QT_SCALE_FACTOR"] = spec["scale"]
        try:
            done = subprocess.run(
                [sys.executable, __file__, name],
                env=env,
                timeout=150,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            print(done.stdout[-3000:], done.stderr[-2500:] if done.returncode else "")
        except subprocess.TimeoutExpired as exc:
            print("逾時", name, (exc.stdout or b"")[-1500:])
        send(name)


if __name__ == "__main__":
    child(sys.argv[1]) if len(sys.argv) > 1 else main()
