"""主題：內建二十五個（五個基本款＋二十個風格款），加上使用者匯入的 `themes/*.json`。純資料與驗證，不需要 Qt。

一個主題由三件事決定：明暗（mode）、對比等級（contrast）、面板質感（surface）。
基本款（也是使用者主題的 `base` 可以選的）：

| id                  | 明暗 | 對比   | 質感           |
| ------------------- | ---- | ------ | -------------- |
| light               | 淺色 | 標準   | 玻璃（半透明） |
| dark                | 深色 | 標準   | 玻璃（半透明） |
| high-contrast-light | 淺色 | 高     | 平面（不透明） |
| high-contrast-dark  | 深色 | 高     | 平面（不透明） |
| paper               | 淺色 | 標準   | 平面（不透明） |

風格款（`brand_themes/*.json`，由 tools/make_themes.py 產生並驗證對比度）：
studio-light（**預設**）、studio-dark、clay-light、clay-dark、emerald-light、emerald-dark、mono-dark、
orbit-light、orbit-dark、arcade-light、arcade-dark、
aurum-dark、sable-dark、rosso-dark、apex-dark、cove-light、folio-light、halo-light、tide-light、tide-dark（Harness）。
都是平面質感，帶一組權杖覆寫（顏色、圓角尺度、字型與字距）。

使用者主題是一個 JSON：選一個基本款當 `base`，再覆寫幾個權杖（例如閘的顏色）。
強調色、字型、圓角、密度仍由使用者的外觀設定決定，主題只負責「底」。
"""

from __future__ import annotations

import json
import logging
import math
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import Any, Literal

from qcs.app.settings import write_text
from qcs.core.messages import lmsg

Mode = Literal["light", "dark"]
Contrast = Literal["standard", "high"]
Surface = Literal["glass", "flat"]

THEME_FORMAT_VERSION = 1
DEFAULT_THEME = "studio-light"
DEFAULT_ACCENT = "#0066cc"
ACCENT_TOKENS = (
    "color.accent",
    "color.on-accent",
    "color.accent-text",
    "color.accent-container",
    "color.on-accent-container",
    "color.focus-ring",
    "color.accent-pressed",
)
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


def resolve_accent(spec: ThemeSpec, accent: str, mode: str) -> tuple[str, dict[str, Any], bool]:
    """啟動畫面與主視窗共用的基底色、主題覆寫及手動配色判斷。"""
    if mode == "theme":
        accent = DEFAULT_ACCENT
    custom = spec.builtin and (mode == "manual" or accent != DEFAULT_ACCENT)
    overrides = dict(spec.overrides)
    if custom:
        for key in ACCENT_TOKENS:
            overrides.pop(key, None)
    return accent, overrides, custom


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
    "aurum-dark",
    "sable-dark",
    "rosso-dark",
    "apex-dark",
    "cove-light",
    "folio-light",
    "halo-light",
    "tide-light",
    "tide-dark",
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


@cache
def _default_tokens() -> dict[str, Any]:
    from qcs.app.style.tokens import build_tokens

    return build_tokens()


def is_color_token(key: str) -> bool:
    """只檢查已知色彩權杖。自訂的字串權杖可以有自己的語法。"""
    default = _default_tokens().get(key)
    return key == "color.phase0" or (
        isinstance(default, str) and default.startswith(("#", "rgba("))
    )


def check_token_type(key: str, value: Any) -> None:
    """已知字型、顏色與尺寸須能直接交給 Qt；保留自訂鍵、合法數字字串和字型候選清單。"""
    default = _default_tokens().get(key)
    if isinstance(default, str) and not isinstance(value, str):
        if key.startswith("font."):
            raise ThemeError(lmsg("app.style.themes.font", key=key))
        if is_color_token(key):
            raise ThemeError(lmsg("app.style.themes.color", key=key))
    if isinstance(default, (float, int)):
        try:
            number = int(value) if isinstance(default, int) else float(value)
            if not math.isfinite(number) or not -(2**31) <= number < 2**31:
                raise ValueError
            if key.startswith("font.size.") and number <= 0:
                raise ValueError
        except (ValueError, OverflowError) as exc:
            raise ThemeError(lmsg("app.style.themes.metric", key=key)) from exc


def check_derived_colors(base: ThemeSpec, tokens: dict[str, Any]) -> None:
    """Qt 能用色名和短色碼，但部分顏色還要參與混色；只試算不能直接判定的色碼。"""
    unusual = [
        key
        for key, value in tokens.items()
        if isinstance(value, str)
        and str(_default_tokens().get(key, "")).startswith(("#", "rgba("))
        and not re.fullmatch(r"#[0-9a-fA-F]{6}", value)
    ]
    if not unusual:
        return
    from qcs.app.style.tokens import build_tokens

    try:
        build_tokens(mode=base.mode, contrast=base.contrast, surface=base.surface, overrides=tokens)
    except (ValueError, OverflowError, IndexError) as exc:
        keys = lmsg("app.style.themes.05").join(unusual)
        raise ThemeError(lmsg("app.style.themes.color", key=keys)) from exc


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
        check_token_type(key, value)
    check_derived_colors(base, tokens)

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
    if is_theme_redirect(path.parent) or is_theme_redirect(path):
        raise ThemeError(lmsg("app.style.themes.redirect", name=path.name))
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # 記事本存的檔可能帶 BOM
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
    if is_theme_redirect(directory):
        return themes, [lmsg("app.style.themes.redirect", name=directory.name)]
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


def is_theme_redirect(path: Path) -> bool:
    """備份與替換前檢查檔案本身；Windows 接合點等 reparse point 也不能跟進去。"""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True  # 無法確認檔案身分，不能備份或取代。
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _existing_text(path: Path) -> str | None:
    if is_theme_redirect(path.parent) or is_theme_redirect(path):
        raise ThemeError(lmsg("app.style.themes.redirect", name=path.name))
    try:
        # 不做 universal newlines 轉換，回復時才能保留原始的 CRLF。
        return path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None
    except UnicodeDecodeError as exc:
        raise ThemeError(lmsg("app.style.themes.occupied", name=path.name)) from exc


class ThemeImportBatch:
    """先依實際 id 核對整批目的檔，最後一起寫入；外層設定存檔失敗也能回復。"""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._owners: dict[str, list[Path]] = {}
        self._pending: dict[str, tuple[Path, str | None, str]] = {}
        self._seen: set[str] = set()
        if is_theme_redirect(directory):
            raise ThemeError(lmsg("app.style.themes.redirect", name=directory.name))
        for path in directory.glob("*.json"):
            try:
                owner = read_theme_file(path).id
            except ThemeError:
                continue  # 不合法不代表可覆寫；下方仍會檢查目的檔是否已存在。
            self._owners.setdefault(owner, []).append(path)

    def __len__(self) -> int:
        return len(self._pending)

    def add_file(self, source: Path, *, expected_id: str | None = None) -> ThemeSpec:
        try:
            text = source.read_bytes().decode("utf-8")
        except OSError as exc:
            raise ThemeError(lmsg("app.noise_profiles.02", exc=exc)) from exc
        except UnicodeDecodeError as exc:
            raise ThemeError(lmsg("app.style.themes.10", exc=exc)) from exc
        return self.add(source.name, text, expected_id=expected_id)

    def add(self, name: str, text: str, *, expected_id: str | None = None) -> ThemeSpec:
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise ThemeError(lmsg("app.style.themes.10", exc=exc)) from exc
        spec = parse_theme(data, fallback_id=_slug(Path(name).stem))
        tid = spec.id
        if expected_id is not None and expected_id != tid:
            raise ThemeError(lmsg("app.style.themes.changed", name=name))
        if re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", tid):
            raise ThemeError(lmsg("app.style.themes.reserved", theme_id=tid))
        owners = self._owners.get(tid, [])
        if len(owners) > 1 or tid in self._seen:
            self._pending.pop(tid, None)  # 設定檔可能重複指定同一 id；不要任選一份。
            raise ThemeError(lmsg("app.style.themes.ambiguous", theme_id=tid))
        self._seen.add(tid)
        canonical = self.directory / f"{tid}.json"
        target = owners[0] if owners else canonical
        if is_theme_redirect(canonical):
            raise ThemeError(lmsg("app.style.themes.redirect", name=canonical.name))
        if canonical != target and canonical.exists():
            raise ThemeError(lmsg("app.style.themes.occupied", name=canonical.name))
        original = _existing_text(target)
        if original is not None:
            if not owners:
                raise ThemeError(lmsg("app.style.themes.occupied", name=target.name))
            # 別名檔在掃描後若已換成別的主題，不可依舊的索引覆寫。
            if parse_theme(json.loads(original), fallback_id=_slug(target.stem)).id != tid:
                raise ThemeError(lmsg("app.style.themes.changed", name=target.name))
        elif owners:
            raise ThemeError(lmsg("app.style.themes.changed", name=target.name))
        if "id" not in data and _slug(target.stem) != tid:
            # 舊檔名稱不同且新檔省略 id：明寫 id 才不會在下次啟動時改名。
            text = json.dumps({"id": tid, **data}, ensure_ascii=False, indent=2)
        self._pending[tid] = (target, original, text)
        return replace(spec, source=target)

    @contextmanager
    def installed(self) -> Iterator[None]:
        written: list[tuple[Path, str | None, str]] = []
        try:
            for target, old, new in self._pending.values():
                if _existing_text(target) != old:
                    raise ThemeError(lmsg("app.style.themes.changed", name=target.name))
                if old != new:
                    write_text(target, new)
                    written.append((target, old, new))
            yield
        except BaseException as exc:
            failures = []
            for target, old, new in reversed(written):
                try:
                    if _existing_text(target) != new:
                        raise ThemeError(lmsg("app.style.themes.changed", name=target.name))
                    if old is None:
                        target.unlink()
                    else:
                        write_text(target, old)
                except (OSError, ValueError) as error:
                    failures.append(f"{target.name}: {error}")
            if failures:
                raise ThemeError(
                    lmsg("app.style.themes.rollback", reason=str(exc), errors="; ".join(failures))
                ) from exc
            raise


def import_theme(source: Path, themes_dir: Path) -> ThemeSpec:
    """更新實際擁有該 id 的主題檔，不能覆寫同名的其他主題。"""
    batch = ThemeImportBatch(themes_dir)
    spec = batch.add_file(source)
    with batch.installed():
        return spec


_COUNTERPART = {
    "light": "dark",
    "dark": "light",
    "high-contrast-light": "high-contrast-dark",
    "high-contrast-dark": "high-contrast-light",
    "paper": "dark",
    # 成對的風格款換成同一款的另一個明暗。
    "studio-light": "studio-dark",
    "studio-dark": "studio-light",
    "clay-light": "clay-dark",
    "clay-dark": "clay-light",
    "emerald-light": "emerald-dark",
    "emerald-dark": "emerald-light",
    "orbit-light": "orbit-dark",
    "orbit-dark": "orbit-light",
    "arcade-light": "arcade-dark",
    "arcade-dark": "arcade-light",
    "tide-light": "tide-dark",
    "tide-dark": "tide-light",
}


def theme_pair(theme_id: str) -> tuple[str, str] | None:
    """只接受實際存在、雙向對應的內建淺深色。紙本→深色只是捷徑的退路。"""
    other_id = _COUNTERPART.get(theme_id)
    if not other_id or _COUNTERPART.get(other_id) != theme_id:
        return None
    spec, other = BUILTIN_THEMES.get(theme_id), BUILTIN_THEMES.get(other_id)
    if spec is None or other is None or {spec.mode, other.mode} != {"light", "dark"}:
        return None
    return (theme_id, other_id) if spec.mode == "light" else (other_id, theme_id)


def system_variant(theme_id: str, mode: Mode | None) -> str:
    """只有已配對的主題可跟隨系統；讀不到明暗時沿用儲存的版本。"""
    pair = theme_pair(theme_id)
    if not pair or mode not in ("light", "dark"):
        return theme_id
    return pair[0] if mode == "light" else pair[1]


def opposite_theme(theme_id: str, user_themes: dict[str, ThemeSpec]) -> str:
    """「切換淺色／深色」要換成哪個主題：高對比換成另一個高對比，使用者主題換成內建的淺／深。"""
    if theme_id in _COUNTERPART:
        return _COUNTERPART[theme_id]
    if theme_id in BUILTIN_THEMES:  # 單一明暗的風格款（含 Mono）切換到另一種明暗的 Studio
        return "studio-dark" if BUILTIN_THEMES[theme_id].mode == "light" else "studio-light"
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
