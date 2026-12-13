"""同系列的跟隨系統只改實際外觀；測試只送程式內的 Qt 訊號，不改作業系統。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMainWindow

from qcs.app.i18n import Catalog
from qcs.app.style.themes import BUILTIN_THEMES, system_variant, theme_pair
from qcs.app.workspaces import BUILTINS
from qcs.gui import early
from qcs.gui.theme.changes import commit_appearance
from qcs.gui.theme.engine import current_theme
from qcs.gui.theme.system import (
    effective_theme_id,
    is_system_theme,
    resolve_pair_mode,
    system_mode,
    theme_choice_values,
)
from qcs.gui.workspaces import WorkspaceManager

PAIRS = {
    "glass": ("light", "dark"),
    "high_contrast": ("high-contrast-light", "high-contrast-dark"),
    **{
        name: (name + "-light", name + "-dark")
        for name in ("studio", "clay", "emerald", "orbit", "arcade", "tide")
    },
}


def test_only_real_reciprocal_pairs_can_follow_the_system(ctx, monkeypatch) -> None:
    assert {theme_pair(t) for t in BUILTIN_THEMES} == {None, *PAIRS.values()}
    for language in ("zh_TW", "en"):
        catalog = Catalog(language)
        for family in PAIRS:
            assert catalog.has(f"theme.family.{family}")
    for pair in PAIRS.values():
        for theme_id in pair:
            assert theme_pair(theme_id) == pair
            assert system_variant(theme_id, None) == theme_id
    # 匯入的同名結尾不會把單一款變成配對，少了檔案也不能指向不存在的版本。
    monkeypatch.delitem(BUILTIN_THEMES, "clay-dark")
    for single in ("paper", "mono-dark", "cove-light", "cove-dark", "mine-light", "clay-light"):
        assert theme_pair(single) is None
        values = theme_choice_values(ctx, single, follow_system=True)
        assert values == {"appearance.theme": single, "appearance.follow_system": False}
    assert resolve_pair_mode(ctx, "mono-light", "mono-dark") == ctx.settings.get("appearance.theme")


@pytest.mark.parametrize("mode", ["light", "dark", None])
def test_splash_follows_only_confirmed_pairs(mode, paths, monkeypatch) -> None:
    monkeypatch.setattr(early, "system_mode", lambda: mode)
    for light, dark in PAIRS.values():
        for theme_id in (light, dark):
            values = {"appearance.theme": theme_id, "appearance.follow_system": True}
            expected = {"light": light, "dark": dark, None: theme_id}[mode]
            tokens = early.splash_tokens(paths, values)
            assert tokens["mode"] == BUILTIN_THEMES[expected].mode
            if expected not in ("light", "dark", "high-contrast-light", "high-contrast-dark"):
                assert tokens["color.bg"] == BUILTIN_THEMES[expected].overrides["color.bg"]
    # 預設 Studio 淺色可能沒有明確存成 appearance.theme；錯誤型別不能打開跟隨。
    assert early.splash_tokens(paths, {"appearance.follow_system": True})["mode"] == (
        mode or "light"
    )
    assert early.splash_tokens(paths, {"appearance.follow_system": "true"})["mode"] == "light"
    assert early.splash_tokens(paths, {"appearance.mode": "dark"})["mode"] == "dark"


def test_system_choice_is_preview_only_until_one_commit_then_follows_without_writes(
    themed, qapp, monkeypatch
) -> None:
    ctx, engine = themed
    hints = qapp.styleHints()
    native = hints.colorScheme()
    settings = ctx.settings
    settings.set_many({"appearance.radius_mode": "manual", "appearance.radius": 13})
    saved = ctx.paths.settings_file
    before = saved.read_bytes()
    writes, paints, previews = [], [], []
    save = settings.save

    def record_save():
        writes.append(True)
        save()

    monkeypatch.setattr(settings, "save", record_save)
    engine.changed.connect(lambda tokens: paints.append(tokens["mode"]))
    engine.system_scheme_changed.connect(lambda: previews.append(ctx.services["system_theme_mode"]))
    assert not is_system_theme(ctx) and effective_theme_id(ctx) == "studio-light"
    assert system_mode(Qt.ColorScheme.Unknown) is None
    hints.colorSchemeChanged.emit(Qt.ColorScheme.Light)
    previews.clear()
    hints.colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    assert previews == ["dark"] and not paints
    assert resolve_pair_mode(ctx, *PAIRS["tide"]) == "tide-dark"
    edits = theme_choice_values(ctx, "tide-light", follow_system=True)
    assert not writes and saved.read_bytes() == before
    assert current_theme(ctx)[0].id == "studio-light"
    commit_appearance(ctx, edits, set())
    assert is_system_theme(ctx) and current_theme(ctx)[0].id == "tide-dark"
    assert len(writes) == 1 and paints == ["dark"]
    confirmed = saved.read_bytes()
    assert json.loads(confirmed)["values"] == settings.export_values()
    hints.colorSchemeChanged.emit(Qt.ColorScheme.Light)
    hints.colorSchemeChanged.emit(Qt.ColorScheme.Light)
    hints.colorSchemeChanged.emit(Qt.ColorScheme.Unknown)
    assert paints == ["dark", "light"] and previews == ["dark", "light"]
    assert current_theme(ctx)[0].id == "tide-light" and engine.tokens["radius.lg"] == 13
    assert settings.get("appearance.theme") == "tide-dark"
    commit_appearance(ctx, theme_choice_values(ctx, "tide-light", follow_system=True), set())
    assert len(writes) == 1 and saved.read_bytes() == confirmed
    assert hints.colorScheme() == native
    engine.shutdown()
    hints.colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    assert previews == ["dark", "light"]


def test_explicit_commands_leave_system_mode_and_toggle_the_displayed_variant(themed, qapp) -> None:
    ctx, _engine = themed
    emit = qapp.styleHints().colorSchemeChanged.emit
    for command in ("view.toggle_theme", "view.theme_clay_dark"):
        emit(Qt.ColorScheme.Dark)
        ctx.settings.set_many(theme_choice_values(ctx, "clay-dark", follow_system=True))
        emit(Qt.ColorScheme.Light)
        assert effective_theme_id(ctx) == "clay-light"
        assert ctx.run_command(command)
        assert not is_system_theme(ctx) and effective_theme_id(ctx) == "clay-dark"
        emit(Qt.ColorScheme.Dark)
        emit(Qt.ColorScheme.Light)
        assert effective_theme_id(ctx) == "clay-dark"


def test_workspace_overrides_restore_theme_and_mode_together_unless_user_changed_them(
    themed, qapp, qtbot
) -> None:
    ctx, _engine = themed
    window = QMainWindow()
    qtbot.addWidget(window)
    manager = WorkspaceManager(window, ctx, None)
    report = next(w for w in BUILTINS if w.id == "builtin.report")
    qapp.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    ctx.settings.set_many(theme_choice_values(ctx, "studio-light", follow_system=True))
    for overrides in (report.overrides, {"appearance.theme": "orbit-light"}):
        manager._apply_overrides(overrides)
        assert not is_system_theme(ctx) and effective_theme_id(ctx) == overrides["appearance.theme"]
        manager.release_overrides()
        assert is_system_theme(ctx) and effective_theme_id(ctx) == "studio-dark"
    manager._apply_overrides(report.overrides)
    assert ctx.run_command("view.theme_tide_light")
    manager.release_overrides()
    assert not is_system_theme(ctx) and effective_theme_id(ctx) == "tide-light"
    # 只改跟隨模式、沒有換掉工作區的原始主題代號，也算使用者自己選過。
    manager._apply_overrides({"appearance.theme": "orbit-dark"})
    ctx.settings.set_many(theme_choice_values(ctx, "orbit-dark", follow_system=True))
    manager.release_overrides()
    assert is_system_theme(ctx) and effective_theme_id(ctx) == "orbit-dark"


def test_workspace_unsets_implicit_gate_color_and_keeps_explicit_settings(themed, qtbot) -> None:
    ctx, _engine = themed
    window = QMainWindow()
    qtbot.addWidget(window)
    manager = WorkspaceManager(window, ctx, None)
    settings = ctx.settings
    settings.set("appearance.theme", "studio-dark")
    settings.set("appearance.theme", "studio-light")  # 明確寫入與預設同樣的值。
    before = settings.export_values()
    assert settings.get("appearance.gate.multi") == "" and "appearance.gate.multi" not in before
    manager._apply_overrides({"appearance.theme": "paper", "appearance.gate.multi": "#f29826"})
    assert settings.get("appearance.theme") == "paper"
    manager.release_overrides()
    assert settings.export_values() == before
    assert json.loads(ctx.paths.settings_file.read_bytes())["values"] == before
