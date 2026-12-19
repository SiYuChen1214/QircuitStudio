"""啟動的前半段：在匯入 qiskit、matplotlib 與整個應用層**之前**，先把啟動畫面顯示出來。

為什麼要拆出來：匯入那些套件要 1.5～2 秒，過去這段時間螢幕上什麼也沒有，使用者以為沒有啟動
（甚至再點一次）。這個模組只匯入 PySide6 與幾個很輕的檔案（實測約 0.2 秒），所以雙擊之後
很快就看得到啟動畫面，重的東西在畫面顯示之後才載入。

做的事（順序不能變）：路徑 → 日誌 → 介面縮放 → QApplication → 只允許開一個 → 啟動畫面。
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QEventLoop, QPoint, Qt, QThread, Signal
from PySide6.QtGui import QGuiApplication, QScreen
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from qcs import __version__
from qcs.app.i18n import DEFAULT_LANGUAGE, Catalog
from qcs.app.mpl_cache import prepare_matplotlib_cache
from qcs.app.paths import AppPaths, resolve_paths
from qcs.app.scale import read_ui_scale
from qcs.app.secrets import ScrubFilter, scrub
from qcs.app.style.themes import (
    BUILTIN_THEMES,
    DEFAULT_THEME,
    ThemeSpec,
    read_theme_file,
    system_variant,
)
from qcs.app.style.tokens import build_tokens
from qcs.core.messages import lmsg
from qcs.core.native_preload import preload_qiskit_native
from qcs.gui.app_icon import app_icon, set_windows_app_id
from qcs.gui.single_instance import SingleInstance, bring_to_front
from qcs.gui.splash import Splash, draw_splash
from qcs.gui.theme.system import system_mode

log = logging.getLogger("qcs")


def setup_logging(paths: AppPaths) -> None:
    """日誌寫進 data\\logs\\qcs.log。用 pythonw 啟動時沒有主控台，出了問題只能靠這個檔案查。"""
    paths.logs_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        paths.logs_dir / "qcs.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(ScrubFilter())  # 寫進檔案之前洗掉 token 之類的祕密值
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    # 這些套件的 INFO 訊息很多（轉譯的每個步驟、網路請求），會把真正的問題埋掉，網路請求也可能帶著敏感資料
    for noisy in ("qiskit", "qiskit_ibm_runtime", "urllib3", "requests", "ibm_cloud_sdk_core"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


# 啟動畫面還在的時候出了錯，要把原因寫在畫面上（excepthook 在別的函式裡，所以放這裡）
_ACTIVE: dict[str, Any] = {}


def _fail_splash(exc_type, exc, log_path) -> None:
    splash, catalog = _ACTIVE.get("splash"), _ACTIVE.get("catalog")
    if splash is None or catalog is None:
        return
    try:
        if not splash.isVisible():
            return
        reason = scrub(f"{exc_type.__name__}: {exc}").replace("\n", " ")[:90]
        splash.fail(catalog.tr("splash.failed", reason=reason, path=str(log_path)))
    except RuntimeError:  # 啟動畫面已經被關掉
        pass


def install_excepthook(paths: AppPaths) -> None:
    """最後一道防線：沒被接住的例外，記錄下來並跳出對話框，而不是讓視窗悄悄消失。"""

    def hook(exc_type, exc, tb) -> None:
        text = scrub("".join(traceback.format_exception(exc_type, exc, tb)))
        logging.getLogger("qcs").critical("未處理的例外：\n%s", text)
        _fail_splash(exc_type, exc, paths.logs_dir / "qcs.log")
        if QApplication.instance() is not None:
            box = QMessageBox()
            box.setIcon(QMessageBox.Icon.Critical)
            box.setWindowTitle("Qircuit Studio")
            box.setText(lmsg("gui.app.01"))
            box.setInformativeText(lmsg("gui.app.02", v=paths.logs_dir / "qcs.log"))
            box.setDetailedText(text)
            box.exec()

    sys.excepthook = hook


# 介面匯入不能碰模擬套件，才能讓它與背景載入並行。
PRELOAD_STEPS = (("ui", "splash.loading_ui", "qcs.gui.app"),)


@dataclass
class EarlyStart:
    """前半段做好的東西，交給 gui.app.run() 接著用。"""

    paths: AppPaths
    app: QApplication
    instance: SingleInstance
    splash: Splash | None
    safe_mode: bool
    # 主視窗建好之後放進來；之前收到「叫到前面」的通知不用做事，等一下就會出現
    shown: list[Any] = field(default_factory=list)
    # 啟動各階段的耗時（秒，從 begin() 開始算的累計）。使用者說「有時候啟動很久」時，日誌裡看得到慢在哪一段
    t0: float = field(default_factory=time.perf_counter)
    marks: dict[str, float] = field(default_factory=dict)
    catalog: Any = None  # 啟動畫面用的字串表（畫面畫成功才有）；run() 更新畫面上的狀態文字時用
    splash_screen: QScreen | None = None  # 上次開啟主視窗的螢幕

    def mark(self, name: str) -> None:
        self.marks[name] = time.perf_counter() - self.t0

    def timeline_text(self) -> str:
        return timeline_text(self.marks)


def preload_modules(early: EarlyStart | None) -> None:
    """依序匯入重量級模組，每一步先更新啟動畫面（沒有畫面就直接匯入）。

    匯入失敗不在這裡處理：例外往外丟，由 excepthook 把原因寫在啟動畫面上並跳出對話框。"""
    import importlib

    splash = early.splash if early is not None else None
    catalog = early.catalog if early is not None else None
    for stage, key, module in PRELOAD_STEPS:
        if splash is not None and catalog is not None:
            splash.set_stage(stage, catalog.tr(key))
            QApplication.processEvents()
        importlib.import_module(module)


class _EngineImports(QThread):
    """只匯入引擎；不從背景執行緒操作 Qt 視窗。"""

    loading_aer = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.error: BaseException | None = None

    def run(self) -> None:
        from importlib import import_module

        try:
            import_module("qiskit")
            self.loading_aer.emit()
            import_module("qiskit_aer")
        except BaseException as exc:
            self.error = exc


def prepare_application(early: EarlyStart) -> None:
    """模擬套件和不依賴引擎的介面匯入重疊；建立外掛和面板之前引擎必須載好。"""
    # 背景執行緒載完 Qiskit 就結束；不先在主執行緒載入原生元件，mimalloc 3.3.x 會誤把那條
    # 短命執行緒當成主執行緒，之後隨機 access violation（見 qcs.core.native_preload）
    preload_qiskit_native()
    engine = _EngineImports()
    loop = QEventLoop()
    engine.finished.connect(loop.quit)
    splash, catalog = early.splash, early.catalog
    if splash is not None and catalog is not None:

        def show_aer_stage() -> None:
            # 介面匯入較慢時，晚收到的訊息不能覆蓋接下來的啟動階段。
            if engine.isRunning():
                splash.set_stage("aer", catalog.tr("splash.loading_aer"))

        engine.loading_aer.connect(show_aer_stage, Qt.ConnectionType.QueuedConnection)
    engine.start()
    try:
        preload_modules(None)
        if engine.isRunning():
            loop.exec()
    finally:
        engine.wait()
    if engine.error is not None:
        raise engine.error  # 沿用原本的啟動錯誤處理與訊息。
    if splash is not None and catalog is not None:
        splash.set_stage("ui", catalog.tr("splash.loading_ui"))


# 日誌裡每個階段的名稱（依發生順序）
TIMELINE_LABELS = (
    ("splash", "啟動畫面"),
    ("imports", "匯入套件"),
    ("theme", "設定與主題"),
    ("plugins", "外掛"),
    ("window", "建立主視窗"),
    ("shown", "顯示視窗"),
)


def timeline_text(marks: dict[str, float]) -> str:
    """「啟動畫面 0.35 · 匯入套件 2.31 · … · 共 4.43」：每段是自己花的秒數（累計值相減），最後是總共。"""
    parts: list[str] = []
    previous = 0.0
    for key, label in TIMELINE_LABELS:
        if key in marks:
            parts.append(f"{label} {marks[key] - previous:.2f}")
            previous = marks[key]
    parts.append(f"共 {previous:.2f}")
    return " · ".join(parts)


def _read_values(settings_file: Path) -> dict[str, Any]:
    """直接讀設定檔的原始值（這時候還沒有 Settings 物件）。讀不到就是空的，不擋啟動。"""
    try:
        values = json.loads(settings_file.read_text(encoding="utf-8")).get("values", {})
    except (OSError, ValueError, AttributeError):
        return {}
    return values if isinstance(values, dict) else {}


def _theme_spec(paths: AppPaths, theme_id: Any) -> ThemeSpec:
    if isinstance(theme_id, str):
        if theme_id in BUILTIN_THEMES:
            return BUILTIN_THEMES[theme_id]
        try:  # 使用者主題：檔名不一定等於 id，所以逐個看
            for file in sorted(paths.themes_dir.glob("*.json")):
                try:
                    spec = read_theme_file(file)
                except ValueError:
                    continue
                if spec.id == theme_id:
                    return spec
        except OSError:
            pass
    return BUILTIN_THEMES[DEFAULT_THEME]


def _screen_from_layout(data: dict[str, Any], screens: list[QScreen]) -> QScreen | None:
    """優先認螢幕名稱；螢幕更名時用上次視窗中心的位置找。"""
    name = data.get("screen")
    if isinstance(name, str) and name:
        for screen in screens:
            if screen.name() == name:
                return screen
    center = data.get("window_center")
    if (
        isinstance(center, list)
        and len(center) == 2
        # QPoint uses signed 32-bit coordinates; ignore corrupted values.
        and all(type(n) is int and -(2**31) <= n < 2**31 for n in center)
    ):
        point = QPoint(*center)
        for screen in screens:
            if screen.availableGeometry().contains(point):
                return screen
    return None


def last_window_screen(paths: AppPaths) -> QScreen | None:
    """啟動畫面跟著上次主視窗所在螢幕；舊版版面檔可由 Qt 幾何資料推回位置。"""
    try:
        data = json.loads((paths.workspaces_dir / "last.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return QGuiApplication.primaryScreen()
    if not isinstance(data, dict):
        return QGuiApplication.primaryScreen()
    screens = QGuiApplication.screens()
    chosen = _screen_from_layout(data, screens)
    if chosen is not None:
        return chosen
    encoded = data.get("geometry")
    if isinstance(encoded, str):
        try:
            probe = QWidget()
            try:
                if probe.restoreGeometry(QByteArray.fromBase64(encoded.encode("ascii"))):
                    point = probe.frameGeometry().center()
                    for screen in screens:
                        if screen.availableGeometry().contains(point):
                            return screen
            finally:
                probe.deleteLater()
        except (ValueError, RuntimeError, UnicodeError):
            pass
    return QGuiApplication.primaryScreen()


def splash_tokens(paths: AppPaths, values: dict[str, Any]) -> dict[str, Any]:
    """啟動畫面用的權杖：只看主題與強調色（畫面只用到底色、文字色與強調色），不需要完整的主題引擎。"""
    theme_id = values.get("appearance.theme", values.get("appearance.mode", DEFAULT_THEME))
    if values.get("appearance.follow_system") is True and isinstance(theme_id, str):
        theme_id = system_variant(theme_id, system_mode())
    spec = _theme_spec(paths, theme_id)
    accent = values.get("appearance.accent")
    kwargs: dict[str, Any] = {"contrast": spec.contrast, "surface": spec.surface}
    if isinstance(accent, str) and accent.startswith("#") and len(accent) == 7:
        kwargs["accent"] = accent
    return dict(build_tokens(spec.mode, overrides=dict(spec.overrides) or None, **kwargs))


def begin(argv: list[str] | None = None) -> EarlyStart | None:
    """做完前半段。已經有另一個 Qircuit Studio 開著（同一個 data\\）就回傳 None，呼叫的人直接結束。"""
    t0 = time.perf_counter()
    paths = resolve_paths()
    setup_logging(paths)
    # 打包版：matplotlib 的字型快取要放在持久的地方，不然每次啟動都重掃一遍系統字型（要在匯入 matplotlib 之前）
    prepare_matplotlib_cache(paths, frozen=bool(getattr(sys, "frozen", False)))
    log.info("Qircuit Studio %s 啟動，資料夾：%s", __version__, paths.data)
    install_excepthook(paths)

    # 介面縮放：Qt 只能在建立 QApplication 之前決定。使用者自己設了環境變數就尊重它
    scale = read_ui_scale(paths.settings_file)
    if scale != 100 and "QT_SCALE_FACTOR" not in os.environ:
        os.environ["QT_SCALE_FACTOR"] = f"{scale / 100:g}"

    set_windows_app_id()  # 要在任何視窗出現之前
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("Qircuit Studio")
    app.setWindowIcon(app_icon())  # 之後的每個視窗（含對話框）都用這個圖示
    app.setStyle("Fusion")  # 搭配 QPalette 與 QSS，各平台外觀一致

    # 只允許開一個（同一個 data\）：兩個視窗會互相覆蓋設定與版面。要在讀寫任何設定之前決定
    instance = SingleInstance(paths.data)
    if not instance.acquire():
        sent = instance.notify_running()
        log.info("已經開著一個 Qircuit Studio：%s", "叫到前面" if sent else "沒有回應，直接結束")
        return None
    early = EarlyStart(paths, app, instance, None, False, t0=t0)
    instance.listen(lambda: [bring_to_front(w) for w in early.shown])

    # 按住 Shift 啟動＝安全模式：不載入外掛與樣式片段，用來救援壞掉的外掛或片段。
    # 要在放開 Shift 之前量，所以越早越好
    early.safe_mode = bool(
        QGuiApplication.queryKeyboardModifiers() & Qt.KeyboardModifier.ShiftModifier
    )

    # 啟動畫面：失敗（沒有螢幕、字型怪怪的…）不能擋住啟動，之後 run() 會用完整的主題引擎重畫一張
    try:
        values = _read_values(paths.settings_file)
        early.splash_screen = last_window_screen(paths)
        language = values.get("ui.language", DEFAULT_LANGUAGE)
        catalog = Catalog(language if isinstance(language, str) else DEFAULT_LANGUAGE)
        splash = draw_splash(
            splash_tokens(paths, values),
            catalog.tr("app.name"),
            catalog.tr("app.subtitle"),
            screen=early.splash_screen,
        )
        splash.set_stage("qiskit", catalog.tr("splash.loading_qiskit"))
        splash.show()
        app.processEvents()
        early.splash = splash
        early.catalog = catalog
        _ACTIVE["splash"] = splash
        _ACTIVE["catalog"] = catalog
    except Exception:
        log.exception("早期啟動畫面失敗，稍後改用完整的主題引擎重畫")
    early.mark("splash")
    return early
