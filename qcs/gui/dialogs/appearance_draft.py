"""外觀視窗的局部草稿。只有按下「確認」才會動到使用中的設定與主題資料夾。"""

from __future__ import annotations

import shutil
from copy import copy
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTemporaryDir

from qcs.app.context import AppContext
from qcs.app.settings import Settings
from qcs.app.style.themes import (
    DEFAULT_THEME,
    ThemeImportBatch,
    ThemeSpec,
    read_theme_file,
    theme_pair,
)
from qcs.gui.theme.changes import commit_appearance
from qcs.gui.theme.engine import tokens_from_settings
from qcs.gui.theme.system import (
    effective_theme_id,
    is_system_theme,
    resolve_pair_mode,
    theme_choice_values,
)

THEME_KEYS = {"appearance.theme", "appearance.follow_system"}


class AppearanceDraft(Settings):
    """只記錄實際編輯的欄位，其餘一律讀取最新值，不用舊快照蓋掉其他視窗的編輯。"""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(None, ctx.settings.specs)
        self.ctx = ctx
        # 權杖產生器沿用實際字型和服務，但只會讀取本視窗的設定覆層。
        self.preview = copy(ctx)
        self.preview.settings = self
        self.edits: dict[str, Any] = {}
        self.resets: set[str] = set()
        self.imports: dict[str, tuple[QTemporaryDir, ThemeSpec]] = {}
        self.choice: tuple[str, bool] | None = None

    def get(self, key: str) -> Any:
        if key in self.edits:
            return self.edits[key]
        if key in self.resets:
            return self.specs.get(key).default
        return self.ctx.settings.get(key)

    def set(self, key: str, value: Any) -> None:
        self.validate(key, value)
        self.resets.discard(key)
        if value == self.ctx.settings.get(key):
            self.edits.pop(key, None)
        else:
            self.edits[key] = value

    def reset(self, key: str) -> None:
        self.edits.pop(key, None)
        self.resets.add(key)

    def clear(self) -> None:
        self.choice = None
        self.edits.clear()
        self.resets.clear()
        self.imports.clear()

    def reset_all(self) -> None:
        self.clear()
        self.resets.update(s.id for s in self.specs if s.id.startswith("appearance."))

    def pick(self, theme_id: str, follow: bool = False) -> None:
        self.resets.difference_update(THEME_KEYS)
        active = (effective_theme_id(self.ctx), is_system_theme(self.ctx))
        self.choice = None if (theme_id, follow) == active else (theme_id, follow)

    def selected(self) -> tuple[str, bool]:
        if self.choice is None:
            if "appearance.theme" in self.resets:
                return DEFAULT_THEME, False
            return effective_theme_id(self.ctx), is_system_theme(self.ctx)
        theme_id, follow = self.choice
        pair = theme_pair(theme_id) if follow else None
        return (resolve_pair_mode(self.ctx, *pair), True) if pair else (theme_id, False)

    def import_file(self, path: Path) -> ThemeSpec:
        # 每次匯入各留一份驗證過的快照，允許連續匯入；同 id 以最後一次為準。
        folder = QTemporaryDir()
        if not folder.isValid():
            raise OSError(folder.errorString())
        source = Path(folder.path()) / path.name
        shutil.copyfile(path, source)
        spec = read_theme_file(source)
        tokens_from_settings(self.preview, spec)
        self.imports[spec.id] = (folder, spec)
        self.pick(spec.id)
        return spec

    def commit(self) -> None:
        values = self.edits.copy()
        if self.choice is not None:
            theme_id, follow = self.selected()
            values.update(theme_choice_values(self.ctx, theme_id, follow_system=follow))
        for key, value in values.items():
            self.validate(key, value)

        if not self.imports:
            commit_appearance(self.ctx, values, self.resets)
            return
        # 先檢查所有目的檔；設定檔也寫成功後，才算完成整批匯入。
        batch = ThemeImportBatch(self.ctx.paths.themes_dir)
        for theme_id, (_folder, spec) in self.imports.items():
            assert spec.source is not None
            batch.add_file(spec.source, expected_id=theme_id)
        try:
            with batch.installed():
                commit_appearance(self.ctx, values, self.resets, reload_theme=True)
        except (OSError, ValueError):
            # commit_appearance 會先刷新清單；檔案還原後也要把登錄表還原，保留草稿供重試。
            if engine := self.ctx.services.get("theme"):
                engine.reload_themes()
            raise
