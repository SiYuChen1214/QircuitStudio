"""互動狀態的權杖（P2 第 1 批）：按下的底色（glass.pressed）與主要按鈕按下的強調色
（color.accent-pressed）都是推出來的，要跟著主題、片段與使用者的強調色走，而且看得出來、讀得到字。"""

from __future__ import annotations

import random

import pytest

from qcs.app.style.contrast import (
    DARK_DISABLED_MIN,
    HIGH_NON_TEXT_MIN,
    HIGH_TEXT_MIN,
    NON_TEXT_MIN,
    TEXT_MIN,
    contrast_ratio,
)
from qcs.app.style.themes import BUILTIN_THEMES
from qcs.app.style.tokens import build_tokens, disabled_text_backgrounds, solid_color

THEME_IDS = list(BUILTIN_THEMES)
VISIBLE = 1.05  # 兩個底色的對比至少要這麼多，按下去那一下才看得出來


def theme_tokens(theme_id: str) -> dict:
    """主題實際用的權杖（基本款推出來的，再蓋上主題的覆寫；和 tokens_from_settings 同樣的順序）。"""
    spec = BUILTIN_THEMES[theme_id]
    return build_tokens(
        spec.mode, contrast=spec.contrast, surface=spec.surface, overrides=dict(spec.overrides)
    )


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_pressed_fill_is_a_visible_step_past_hover_and_text_on_it_stays_readable(
    theme_id: str,
) -> None:
    t = theme_tokens(theme_id)
    hover, pressed = t["glass.hover"], t["glass.pressed"]
    assert pressed != hover
    if not pressed.startswith("#"):
        # 液態玻璃主題的玻璃是半透明的 rgba：只能確認有自己的一層，不能直接算對比
        assert pressed.startswith("rgba(")
        return
    minimum = HIGH_TEXT_MIN if BUILTIN_THEMES[theme_id].contrast == "high" else TEXT_MIN
    assert contrast_ratio(t["color.text"], pressed) >= minimum
    assert contrast_ratio(hover, pressed) >= VISIBLE


def test_pressed_fill_follows_hover_but_an_explicit_value_wins() -> None:
    base = build_tokens("light", surface="flat")
    moved = build_tokens("light", surface="flat", overrides={"glass.hover": "#d0e0f0"})
    assert moved["glass.pressed"] != base["glass.pressed"]  # 片段改了滑過的底色，按下跟著變
    fixed = build_tokens("light", surface="flat", overrides={"glass.pressed": "#123456"})
    assert fixed["glass.pressed"] == "#123456"


ACCENTS = [
    "#0066cc",
    "#ff0000",
    "#ffff00",
    "#00ff00",
    "#808080",
    "#000000",
    "#ffffff",
    *(f"#{n:06x}" for n in random.Random(3).sample(range(0x1000000), 40)),
]


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("accent", ACCENTS)
def test_pressed_accent_is_visibly_different_and_keeps_the_text_readable(
    mode: str, accent: str
) -> None:
    """純白、純黑、純黃這些往外推不動的強調色，按下去也要看得出來（以前 Mono、Orbit 完全沒變）。"""
    t = build_tokens(mode, accent)
    pressed, on = t["color.accent-pressed"], t["color.on-accent"]
    assert contrast_ratio(t["color.accent"], pressed) >= 1.1
    assert contrast_ratio(on, pressed) >= TEXT_MIN


def test_pressed_accent_darkens_under_white_text_and_lightens_under_black_text() -> None:
    """一般的強調色往「離文字更遠」的方向推，按下時文字的對比只會變高。"""
    blue = build_tokens("light", "#0066cc")
    assert blue["color.on-accent"] == "#ffffff"
    assert contrast_ratio("#ffffff", blue["color.accent-pressed"]) > contrast_ratio(
        "#ffffff", blue["color.accent"]
    )
    red = build_tokens("light", "#ff0000")  # 純紅配黑字：往黑推會掉到 3.95，必須往白推
    assert red["color.on-accent"] == "#000000"
    assert contrast_ratio("#000000", red["color.accent-pressed"]) > contrast_ratio(
        "#000000", red["color.accent"]
    )


@pytest.mark.parametrize("theme_id", ["mono-dark", "orbit-light", "orbit-dark"])
def test_black_and_white_brand_accents_still_show_a_pressed_state(theme_id: str) -> None:
    t = theme_tokens(theme_id)
    assert t["color.accent"] in ("#000000", "#ffffff")
    assert contrast_ratio(t["color.accent"], t["color.accent-pressed"]) >= 1.1


# ── 停用的字：不能操作，但要讀得到 ─────────────────────────
def disabled_minimum(theme_id: str) -> float:
    """高對比 4.5、深色一般主題 4（第四份審查第 2 點：深色 3:1 還是要費力辨認）、淺色 3。"""
    spec = BUILTIN_THEMES[theme_id]
    if spec.contrast == "high":
        return HIGH_NON_TEXT_MIN
    return NON_TEXT_MIN if spec.mode == "light" else DARK_DISABLED_MIN


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_disabled_text_is_readable_on_panels_fields_and_buttons(theme_id: str) -> None:
    """回歸（設計審查第 2 點）：停用字以前對輸入框底色只有 1.38（Arcade 淺色）～3.05，
    選了假後端時 p₁、p₂ 的數值幾乎看不到。現在面板、輸入框、一般按鈕的底色上都至少 3:1
    （高對比 4.5:1）。液態玻璃主題的半透明底色疊在卡片上算。"""
    t = theme_tokens(theme_id)
    worst = min(contrast_ratio(t["color.text-disabled"], bg) for bg in disabled_text_backgrounds(t))
    assert worst >= disabled_minimum(theme_id), (t["color.text-disabled"], worst)


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_disabled_text_stays_fainter_than_secondary_text(theme_id: str) -> None:
    """讀得到，但仍一眼看得出是停用的：比次要文字（text-muted）淡。"""
    t = theme_tokens(theme_id)
    for bg in ("color.bg", "color.card"):
        disabled = contrast_ratio(t["color.text-disabled"], t[bg])
        assert disabled < contrast_ratio(t["color.text-muted"], t[bg]) * 0.85, (bg, disabled)


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_selected_disabled_segment_label_is_readable(theme_id: str) -> None:
    """已選但停用的分段按鈕底色是 glass.pressed（較深），字用次要文字色，至少 3:1（高對比 4.5:1）。
    深色主題停用字提高到 4:1 的規則不套用在這裡：那裡是次要文字色，本來就比停用字亮。"""
    t = theme_tokens(theme_id)
    pressed = solid_color(t, "glass.pressed")
    high = BUILTIN_THEMES[theme_id].contrast == "high"
    minimum = HIGH_NON_TEXT_MIN if high else NON_TEXT_MIN
    assert contrast_ratio(t["color.text-muted"], pressed) >= minimum


DERIVED = [i for i, s in BUILTIN_THEMES.items() if "color.text-disabled" not in dict(s.overrides)]


def test_derived_themes_are_the_base_themes() -> None:
    """品牌主題的停用字寫在主題檔裡；其他主題（基本款、高對比、紙本）由程式推。"""
    assert set(DERIVED) == {"light", "dark", "high-contrast-light", "high-contrast-dark", "paper"}


@pytest.mark.parametrize("theme_id", DERIVED)
@pytest.mark.parametrize("accent", ACCENTS[:20])
def test_derived_disabled_text_holds_for_any_accent(theme_id: str, accent: str) -> None:
    """基本款的中性色帶強調色的色相，停用字是推出來的：換強調色也要維持門檻。"""
    spec = BUILTIN_THEMES[theme_id]
    t = build_tokens(
        spec.mode,
        accent,
        contrast=spec.contrast,
        surface=spec.surface,
        overrides=dict(spec.overrides),
    )
    worst = min(contrast_ratio(t["color.text-disabled"], bg) for bg in disabled_text_backgrounds(t))
    assert worst >= disabled_minimum(theme_id)


def test_disabled_text_follows_a_snippet_but_an_explicit_value_wins() -> None:
    darker_fields = build_tokens("light", surface="flat", overrides={"glass.hover": "#c8c8c8"})
    assert contrast_ratio(darker_fields["color.text-disabled"], "#c8c8c8") >= NON_TEXT_MIN
    fixed = build_tokens("light", surface="flat", overrides={"color.text-disabled": "#dddddd"})
    assert fixed["color.text-disabled"] == "#dddddd"  # 使用者自己指定的淡字照用
