"""外觀匯入：使用者檔案的 id 不一定等於檔名；檔案和設定必須一起完成或回復。"""

from __future__ import annotations

import json
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from qcs.app.profile import THEMES, Profile, apply_profile, build_profile
from qcs.app.style import themes
from qcs.app.style.themes import ThemeError, ThemeImportBatch, import_theme, parse_theme
from qcs.gui.dialogs.appearance_draft import AppearanceDraft


def _file(path: Path, **data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(data, ensure_ascii=False, indent=2).replace("\n", "\r\n").encode())
    return path


@pytest.mark.parametrize("blocker", [b'{"id":"unrelated"}', b"{bad", b"\x80not UTF-8"])
def test_conflicting_or_malformed_second_target_blocks_every_write(themed, tmp_path, blocker):
    ctx, engine = themed
    directory = ctx.paths.themes_dir
    first = _file(directory / "one.json", id="one", title="保留")
    second = directory / "two.json"
    second.write_bytes(blocker)
    engine.reload_themes()
    previous = first.read_bytes()
    draft = AppearanceDraft(ctx)
    draft.import_file(_file(tmp_path / "new.json", id="one", title="更新"))
    draft.import_file(_file(tmp_path / "another.json", id="two", title="新增"))
    with pytest.raises(ThemeError, match=r"two\.json"):
        draft.commit()
    assert first.read_bytes() == previous and second.read_bytes() == blocker
    assert engine.user_themes["one"].title == "保留"
    assert "two" not in engine.user_themes


def test_explicit_or_inferred_id_updates_the_existing_alias_in_place(themed, tmp_path):
    ctx, engine = themed
    folder = ctx.paths.themes_dir
    alias = _file(folder / "abc.json", id="sea", title="海", base="dark")
    engine.reload_themes()
    source = _file(tmp_path / "sea.json", title="新海", base="light")
    draft = AppearanceDraft(ctx)
    draft.import_file(source)
    draft.commit()
    assert list(folder.glob("*.json")) == [alias]
    assert json.loads(alias.read_bytes())["id"] == "sea"
    assert engine.user_themes["sea"].title == "新海" and engine.tokens["mode"] == "light"
    assert not engine.warnings
    second = _file(tmp_path / "x.json", id="sea", base="dark")
    assert import_theme(second, folder).source == alias
    assert themes.read_theme_file(alias).mode == "dark"


def test_ambiguous_id_or_reserved_windows_device_is_not_written(tmp_path):
    folder = tmp_path / "themes"
    for name in ("alpha.json", "beta.json"):
        _file(folder / name, id="same", title=name)
    before = {p.name: p.read_bytes() for p in folder.glob("*.json")}
    for tid in ("same", "nul", "com1", "lpt9", "aux"):
        with pytest.raises(ThemeError):
            import_theme(_file(tmp_path / "source.json", id=tid), folder)
    assert {p.name: p.read_bytes() for p in folder.glob("*.json")} == before


def test_profile_skips_collision_and_duplicate_ids_but_can_import_an_independent_theme(ctx):
    folder = ctx.paths.themes_dir
    other = _file(folder / "blue.json", id="sea", title="原始")
    old = other.read_bytes()
    profile = Profile(
        themes={
            "blue.json": '{"id":"blue"}',
            "a.json": '{"id":"same"}',
            "b.json": '{"id":"same"}',
            "ok.json": '{"id":"snow"}',
        }
    )
    report = apply_profile(ctx, profile, {THEMES})
    assert report.applied[THEMES] == 1 and len(report.warnings) == 2
    assert other.read_bytes() == old and not (folder / "same.json").exists()
    assert themes.read_theme_file(folder / "snow.json").id == "snow"


def test_reparse_destination_is_never_read_as_an_original_or_profile_backup(ctx, monkeypatch):
    target = _file(ctx.paths.themes_dir / "sea.json", id="sea")
    lstat = Path.lstat

    def redirected(path):
        if path == target:
            return SimpleNamespace(
                st_mode=stat.S_IFREG, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
            )
        return lstat(path)

    monkeypatch.setattr(Path, "lstat", redirected)
    assert "sea.json" not in build_profile(ctx).themes
    with pytest.raises(ThemeError, match=r"sea\.json"):
        ThemeImportBatch(ctx.paths.themes_dir).add("input.json", '{"id":"sea"}')
    assert themes.load_user_themes(ctx.paths.themes_dir)[0] == {}


def test_disk_change_after_preflight_is_not_overwritten_and_first_file_rolls_back(tmp_path):
    folder = tmp_path / "themes"
    first = _file(folder / "first.json", title="Old")
    second = _file(folder / "second.json", title="Old")
    original = first.read_bytes()
    batch = ThemeImportBatch(folder)
    batch.add(first.name, '{"title":"New"}')
    batch.add(second.name, '{"title":"New"}')
    _file(second, title="Other edit")
    with pytest.raises(ThemeError, match=r"second\.json"), batch.installed():
        pytest.fail("the second file changed on disk")
    assert first.read_bytes() == original and themes.read_theme_file(second).title == "Other edit"


def test_failed_settings_save_restores_exact_files_registry_and_keeps_draft_for_retry(
    themed, tmp_path, monkeypatch
):
    ctx, engine = themed
    folder = ctx.paths.themes_dir
    alias = _file(folder / "old.json", id="sea", title="原始", base="dark")
    engine.reload_themes()
    ctx.settings.set("appearance.theme", "sea")
    settings_path = ctx.paths.settings_file
    old_settings, old_alias = settings_path.read_bytes(), alias.read_bytes()
    draft = AppearanceDraft(ctx)
    draft.import_file(_file(tmp_path / "new.json", id="sea", title="新色", base="light"))
    draft.import_file(_file(tmp_path / "lake.json", title="湖", base="light"))
    draft.set("appearance.font_size", 19)
    events = []
    ctx.settings.committed.connect(events.append)
    with monkeypatch.context() as blocked:
        blocked.setattr(ctx.settings, "path", tmp_path)  # 目的地是目錄，實際取代必須失敗。
        with pytest.raises(OSError):
            draft.commit()
    assert not events and settings_path.read_bytes() == old_settings
    assert alias.read_bytes() == old_alias and not (folder / "lake.json").exists()
    assert engine.user_themes["sea"].title == "原始" and "lake" not in engine.user_themes
    assert ctx.settings.get("appearance.theme") == "sea" and engine.tokens["mode"] == "dark"
    draft.commit()
    assert len(events) == 1 and ctx.settings.get("appearance.theme") == "lake"
    assert engine.user_themes["sea"].title == "新色" and engine.tokens["mode"] == "light"
    assert ctx.settings.get("appearance.font_size") == 19


@pytest.mark.parametrize(
    "key,value",
    [
        ("font.size.base", "14px"),
        ("font.size.lg", "large"),
        ("font.ui", 123),
        ("font.tracking", "wide"),
        ("radius.lg", "16px"),
        ("space.3", float("inf")),
        ("color.error", 123),
        ("notice.info.icon", 123),
        ("chart.ideal.on", 123),
        ("color.error", "tomato"),  # 這個顏色須能參與混色，不能只靠 Qt 認得色名。
        ("color.bg", "not-a-color"),
        ("notice.info.bg", "#f50"),
    ],
)
def test_unrenderable_typed_tokens_are_skipped_at_read_time(tmp_path, key, value):
    _file(tmp_path / "broken.json", tokens={key: value})
    loaded, warnings = themes.load_user_themes(tmp_path)
    assert not loaded and len(warnings) == 1 and key in warnings[0]


def test_valid_named_and_short_colors_stay_available_for_non_blended_slots():
    valid = {
        "font.size.base": "14",
        "font.ui.prefer": "Inter, Arial",
        "font.tracking": -0.1,
        "custom.metric": "large",
        "chart.ideal": "tomato",
        "notice.info.icon": "#f50",
    }
    assert parse_theme({"tokens": valid}, fallback_id="valid").overrides == valid
