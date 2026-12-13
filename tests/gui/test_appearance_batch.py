"""外觀設定的確認批次與真實樣式引擎共用正式接線。"""

from __future__ import annotations

import json

import pytest

from qcs.gui.theme.changes import commit_appearance

pytestmark = pytest.mark.gui


def test_commit_appearance_saves_and_applies_once(themed, monkeypatch) -> None:
    ctx, engine = themed
    ctx.settings.set("appearance.accent", "#d97757")
    calls = []
    save, apply = ctx.settings.save, engine.apply

    def save_once():
        calls.append("save")
        return save()

    def apply_once():
        calls.append("apply")
        return apply()

    monkeypatch.setattr(ctx.settings, "save", save_once)
    monkeypatch.setattr(engine, "apply", apply_once)
    edits = {"appearance.theme": "clay-dark", "appearance.font_size": 17}
    commit_appearance(ctx, edits, {"appearance.accent"})
    assert calls == ["save", "apply"]
    disk = json.loads(ctx.settings.path.read_text(encoding="utf-8"))["values"]
    assert {key: disk[key] for key in edits} == edits
    assert "appearance.accent" not in disk
    assert engine.tokens["mode"] == "dark"
    assert engine.tokens["font.size.base"] == 17
    assert calls == ["save", "apply"]


def test_reload_same_theme_applies_without_a_settings_write(themed, monkeypatch) -> None:
    ctx, engine = themed
    events = []
    monkeypatch.setattr(engine, "reload_themes", lambda: events.append("reload"))
    monkeypatch.setattr(engine, "apply", lambda: events.append("apply"))
    monkeypatch.setattr(ctx.settings, "save", lambda: events.append("save"))
    commit_appearance(
        ctx, {"appearance.theme": ctx.settings.get("appearance.theme")}, set(), reload_theme=True
    )
    assert events == ["reload", "apply"]


def test_failed_appearance_commit_keeps_original_settings_and_style(themed, monkeypatch) -> None:
    ctx, engine = themed
    ctx.settings.set("appearance.accent", "#d97757")
    original_disk = ctx.settings.path.read_bytes()
    original_token = engine.tokens["color.bg"]
    original_font_size = ctx.settings.get("appearance.font_size")
    events = []
    ctx.settings.committed.connect(lambda keys: events.append(("batch", keys)))
    ctx.settings.changed.connect(lambda key: events.append(("key", key)))
    save = ctx.settings.save

    def fail_save():
        raise PermissionError("settings file locked")

    monkeypatch.setattr(ctx.settings, "save", fail_save)
    edits = {"appearance.theme": "clay-dark", "appearance.font_size": 17}
    with pytest.raises(PermissionError, match="settings file locked"):
        commit_appearance(ctx, edits, {"appearance.accent"})
    assert ctx.settings.get("appearance.theme") == "studio-light"
    assert ctx.settings.get("appearance.font_size") == original_font_size
    assert ctx.settings.get("appearance.accent") == "#d97757"
    assert ctx.settings.path.read_bytes() == original_disk
    assert engine.tokens["color.bg"] == original_token
    assert events == []

    monkeypatch.setattr(ctx.settings, "save", save)
    commit_appearance(ctx, edits, {"appearance.accent"})
    assert engine.tokens["mode"] == "dark"
    assert len([ev for ev in events if ev[0] == "batch"]) == 1


def test_real_settings_replace_failure_leaves_no_partial_settings(themed, tmp_path) -> None:
    ctx, engine = themed
    existing = tmp_path / "blocked.json"
    existing.mkdir()
    original_path = ctx.settings.path
    original_style = engine.tokens["mode"]
    ctx.settings.path = existing
    with pytest.raises(OSError):
        commit_appearance(ctx, {"appearance.theme": "clay-dark"}, set())
    assert ctx.settings.get("appearance.theme") == "studio-light"
    assert engine.tokens["mode"] == original_style
    assert existing.is_dir()
    assert list(tmp_path.glob("blocked.json*.tmp")) == []

    ctx.settings.path = original_path
    commit_appearance(ctx, {"appearance.theme": "clay-dark"}, set())
    assert engine.tokens["mode"] == "dark"
