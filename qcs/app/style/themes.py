"""主題：內建十六個（五個基本款＋十一個品牌款），加上使用者匯入的 `themes/*.json`。純資料與驗證，不需要 Qt。

一個主題由三件事決定：明暗（mode）、對比等級（contrast）、面板質感（surface）。
基本款（也是使用者主題的 `base` 可以選的）：

| id                  | 明暗 | 對比   | 質感           |
| ------------------- | ---- | ------ | -------------- |
| light               | 淺色 | 標準   | 玻璃（半透明） |
| dark                | 深色 | 標準   | 玻璃（半透明） |
| high-contrast-light | 淺色 | 高     | 平面（不透明） |
| high-contrast-dark  | 深色 | 高     | 平面（不透明） |
| paper               | 淺色 | 標準   | 平面（不透明） |

品牌款（`brand_themes/*.json`，由 tools/make_themes.py 產生並驗證對比度）：
studio-light（**預設**）、studio-dark、clay-light、clay-dark、emerald-light、emerald-dark、mono-dark、
orbit-light、orbit-dark、arcade-light、arcade-dark。
都是平面質感，帶一組權杖覆寫（顏色、圓角尺度、字型與字距）。

使用者主題是一個 JSON：選一個基本款當 `base`，再覆寫幾個權杖（例如閘的顏色）。
強調色、字型、圓角、密度仍由使用者的外觀設定決定，主題只負責「底」。
"""

from __future__ import annotations

import json
import logging
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from qcs.core.messages import lmsg

Mode = Literal["light", "dark"]
Contrast = Literal["standard", "high"]
Surface = Literal["glass", "flat"]

THEME_FORMAT_VERSION = 1
DEFAULT_THEME = "studio-light"
_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")


def is_valid_theme_id(value: Any) -> bool:
    return isinstance(value, str) and _ID_PATTERN.fullmatch(value) is not None


class ThemeError(ValueError):
    """主題檔不合法。訊息是寫給使用者看的白話文。"""


@dataclass(frozen=True)
class ThemeSpec:
    id: str
    mode: Mode
    contrast: Contrast = "standard"
    surface: Surface = "glass"
    title_key: str = ""  # 內建主題：i18n 鍵
    title: str = ""  # 使用者主題：直接顯示的名稱
    builtin: bool = True
    # 使用者主題的權杖覆寫（最後才套上，優先於其他所有設定）
    overrides: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)
    source: Path | None = None


# 使用者主題的 `base` 只能選這五個基本款（品牌款帶著自己的權杖覆寫，不是「底」）
BASE_THEMES: dict[str, ThemeSpec] = {
    spec.id: spec
    for spec in (
        ThemeSpec("light", "light", title_key="theme.light"),
        ThemeSpec("dark", "dark", title_key="theme.dark"),
        ThemeSpec(
            "high-contrast-light",
            "light",
            contrast="high",
            surface="flat",
            title_key="theme.high_contrast_light",
        ),
        ThemeSpec(
            "high-contrast-dark",
            "dark",
            contrast="high",
            surface="flat",
            title_key="theme.high_contrast_dark",
        ),
        # 紙本：白底、黑字、細灰線，不用半透明與漸層。印出來、貼進報告都乾淨
        ThemeSpec("paper", "light", surface="flat", title_key="theme.paper"),
    )
}


# 品牌款的順序（主題卡片依這個順序排；預設的 Studio 淺色排第一個）
BRAND_ORDER = (
    "studio-light",
    "studio-dark",
    "clay-light",
    "clay-dark",
    "emerald-light",
    "emerald-dark",
    "mono-dark",
    "orbit-light",
    "orbit-dark",
    "arcade-light",
    "arcade-dark",
)
BRAND_DIR = Path(__file__).parent / "brand_themes"


def load_brand_themes(directory: Path = BRAND_DIR) -> dict[str, ThemeSpec]:
    """讀 brand_themes/*.json。檔案是程式的一部分（不是使用者資料），所以壞了就是程式的錯：
    記一筆日誌並略過那個主題，不讓一個壞檔擋住整個程式啟動。"""
    found: dict[str, ThemeSpec] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            found[data["id"]] = ThemeSpec(
                id=data["id"],
                mode=data["mode"],
                contrast="standard",
                surface=data.get("surface", "flat"),
                title_key=data["title_key"],
                builtin=True,
                overrides=dict(data["tokens"]),
                source=path,
            )
        except (OSError, ValueError, KeyError, TypeError):
            logging.getLogger(__name__).exception("內建主題檔讀不了：%s", path)
    ordered = {theme_id: found[theme_id] for theme_id in BRAND_ORDER if theme_id in found}
    ordered.update({k: v for k, v in found.items() if k not in ordered})
    return ordered


# 完整的內建主題清單：品牌款在前（預設的 Studio 淺色排第一個），基本款在後
BUILTIN_THEMES: dict[str, ThemeSpec] = {**load_brand_themes(), **BASE_THEMES}


def parse_theme(data: Any, *, fallback_id: str, source: Path | None = None) -> ThemeSpec:
    """把讀進來的 JSON 驗證成 ThemeSpec。不合法就丟 ThemeError（白話訊息）。"""
    if not isinstance(data, dict):
        raise ThemeError(lmsg("app.style.themes.01"))
    version = data.get("format_version", THEME_FORMAT_VERSION)
    if not isinstance(version, int) or version > THEME_FORMAT_VERSION:
        raise ThemeError(lmsg("app.style.themes.02"))

    theme_id = data.get("id", fallback_id)
    if not isinstance(theme_id, str) or not _ID_PATTERN.fullmatch(theme_id):
        raise ThemeError(lmsg("app.style.themes.03"))
    if theme_id in BUILTIN_THEMES:
        raise ThemeError(lmsg("app.style.themes.04", theme_id=theme_id))

    base_id = data.get("base", "light")
    base = BASE_THEMES.get(base_id) if isinstance(base_id, str) else None
    if base is None:
        choices = lmsg("app.style.themes.05").join(BASE_THEMES)
        raise ThemeError(lmsg("app.style.themes.06", choices=choices))

    title = data.get("title", theme_id)
    if not isinstance(title, str) or not title.strip():
        raise ThemeError(lmsg("app.style.themes.07"))

    tokens = data.get("tokens", {})
    if not isinstance(tokens, dict):
        raise ThemeError(lmsg("app.style.themes.08"))
    for key, value in tokens.items():
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise ThemeError(lmsg("app.style.themes.09", key=key))

    return ThemeSpec(
        id=theme_id,
        mode=base.mode,
        contrast=base.contrast,
        surface=base.surface,
        title=title.strip(),
        builtin=False,
        overrides=dict(tokens),
        source=source,
    )


def read_theme_file(path: Path) -> ThemeSpec:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ThemeError(lmsg("app.noise_profiles.02", exc=exc)) from exc
    except ValueError as exc:
        raise ThemeError(lmsg("app.style.themes.10", exc=exc)) from exc
    return parse_theme(data, fallback_id=_slug(path.stem), source=path)


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-_")
    return slug[:40] or "theme"


def load_user_themes(directory: Path) -> tuple[dict[str, ThemeSpec], list[str]]:
    """載入資料夾裡所有 *.json 主題。壞掉的檔案跳過並回報警告，不影響其他主題。"""
    themes: dict[str, ThemeSpec] = {}
    warnings: list[str] = []
    if not directory.is_dir():
        return themes, warnings
    for path in sorted(directory.glob("*.json")):
        try:
            spec = read_theme_file(path)
        except ThemeError as exc:
            warnings.append(lmsg("app.style.themes.11", name=path.name, exc=exc))
            continue
        if spec.id in themes:
            warnings.append(lmsg("app.style.themes.12", name=path.name, id=spec.id))
            continue
        themes[spec.id] = spec
    return themes, warnings


def import_theme(source: Path, themes_dir: Path) -> ThemeSpec:
    """驗證並複製一個主題檔到使用者主題資料夾。同 id 已存在就覆蓋（視為更新）。"""
    spec = read_theme_file(source)
    themes_dir.mkdir(parents=True, exist_ok=True)
    target = themes_dir / f"{spec.id}.json"
    shutil.copyfile(source, target)
    return ThemeSpec(**{**spec.__dict__, "source": target})


_COUNTERPART = {
    "light": "dark",
    "dark": "light",
    "high-contrast-light": "high-contrast-dark",
    "high-contrast-dark": "high-contrast-light",
    "paper": "dark",
    # 品牌款：換成同一家的另一個明暗；Mono 只有深色，淺色就回到預設的 Studio 淺色
    "studio-light": "studio-dark",
    "studio-dark": "studio-light",
    "clay-light": "clay-dark",
    "clay-dark": "clay-light",
    "emerald-light": "emerald-dark",
    "emerald-dark": "emerald-light",
    "mono-dark": "studio-light",
    "orbit-light": "orbit-dark",
    "orbit-dark": "orbit-light",
    "arcade-light": "arcade-dark",
    "arcade-dark": "arcade-light",
}


def opposite_theme(theme_id: str, user_themes: dict[str, ThemeSpec]) -> str:
    """「切換淺色／深色」要換成哪個主題：高對比換成另一個高對比，使用者主題換成內建的淺／深。"""
    if theme_id in _COUNTERPART:
        return _COUNTERPART[theme_id]
    spec = user_themes.get(theme_id)
    if spec is not None:
        return "dark" if spec.mode == "light" else "light"
    return "dark"  # 找不到的主題會被當成預設的淺色


# 改過名的內建主題：舊設定檔裡存的舊 id 照樣找得到（目前沒有）
RENAMED_THEMES: dict[str, str] = {}


def resolve_theme(theme_id: str, user_themes: dict[str, ThemeSpec]) -> tuple[ThemeSpec, str | None]:
    """依 id 找主題。找不到（例如主題檔被刪了）就退回預設主題，並回傳一則白話警告。"""
    theme_id = RENAMED_THEMES.get(theme_id, theme_id)
    if theme_id in BUILTIN_THEMES:
        return BUILTIN_THEMES[theme_id], None
    if theme_id in user_themes:
        return user_themes[theme_id], None
    return BUILTIN_THEMES[DEFAULT_THEME], lmsg("app.style.themes.13", theme_id=theme_id)
