"""設定視窗背後的搜尋（純邏輯）。"""

from __future__ import annotations

import pytest

from qcs.app.commands import Command
from qcs.app.settings import SettingSpec
from qcs.app.settings_search import choice_label, search, sections, settings_pages, visible_specs


def ids(result) -> set[str]:
    return {s.id for s in result.specs}


def test_searching_shots_finds_the_shots_setting(ctx) -> None:
    assert "sim.shots" in ids(search(ctx, "shots"))


@pytest.mark.parametrize("query", ["complex", "複數"])
def test_find_beginner_amplitudes_in_advanced_settings(ctx, query) -> None:
    assert "ui.beginner_amplitudes" in ids(search(ctx, query, show_advanced=True))


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("shots", "sim.shots"),
        ("取樣", "sim.shots"),
        ("圓角", "appearance.radius"),
        ("radius", "appearance.radius"),
        ("seed", "sim.seed"),
        ("雜訊", "sim.noise_enabled"),
        ("p2", "sim.p2"),
        ("縮放", "appearance.scale"),
        ("布洛赫", "bloch.show_grid"),
    ],
)
def test_common_chinese_and_english_words_find_the_right_setting(ctx, query, expected) -> None:
    assert expected in ids(search(ctx, query, show_advanced=False))


def test_every_visible_setting_can_be_found_by_its_title_id_and_every_tag(ctx) -> None:
    """設定視窗的前提：每一項設定都搜尋得到（標題、id、標籤都要有用）。"""
    for spec in visible_specs(ctx):
        assert spec in search(ctx, ctx.tr(spec.title_key)).specs, spec.id
        assert spec in search(ctx, spec.id).specs, spec.id
        for tag in spec.tags:
            assert spec in search(ctx, tag).specs, (spec.id, tag)


def test_every_setting_has_a_title_and_at_least_one_tag(ctx) -> None:
    for spec in ctx.setting_specs:
        assert ctx.catalog.has(spec.title_key), spec.id
        if not spec.hidden:
            assert spec.tags, f"{spec.id} 沒有標籤，英文同義詞與簡稱搜尋不到"


def test_hidden_settings_never_appear(ctx) -> None:
    assert "style.snippets_enabled" not in ids(search(ctx, "snippet", show_advanced=True))
    assert "style.snippets_enabled" not in ids(search(ctx, "", show_advanced=True))


def test_advanced_settings_are_collapsed_until_asked_or_searched(ctx) -> None:
    advanced = {s.id for s in visible_specs(ctx) if s.advanced}
    assert advanced  # 閘顏色
    collapsed = search(ctx, "")
    assert not (ids(collapsed) & advanced)
    assert collapsed.hidden_advanced == len(advanced)
    assert advanced <= ids(search(ctx, "", show_advanced=True))
    # 直接搜尋時，符合的進階設定一定列出（不然使用者以為沒有這項）
    assert "appearance.gate.pauli" in ids(search(ctx, "閘顏色"))


def test_every_word_must_match_somewhere(ctx) -> None:
    both = ids(search(ctx, "sim shots"))
    assert both == {"sim.shots"}
    assert ids(search(ctx, "shots 完全不存在的詞xyz")) == set()


def test_nothing_matches_gibberish(ctx) -> None:
    result = search(ctx, "qqqzzzxxx")
    assert not result.specs and not result.pages


def test_search_is_case_insensitive(ctx) -> None:
    assert ids(search(ctx, "SHOTS")) == ids(search(ctx, "shots"))


def test_typos_still_find_the_setting_through_the_loose_match(ctx) -> None:
    assert "sim.shots" in ids(search(ctx, "sht"))  # 少打字母


def test_plugin_settings_are_found_by_plugin_id(ctx) -> None:
    ctx.setting_specs.register(
        SettingSpec(
            id="my.plugin.depth",
            type="int",
            default=3,
            title_key="my.depth",
            section="section.general",
            owner="com.example.plugin",
            tags=("depth",),
        )
    )
    ctx.catalog.add({"my.depth": "搜尋深度"})
    assert "my.plugin.depth" in ids(search(ctx, "com.example.plugin"))
    assert "my.plugin.depth" in ids(search(ctx, "搜尋深度"))


def test_pages_come_from_registered_commands_and_match_their_keywords(ctx) -> None:
    ctx.commands.register(
        Command(
            id="settings.keymap",
            title_key="cmd.settings.keymap",
            category="cat.settings",
            handler=lambda c: None,
            keywords=("shortcut", "快捷鍵"),
        )
    )
    assert [p.command.id for p in settings_pages(ctx)] == ["settings.keymap"]
    assert [p.command.id for p in search(ctx, "快捷鍵").pages] == ["settings.keymap"]
    assert [p.command.id for p in search(ctx, "shortcut").pages] == ["settings.keymap"]
    assert search(ctx, "shots").pages == []  # 不相關的搜尋不帶出頁面


def test_pages_that_are_not_registered_are_left_out(ctx) -> None:
    assert settings_pages(ctx) == []  # 沒有 gui 的 ctx：沒有任何頁面命令


def test_sections_keep_registration_order_and_group_by_section(ctx) -> None:
    groups = sections(ctx, visible_specs(ctx))
    titles = [t for t, _ in groups]
    assert len(titles) == len(set(titles))
    assert sum(len(items) for _, items in groups) == len(visible_specs(ctx))


def test_choice_labels_use_the_translation_when_there_is_one(ctx) -> None:
    density = ctx.setting_specs.get("appearance.density")
    assert choice_label(ctx, density, "compact") == "緊湊"
    basis = ctx.setting_specs.get("sim.basis")
    assert choice_label(ctx, basis, "Z") == "Z"  # 沒有翻譯：直接用選項
