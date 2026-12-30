"""設定檔（.qcsprofile）：把「我的設定」整包匯出、匯入（備份、搬到另一台電腦、分享給同學）。

內容（全部是文字，一個 JSON 檔）：設定的值、自訂快捷鍵、使用者工作區、使用者主題、樣式片段、
使用者範本。

**刻意不放的東西**
- 外掛的啟用狀態：匯入別人的設定檔，不能順手啟用會執行程式的外掛（D7：外掛預設停用）。
  設定檔只記錄「來源電腦啟用了哪些外掛」當說明，匯入時不會啟用任何一個。
- 最近開啟的檔案、最近用過的命令、上次關閉時的版面、日誌：只和這台電腦有關。
- IBM Quantum token：只存在 Windows 認證管理員，不寫進任何檔案（架構鐵則 11）。

**匯入的安全**：設定檔可能來自別人，所以每一項都先驗證，壞的只略過它自己；檔名只接受單純的
檔名（不能含路徑、不能是 Windows 的保留名稱）；大小有上限。匯入前會先把目前的設定備份成
data\\backups\\before-import-日期時間.qcsprofile，匯入後覺得不對，可以再匯入那份備份。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from qcs import __version__
from qcs.app.context import AppContext
from qcs.app.settings import write_json, write_text
from qcs.app.style.snippets import SnippetError, kind_of, parse_token_snippet
from qcs.app.style.themes import ThemeError, ThemeImportBatch, is_theme_redirect
from qcs.app.workspaces import slugify as workspace_slug
from qcs.core.messages import lmsg
from qcs.core.templates.user import TemplateFiles, read_template, refresh_user_templates

log = logging.getLogger(__name__)

FORMAT = "qcsprofile"
FORMAT_VERSION = 1
SUFFIX = ".qcsprofile"
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TEXT_BYTES = 1024 * 1024  # 單一主題、片段、範本
MAX_ENTRIES = 500  # 每一類最多幾個

SETTINGS, KEYMAP, WORKSPACES, THEMES, SNIPPETS, TEMPLATES = (
    "settings",
    "keymap",
    "workspaces",
    "themes",
    "snippets",
    "templates",
)
CATEGORIES = (SETTINGS, KEYMAP, WORKSPACES, THEMES, SNIPPETS, TEMPLATES)
# 套用順序：主題要在設定之前（設定裡的 appearance.theme 可能指向剛匯入的主題）
APPLY_ORDER = (THEMES, SNIPPETS, TEMPLATES, WORKSPACES, KEYMAP, SETTINGS)

_BAD_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
             *(f"lpt{i}" for i in range(1, 10))}  # fmt: skip


class ProfileError(ValueError):
    """設定檔讀不了。訊息是白話，直接給使用者看。"""


@dataclass
class Profile:
    format_version: int = FORMAT_VERSION
    app_version: str = ""
    created: str = ""
    settings: dict[str, Any] = field(default_factory=dict)
    keymap: dict[str, list[str]] = field(default_factory=dict)
    workspaces: dict[str, dict[str, Any]] = field(default_factory=dict)  # 名稱 → layout／overrides
    themes: dict[str, str] = field(default_factory=dict)  # 檔名 → 檔案文字
    snippets: dict[str, str] = field(default_factory=dict)
    templates: dict[str, str] = field(default_factory=dict)
    enabled_plugins: list[str] = field(default_factory=list)  # 只當說明，匯入時不會啟用

    def counts(self) -> dict[str, int]:
        return {c: len(getattr(self, c)) for c in CATEGORIES}

    def names(self, category: str) -> list[str]:
        return sorted(getattr(self, category))


@dataclass
class ApplyReport:
    applied: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    backup: Path | None = None
    themes_changed: bool = False
    snippets_changed: bool = False


# ── 匯出 ───────────────────────────────────────────────
def _read_texts(folder: Path, accept, *, themes: bool = False) -> dict[str, str]:
    out: dict[str, str] = {}
    if (themes and is_theme_redirect(folder)) or not folder.is_dir():
        return out
    for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if (themes and is_theme_redirect(path)) or not path.is_file() or not accept(path.name):
            continue
        try:
            out[path.name] = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("匯出設定檔時略過 %s：%s", path, exc)
    return out


def build_profile(ctx: AppContext) -> Profile:
    """把目前的設定整理成一份設定檔（不寫檔）。"""
    paths = ctx.paths
    workspaces = {
        w.name: {"layout": w.layout, "overrides": w.overrides}
        for w in ctx.workspaces.list_user()[0]
    }
    plugins = ctx.plugins
    enabled = sorted(pid for pid in (plugins.plugins if plugins else {}) if plugins.is_enabled(pid))
    return Profile(
        app_version=__version__,
        created=datetime.now().astimezone().isoformat(timespec="seconds"),
        settings=ctx.settings.export_values(),
        keymap={k: list(v) for k, v in ctx.keymap.overrides.items()},
        workspaces=workspaces,
        themes=_read_texts(paths.themes_dir, lambda n: n.lower().endswith(".json"), themes=True),
        snippets=_read_texts(paths.snippets_dir, lambda n: kind_of(n) is not None),
        templates=_read_texts(paths.templates_dir, lambda n: n.lower().endswith(".qcs.json")),
        enabled_plugins=enabled,
    )


def to_json(profile: Profile) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "format_version": profile.format_version,
        "app_version": profile.app_version,
        "created": profile.created,
        "enabled_plugins": profile.enabled_plugins,
        **{c: getattr(profile, c) for c in CATEGORIES},
    }


def save_profile(path: Path, profile: Profile) -> Path:
    if path.suffix.lower() != SUFFIX:
        path = path.with_name(path.name + SUFFIX)
    write_json(path, to_json(profile))
    return path


# ── 匯入：讀檔與驗證 ───────────────────────────────────
def check_filename(name: object, accept, what: str) -> str:
    """設定檔裡的檔名要寫到資料夾裡，所以只接受單純的檔名（擋掉 ..\\、C:\\、保留名稱…）。"""
    if (
        not isinstance(name, str)
        or not name
        or len(name) > 120
        or _BAD_FILENAME.search(name)
        or name != name.strip()
        or name.endswith(".")
        or name.startswith(".")
        or ".." in name
        or Path(name).name != name
        or name.split(".")[0].lower() in _RESERVED
        or not accept(name)
    ):
        raise ProfileError(lmsg("app.profile.01", what=what, v=str(name)[:60]))
    return name


def _texts(raw: Any, category: str, label: str, accept) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ProfileError(lmsg("app.profile.02", label=label))
    if len(raw) > MAX_ENTRIES:
        raise ProfileError(lmsg("app.profile.03", label=label, MAX_ENTRIES=MAX_ENTRIES))
    out: dict[str, str] = {}
    for name, text in raw.items():
        check_filename(name, accept, label)
        if not isinstance(text, str):
            raise ProfileError(lmsg("app.profile.04", label=label, name=name))
        if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
            raise ProfileError(lmsg("app.profile.05", label=label, name=name))
        out[name] = text
    return out


def parse_profile(data: Any) -> Profile:
    """驗證讀進來的 JSON。不合法就丟 ProfileError（白話訊息）。"""
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ProfileError(lmsg("app.profile.06"))
    version = data.get("format_version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ProfileError(lmsg("app.profile.07"))
    if version > FORMAT_VERSION:
        raise ProfileError(lmsg("app.profile.08"))

    settings = data.get("settings", {})
    if not isinstance(settings, dict) or not all(isinstance(k, str) for k in settings):
        raise ProfileError(lmsg("app.profile.09"))
    keymap = data.get("keymap", {})
    if not isinstance(keymap, dict) or not all(
        isinstance(k, str) and isinstance(v, list) and all(isinstance(x, str) for x in v)
        for k, v in keymap.items()
    ):
        raise ProfileError(lmsg("app.profile.10"))
    raw_workspaces = data.get("workspaces", {})
    if not isinstance(raw_workspaces, dict) or len(raw_workspaces) > MAX_ENTRIES:
        raise ProfileError(lmsg("app.profile.11"))
    workspaces: dict[str, dict[str, Any]] = {}
    for name, entry in raw_workspaces.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("layout"), dict):
            raise ProfileError(lmsg("app.profile.12", v=str(name)[:40]))
        overrides = entry.get("overrides", {})
        if not isinstance(overrides, dict):
            raise ProfileError(lmsg("app.profile.13", v=str(name)[:40]))
        workspaces[str(name)] = {"layout": entry["layout"], "overrides": overrides}
    plugins = data.get("enabled_plugins", [])
    return Profile(
        format_version=version,
        app_version=str(data.get("app_version", ""))[:40],
        created=str(data.get("created", ""))[:40],
        settings=settings,
        keymap=keymap,
        workspaces=workspaces,
        themes=_texts(
            data.get("themes", {}),
            THEMES,
            lmsg("app.profile.14"),
            lambda n: n.lower().endswith(".json"),
        ),
        snippets=_texts(
            data.get("snippets", {}),
            SNIPPETS,
            lmsg("app.profile.15"),
            lambda n: kind_of(n) is not None,
        ),
        templates=_texts(
            data.get("templates", {}),
            TEMPLATES,
            lmsg("app.profile.16"),
            lambda n: n.lower().endswith(".qcs.json"),
        ),
        enabled_plugins=[str(p)[:120] for p in plugins[:MAX_ENTRIES]]
        if isinstance(plugins, list)
        else [],
    )


def load_profile(path: Path) -> Profile:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise ProfileError(lmsg("app.noise_profiles.02", exc=exc)) from exc
    if size > MAX_FILE_BYTES:
        raise ProfileError(lmsg("app.profile.17"))
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise ProfileError(lmsg("app.profile.18")) from exc
    except ValueError as exc:
        raise ProfileError(lmsg("app.profile.19", exc=exc)) from exc
    return parse_profile(data)


# ── 匯入：套用 ─────────────────────────────────────────
def backup_dir(ctx: AppContext) -> Path:
    return ctx.paths.data / "backups"


def write_backup(ctx: AppContext) -> Path:
    """匯入前先把目前的設定存成一份，匯入後不滿意可以匯入它回到原本。"""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = backup_dir(ctx)
    target = folder / f"before-import-{stamp}{SUFFIX}"
    n = 2
    while target.exists():
        target = folder / f"before-import-{stamp}-{n}{SUFFIX}"
        n += 1
    return save_profile(target, build_profile(ctx))


def _apply_themes(ctx: AppContext, profile: Profile, report: ApplyReport) -> int:
    if not profile.themes:
        return 0
    try:
        batch = ThemeImportBatch(ctx.paths.themes_dir)
        for name, text in profile.themes.items():
            try:
                check_filename(name, lambda n: n.lower().endswith(".json"), lmsg("app.profile.14"))
                batch.add(name, text)
            except ValueError as exc:
                report.warnings.append(lmsg("app.profile.20", name=name, exc=exc))
        with batch.installed():
            report.themes_changed = bool(batch)
            return len(batch)
    except ThemeError as exc:
        report.warnings.append(str(exc))
        return 0


def _apply_snippets(ctx: AppContext, profile: Profile, report: ApplyReport) -> int:
    count = 0
    for name, text in profile.snippets.items():
        try:  # 就算不是從檔案讀進來的（程式自己組的 Profile），寫檔之前也再檢查一次檔名
            check_filename(name, lambda n: kind_of(n) is not None, lmsg("app.profile.15"))
        except ProfileError as exc:
            report.warnings.append(str(exc))
            continue
        if kind_of(name) == "tokens":
            try:
                parse_token_snippet(text)
            except SnippetError as exc:
                report.warnings.append(lmsg("app.profile.21", name=name, exc=exc))
                continue
        write_text(ctx.paths.snippets_dir / name, text)
        count += 1
    report.snippets_changed = count > 0
    return count


def _apply_templates(ctx: AppContext, profile: Profile, report: ApplyReport) -> int:
    count = 0
    if not profile.templates:
        return 0
    files = TemplateFiles(ctx.paths.templates_dir)
    for name, text in profile.templates.items():
        try:
            check_filename(name, lambda n: n.lower().endswith(".qcs.json"), lmsg("app.profile.16"))
            template = read_template(text)
            path = files.target(template.title_literal, filename=name)
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ) as exc:  # ProfileError 也是 ValueError
            report.warnings.append(lmsg("app.profile.22", name=name, exc=exc))
            continue
        write_text(path, text)
        files.remember(path, template.title_literal)
        count += 1
    if count:
        report.warnings += refresh_user_templates(ctx.paths.templates_dir)
    return count


def _apply_workspaces(ctx: AppContext, profile: Profile, report: ApplyReport) -> int:
    count = 0
    for name, entry in profile.workspaces.items():
        try:
            workspace_slug(name)
            ctx.workspaces.save(name, entry["layout"], entry["overrides"])
        except ValueError as exc:
            report.warnings.append(lmsg("app.profile.23", name=name, exc=exc))
            continue
        count += 1
    return count


def apply_profile(
    ctx: AppContext, profile: Profile, categories: set[str] | None = None, *, backup: bool = True
) -> ApplyReport:
    """把設定檔的內容套用到目前的設定。

    設定與快捷鍵是「取代」（沒列出的回到預設）；工作區、主題、片段、範本是「加進來」，
    同名的覆蓋，其他原本就有的不動。外掛的啟用狀態完全不碰。
    """
    wanted = set(CATEGORIES) if categories is None else set(categories)
    report = ApplyReport()
    if backup:
        report.backup = write_backup(ctx)
    for category in APPLY_ORDER:
        if category not in wanted:
            continue
        if category == THEMES:
            report.applied[category] = _apply_themes(ctx, profile, report)
        elif category == SNIPPETS:
            report.applied[category] = _apply_snippets(ctx, profile, report)
        elif category == TEMPLATES:
            report.applied[category] = _apply_templates(ctx, profile, report)
        elif category == WORKSPACES:
            report.applied[category] = _apply_workspaces(ctx, profile, report)
        elif category == KEYMAP:
            ctx.keymap.replace(profile.keymap)
            report.applied[category] = len(profile.keymap)
        elif category == SETTINGS:
            report.warnings += ctx.settings.replace_values(profile.settings)
            ctx.settings.adopt_unknown()
            ctx.settings.save()
            # 不認識的設定（例如未啟用外掛或舊版／手改鍵名）明確列出略過，且不計入成功套用數
            unknown_keys = sorted(ctx.settings._unknown)
            for key in unknown_keys:
                report.skipped.append(lmsg("app.profile.24", key=key))
            report.applied[category] = len(ctx.settings._values)
    for warning in report.warnings:
        log.warning("匯入設定檔：%s", warning)
    return report
