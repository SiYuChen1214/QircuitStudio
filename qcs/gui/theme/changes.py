"""套用外觀視窗確認的設定；草稿留在視窗，不碰執行中的主題。"""

from __future__ import annotations

from collections.abc import Mapping, Set

from qcs.app.context import AppContext


def commit_appearance(
    ctx: AppContext, edits: Mapping[str, object], resets: Set[str], *, reload_theme: bool = False
) -> None:
    """先載入剛確認匯入的主題，再成批存設定並套一次樣式。"""
    for key in resets:
        ctx.settings.get(key)
    for key, value in edits.items():
        ctx.settings.validate(key, value)
    engine = ctx.services.get("theme")
    if reload_theme and engine is not None:
        engine.reload_themes()
    changed = ctx.settings.set_many(edits, resets, persist=True)
    # 覆寫同代號的主題時，即使沒有任何設定值變動，也要重套新檔。
    if (
        reload_theme
        and engine is not None
        and not any(key.startswith("appearance.") for key in changed)
    ):
        engine.apply()
