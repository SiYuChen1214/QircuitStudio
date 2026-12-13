"""啟動時的使用者資料載入與接線（不需要 Qt）。

正式程式（gui/app.py）和測試共用這一個函式，測試才會走到和正式程式一樣的路徑。
過去的教訓：只有正式程式接了「設定一改就存檔」，測試沒接，結果有一個
「存檔蓋掉手改設定」的錯誤，測試完全看不到。
"""

from __future__ import annotations

from qcs.app.context import AppContext
from qcs.app.scale import read_ui_scale  # noqa: F401  舊的匯入路徑照舊可用
from qcs.core import messages
from qcs.core.templates.user import refresh_user_templates


def load_user_data(ctx: AppContext) -> list[str]:
    """載入設定、快捷鍵、最近使用清單，並接上「設定一改就存」。回傳設定檔的警告訊息。"""
    warnings = ctx.settings.load()
    # 介面語言：要在建立任何介面之前切換（所以這項設定「需要重新啟動」）
    ctx.catalog.load(ctx.settings.get("ui.language"))
    messages.set_language(
        ctx.catalog.language
    )  # 錯誤訊息、匯出欄位等也用同一種語言（工作行程靠環境變數沿用）
    ctx.keymap.load()
    ctx.recent_commands.load()
    ctx.recent_files.load()
    ctx.settings.save_requested.connect(lambda: ctx.settings.save())
    warnings += refresh_user_templates(ctx.paths.templates_dir)
    return warnings
