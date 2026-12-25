"""程式啟動流程：路徑 → 日誌 → QApplication → 設定 → 外掛 → 主題 → 主視窗。"""

from __future__ import annotations

import logging
import os

from PySide6.QtWidgets import QApplication

from qcs.app import builtin as app_builtin
from qcs.app.context import AppContext
from qcs.app.paths import AppPaths
from qcs.app.plugins import PluginHost
from qcs.app.startup import load_user_data
from qcs.gui import builtin as gui_builtin
from qcs.gui import garbage
from qcs.gui.early import (  # noqa: F401
    EarlyStart,
    begin,
    install_excepthook,
    prepare_application,
    setup_logging,
)
from qcs.gui.main_window import MainWindow
from qcs.gui.splash import (  # noqa: F401  舊的匯入路徑照舊可用
    SPLASH_BASELINE,
    SPLASH_H,
    SPLASH_MARGIN,
    SPLASH_REF_SCALE,
    SPLASH_TEXT,
    SPLASH_W,
    Splash,
    SplashText,
    draw_splash,
)
from qcs.gui.theme.engine import ThemeEngine

log = logging.getLogger("qcs")


def make_splash(
    app: QApplication, theme: ThemeEngine, name: str, subtitle: str, *, screen=None
) -> Splash:
    """用完整的主題引擎的權杖畫啟動畫面（早期啟動畫面失敗時的備案；測試也用它）。"""
    return draw_splash(theme.tokens, name, subtitle, screen=screen)


def build_context(paths: AppPaths, *, gui: bool) -> tuple[AppContext, PluginHost]:
    """建立 AppContext，註冊內建功能，載入設定與（已啟用的）外掛。GUI 與測試共用。"""
    ctx = AppContext(paths)
    host = PluginHost(
        ctx,
        [paths.builtin_plugins_dir, paths.user_plugins_dir],
        paths.plugin_state_file,
        gui_available=gui,
    )
    ctx.plugins = host
    host.load_builtin(app_builtin.register)
    if gui:
        host.load_builtin(gui_builtin.register)
    return ctx, host


def _scale_in_effect() -> int:
    """這次啟動實際套用的介面縮放（%），依環境變數 QT_SCALE_FACTOR。"""
    try:
        return round(float(os.environ.get("QT_SCALE_FACTOR", "1")) * 100)
    except ValueError:
        return 100


def run(argv: list[str] | None = None, early: EarlyStart | None = None) -> int:
    """early：main.py 已經做完前半段（啟動畫面早就顯示了）就傳進來；沒傳就在這裡做（測試、別的進入點）。"""
    if early is None:
        early = begin(argv)
        if early is None:
            return 0
        prepare_application(early)
    paths, app, instance, splash = early.paths, early.app, early.instance, early.splash
    safe_mode = early.safe_mode
    early.mark(
        "imports"
    )  # main.py 在 begin() 之後才匯入這個模組，所以這一段包含匯入 qiskit、matplotlib 等的時間

    if splash is not None:  # 匯入（qiskit、matplotlib…）做完了：接著讀設定與主題
        catalog = early.catalog
        splash.set_stage(
            "settings", catalog.tr("splash.loading_settings") if catalog is not None else None
        )
        app.processEvents()
    ctx, host = build_context(paths, gui=True)
    ctx.services["ui_scale_at_launch"] = _scale_in_effect()  # 外觀視窗用它判斷「要不要重新啟動」
    warnings = load_user_data(ctx)  # 載入設定與快捷鍵，並接上「設定一改就存」

    if early.splash_screen is not None:
        # 主視窗會開在上次的螢幕：字型依它的縮放選，開好之後才不用整個介面重套一次
        ctx.services["screen_scale"] = early.splash_screen.devicePixelRatio()
    theme = ThemeEngine(app, ctx, safe_mode=safe_mode)
    theme.apply()
    warnings += theme.warnings  # 壞掉的主題檔、找不到的主題：和設定的警告一起顯示在狀態列

    if splash is None:  # 早期的啟動畫面沒畫成：用完整的主題引擎重畫
        splash = make_splash(
            app, theme, ctx.tr("app.name"), ctx.tr("app.subtitle"), screen=early.splash_screen
        )
        splash.show()
        app.processEvents()

    early.mark("theme")  # 建立情境、讀設定、套用主題
    splash.set_stage("plugins", ctx.tr("splash.loading_plugins"))
    app.processEvents()  # 讓訊息真的畫出來，下面的載入會卡住畫面一陣子
    host.discover()
    if not safe_mode:
        host.load_all()
    ctx.settings.adopt_unknown()
    early.mark("plugins")

    splash.set_stage("window", ctx.tr("splash.building_window"))
    app.processEvents()
    window = MainWindow(ctx)
    early.mark("window")
    early.shown.append(window)
    if safe_mode:
        log.warning("安全模式：沒有載入外掛與樣式片段")
        window.statusBar().showMessage(ctx.tr("status.safe_mode"), 30000)
    elif warnings:
        window.statusBar().showMessage(
            ctx.tr("status.settings_warning", message=warnings[0]), 15000
        )
    if ctx.settings.get("window.start_filled"):
        window.fill_screen(screen=early.splash_screen)  # 填滿上次使用的螢幕
    splash.set_stage("show", ctx.tr("splash.showing_window"))
    window.show()
    early.mark("shown")
    # 使用者說「有時候啟動很久」時，看這一行就知道慢在哪一段（matplotlib 重建字型快取會另外記一行）
    log.info("啟動耗時（秒）：%s", early.timeline_text())
    window.show_engine_versions()
    if paths.first_run:  # 全新安裝不算升級：記成已看過這一版，避免和首次選模式一起提示「已更新」
        from qcs import __version__

        ctx.settings.set("whatsnew.seen", __version__)
    window.offer_whats_new()  # 升級後第一次開：狀態列提示看更新內容
    window.start_update_check()  # 獨立的套件版本檢查，與模擬引擎載入無關。
    garbage.install(app).settle()  # 趁啟動畫面還在：之後的完整回收才不會讓動畫頓一下
    splash.set_stage("done")
    splash.finish(window)
    # 上次沒有正常結束就會留著復原檔：在使用者開始操作之前問要不要復原（安全模式也一樣，電路是使用者的）
    recovering = window.autosave.store.exists()
    window.autosave.offer_restore()
    if paths.first_run and not safe_mode and not recovering:
        from qcs.gui.dialogs.first_run import FirstRunDialog

        FirstRunDialog(ctx, window).open()

    code = app.exec()
    instance.release()
    log.info("Qircuit Studio 結束（代碼 %s）", code)
    if window.restart_requested:  # 一定要在鎖放掉之後，新行程才不會被當成第二個執行個體
        from qcs.gui.restart import spawn_new_instance

        spawn_new_instance()
    return code
