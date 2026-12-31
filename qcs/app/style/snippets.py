"""樣式片段（snippets）：使用者放在 `data\\snippets\\` 的小檔案，用來微調外觀。純邏輯，不需要 Qt。

兩種檔案：

- `*.qss`：Qt 樣式表。接在內建樣式後面，後面的規則蓋過前面的。裡面可以用 `{{權杖名稱}}`，
  例如 `color: {{color.accent}};`，這樣換主題時片段會跟著變色。
- `*.tokens.json`：權杖覆寫，例如 `{ "gate.pauli": "#e05a47" }`。電路畫布與圖表不是 QSS 能控制的，
  它們讀權杖，所以改顏色要用這種。

每個片段可以個別開關（設定 `style.snippets_enabled`，新放進資料夾的預設是關的，和 Obsidian 一樣）。
壞掉的片段只會被略過並說明原因，不會影響其他片段，更不會讓整個介面失去樣式。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from qcs.app.style.render import render_qss
from qcs.app.style.themes import BASE_THEMES, ThemeError, check_derived_colors, check_token_type
from qcs.app.style.tokens import Tokens
from qcs.core.messages import lmsg

QSS_SUFFIX = ".qss"
TOKENS_SUFFIX = ".tokens.json"
SETTING_ENABLED = "style.snippets_enabled"
Kind = Literal["qss", "tokens"]
_NAME_BASE = re.compile(r"[^0-9A-Za-z_\-一-鿿]+")


class SnippetError(ValueError):
    """片段有問題。訊息是寫給使用者看的白話文。"""


@dataclass
class Snippet:
    name: str  # 檔名（含副檔名），也是識別碼，例如 "my-cards.qss"
    kind: Kind
    path: Path
    text: str = ""
    tokens: dict[str, Any] = field(default_factory=dict)  # kind == "tokens" 且內容正確時才有值
    enabled: bool = False  # 使用者開了嗎（設定 style.snippets_enabled）
    applied: bool = False  # 這一輪真的套用了嗎（由主題引擎填；安全模式下開了也不會套用）
    error: str = ""  # 有值＝這個片段不會被套用
    warnings: list[str] = field(default_factory=list)  # 會套用，但有可疑之處（例如拼錯的屬性）

    @property
    def active(self) -> bool:
        """真的會被套用：已開啟、沒有錯誤。"""
        return self.enabled and not self.error

    @property
    def title(self) -> str:
        suffix = QSS_SUFFIX if self.kind == "qss" else TOKENS_SUFFIX
        return self.name[: -len(suffix)]


def kind_of(filename: str) -> Kind | None:
    """依檔名判斷種類；不是片段（暫存檔、隱藏檔、別種檔案）回傳 None。"""
    if filename.startswith((".", "~")) or filename.endswith(("~", ".tmp", ".swp", ".bak")):
        return None
    lowered = filename.lower()
    if lowered.endswith(TOKENS_SUFFIX):
        return "tokens"
    if lowered.endswith(QSS_SUFFIX):
        return "qss"
    return None


def parse_token_snippet(text: str) -> dict[str, Any]:
    """驗證權杖片段。不合法就丟 SnippetError（白話訊息）。"""
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError as exc:
        raise SnippetError(lmsg("app.style.snippets.01", exc=exc)) from exc
    if not isinstance(data, dict):
        raise SnippetError(lmsg("app.style.snippets.02"))
    for key, value in data.items():
        if not isinstance(key, str) or not key.strip():
            raise SnippetError(lmsg("app.style.snippets.03"))
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise SnippetError(lmsg("app.style.snippets.04", key=key))
    # JSON 沒有註解語法，所以名稱以底線開頭的項目當作註解，不套用（範例檔就是這樣寫的）
    tokens = {key: value for key, value in data.items() if not key.startswith("_")}
    # 在合併前整份驗證，才不會讓壞片段蓋掉前一份可用的設定。
    try:
        for key, value in tokens.items():
            check_token_type(key, value)
        check_derived_colors(BASE_THEMES["light"], tokens)
    except ThemeError as exc:
        raise SnippetError(str(exc)) from exc
    return tokens


def read_snippet(path: Path) -> Snippet:
    """讀一個片段檔。讀不到、編碼不對、格式不對都記在 error，不丟例外。"""
    kind = kind_of(path.name)
    if kind is None:
        raise ValueError(lmsg("app.style.snippets.05", name=path.name))
    snippet = Snippet(name=path.name, kind=kind, path=path)
    try:
        snippet.text = path.read_text(encoding="utf-8-sig")  # 記事本存的檔可能帶 BOM
    except UnicodeDecodeError:
        snippet.error = lmsg("app.style.snippets.06")
        return snippet
    except OSError as exc:
        snippet.error = lmsg("app.noise_profiles.02", exc=exc)
        return snippet
    if kind == "tokens":
        try:
            snippet.tokens = parse_token_snippet(snippet.text)
        except SnippetError as exc:
            snippet.error = str(exc)
    return snippet


def scan_snippets(directory: Path, enabled: list[str] | tuple[str, ...] = ()) -> list[Snippet]:
    """掃描資料夾，依檔名排序（套用順序＝排序順序，所以可以用 10-、20- 之類的前綴控制）。"""
    if not directory.is_dir():
        return []
    snippets = []
    for path in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file() or kind_of(path.name) is None:
            continue
        snippet = read_snippet(path)
        snippet.enabled = snippet.name in enabled
        snippets.append(snippet)
    return snippets


def render_snippet_qss(text: str, tokens: Tokens) -> str:
    """把片段裡的 {{權杖}} 換成目前的值。用了不存在的權杖就丟 SnippetError。"""
    try:
        return render_qss(text, tokens)
    except KeyError as exc:
        name = str(exc.args[0]).rsplit(lmsg("app.style.snippets.07"), 1)[-1]
        raise SnippetError(lmsg("app.style.snippets.08", name=name)) from exc


def merged_token_overrides(snippets: list[Snippet]) -> dict[str, Any]:
    """所有「會套用」的權杖片段合併成一份；檔名排在後面的蓋過前面的。"""
    merged: dict[str, Any] = {}
    for snippet in snippets:
        if snippet.kind == "tokens" and snippet.active:
            merged.update(snippet.tokens)
    return merged


# ── 建立新片段 ───────────────────────────────────────────
def clean_name(raw: str) -> str:
    """把使用者輸入的名稱整理成安全的檔名（不含副檔名）。只留英數、底線、減號與中文。"""
    cleaned = _NAME_BASE.sub("-", raw.strip()).strip("-_")
    for suffix in (TOKENS_SUFFIX, QSS_SUFFIX):  # 使用者可能連副檔名一起打（上面已把「.」換成「-」）
        if cleaned.lower().endswith(suffix.replace(".", "-")):
            cleaned = cleaned[: -len(suffix)]
    return cleaned[:60]


def starter_qss() -> str:
    """新建樣式片段（.qss）時的範例內容（依介面語言）。"""
    return lmsg("app.style.snippets.10")


def starter_tokens() -> str:
    """新建權杖片段（.tokens.json）時的範例內容（依介面語言）。"""
    return lmsg("app.style.snippets.11")


def __getattr__(name: str) -> str:
    """舊名稱 STARTER_QSS、STARTER_TOKENS 還能用（內容依目前的語言，所以不能是模組常數）。"""
    if name == "STARTER_QSS":
        return starter_qss()
    if name == "STARTER_TOKENS":
        return starter_tokens()
    raise AttributeError(name)


def create_snippet(directory: Path, raw_name: str, kind: Kind) -> Path:
    """在資料夾裡建立一個帶範例的新片段。名稱重複就自動加編號，不會蓋掉舊檔。"""
    base = clean_name(raw_name)
    if not base:
        raise SnippetError(lmsg("app.style.snippets.09"))
    suffix = QSS_SUFFIX if kind == "qss" else TOKENS_SUFFIX
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{base}{suffix}"
    n = 2
    while path.exists():
        path = directory / f"{base}-{n}{suffix}"
        n += 1
    path.write_text(starter_qss() if kind == "qss" else starter_tokens(), encoding="utf-8")
    return path
