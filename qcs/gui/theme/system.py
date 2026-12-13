"""讀取系統明暗；只解析實際顯示的版本，不改動系統或使用者設定。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from qcs.app.style.themes import Mode, system_variant, theme_pair

if TYPE_CHECKING:  # 啟動畫面也會用這個模組，不能提早載入模擬引擎。
    from qcs.app.context import AppContext


def system_mode(scheme: Qt.ColorScheme | None = None) -> Mode | None:
    """Qt 尚未啟動或平台沒有提供明暗時，不從程式自己的調色盤反推。"""
    if scheme is None:
        if not isinstance(QGuiApplication.instance(), QGuiApplication):
            return None
        scheme = QGuiApplication.styleHints().colorScheme()
    if scheme == Qt.ColorScheme.Dark:
        return "dark"
    if scheme == Qt.ColorScheme.Light:
        return "light"
    return None


def is_system_theme(ctx: AppContext) -> bool:
    return (
        ctx.settings.get("appearance.follow_system")
        and theme_pair(ctx.settings.get("appearance.theme")) is not None
    )


def effective_theme_id(ctx: AppContext) -> str:
    """明暗變動後只換畫面；資料檔仍保留確認時的主題代號。"""
    current = ctx.settings.get("appearance.theme")
    if not ctx.settings.get("appearance.follow_system"):
        return current
    return system_variant(current, ctx.services.get("system_theme_mode"))


def resolve_pair_mode(ctx: AppContext, light_id: str, dark_id: str) -> str:
    """預覽跟隨系統。明暗未知時，保留同系列上次選擇，否則預覽淺色。"""
    current = ctx.settings.get("appearance.theme")
    selected = current if current in (light_id, dark_id) else light_id
    if theme_pair(light_id) != (light_id, dark_id):
        return current
    return system_variant(selected, ctx.services.get("system_theme_mode"))


def theme_choice_values(
    ctx: AppContext, theme_id: str, *, follow_system: bool
) -> dict[str, object]:
    """給確認按鈕的兩個設定值。暫選不寫檔，單一版本和匯入主題固定使用原版。"""
    pair = theme_pair(theme_id)
    if not follow_system or pair is None:
        return {"appearance.theme": theme_id, "appearance.follow_system": False}
    current = ctx.settings.get("appearance.theme")
    if is_system_theme(ctx) and current in pair:
        theme_id = current  # 系統切換後再次確認，不重寫已儲存的版本。
    else:
        theme_id = system_variant(theme_id, ctx.services.get("system_theme_mode"))
    return {"appearance.theme": theme_id, "appearance.follow_system": True}
