"""設定視窗背後的搜尋與分頁（純函式，不需要 Qt）。

搜尋規則：查詢用空白切成幾個詞，每個詞都要在「標題、說明、設定 id、分類、標籤、外掛名稱」
任何一處出現（不分大小寫）才算符合。標籤裡有中英文同義詞，所以搜「shots」「取樣」都找得到；
找不到子字串時，才拿標題、標籤做寬鬆的比對（錯字、少打字也能撈到）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from qcs.app.commands import Command
from qcs.app.context import AppContext
from qcs.app.search import best_score
from qcs.app.settings import SettingSpec

# 設定視窗上方的「其他設定頁面」（依序）：有些設定不是一個值，而是一整個頁面（快捷鍵、樣式片段…）。
# 命令不存在（例如外掛管理頁還沒載入）就不列出。
PAGE_COMMANDS = (
    "settings.appearance",
    "settings.keymap",
    "settings.snippets",
    "workspace.manage",
    "settings.plugins",
    "settings.profile_export",
    "settings.profile_import",
)


@dataclass(frozen=True)
class SettingsPage:
    command: Command
    title: str
    texts: tuple[str, ...]  # 搜尋用


@dataclass
class SearchResult:
    specs: list[SettingSpec] = field(default_factory=list)
    pages: list[SettingsPage] = field(default_factory=list)
    hidden_advanced: int = 0  # 因為「進階」被收起來、但其實符合的設定數


def visible_specs(ctx: AppContext) -> list[SettingSpec]:
    return [s for s in ctx.setting_specs if not s.hidden]


def choice_label(ctx: AppContext, spec: SettingSpec, choice: Any) -> str:
    """列舉選項的顯示文字：先找專屬的字串，再找 設定id.選項，都沒有就直接用選項本身。"""
    for key in (f"setting.{spec.id}.choice.{choice}", f"{spec.id}.{choice}"):
        if ctx.catalog.has(key):
            return ctx.tr(key)
    return str(choice)


def spec_texts(ctx: AppContext, spec: SettingSpec) -> list[str]:
    owner = [] if spec.owner == "builtin" else [spec.owner]
    return [
        ctx.tr(spec.title_key),
        ctx.tr(spec.description_key) if spec.description_key else "",
        spec.id,
        ctx.tr(spec.section),
        *spec.tags,
        *owner,
    ]


def settings_pages(ctx: AppContext) -> list[SettingsPage]:
    pages = []
    for cid in PAGE_COMMANDS:
        cmd = ctx.commands.get(cid)
        if cmd is None:
            continue
        title = ctx.command_title(cmd)
        pages.append(SettingsPage(cmd, title, (title, cmd.id, *cmd.keywords)))
    return pages


def _matches(query: str, texts: list[str], loose: list[str]) -> bool:
    tokens = query.lower().split()
    haystack = [t.lower() for t in texts]
    if all(any(tok in text for text in haystack) for tok in tokens):
        return True
    return best_score(query, loose) is not None  # 寬鬆：只比標題與標籤（短，才不會什麼都符合）


def search(ctx: AppContext, query: str = "", *, show_advanced: bool = False) -> SearchResult:
    """依查詢找設定與頁面。沒有查詢＝全部。進階設定預設收起來，但有查詢時只要符合就一定列出，
    不然使用者搜「閘顏色」會以為沒有這項。"""
    query = query.strip()
    result = SearchResult()
    for spec in visible_specs(ctx):
        texts = spec_texts(ctx, spec)
        if query and not _matches(query, texts, [texts[0], *spec.tags]):
            continue
        if spec.advanced and not show_advanced and not query:
            result.hidden_advanced += 1
            continue
        result.specs.append(spec)
    for page in settings_pages(ctx):
        if not query or _matches(query, list(page.texts), [page.title, *page.command.keywords]):
            result.pages.append(page)
    return result


def sections(ctx: AppContext, specs: list[SettingSpec]) -> list[tuple[str, list[SettingSpec]]]:
    """依分類分組（保持註冊順序，分類也依第一次出現的順序）。"""
    grouped: dict[str, list[SettingSpec]] = {}
    for spec in specs:
        grouped.setdefault(spec.section, []).append(spec)
    return [(ctx.tr(key), items) for key, items in grouped.items()]
