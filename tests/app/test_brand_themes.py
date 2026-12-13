"""內建風格主題：預設、完整性、對比度、圓角尺度、字型與字距。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qcs.app.i18n import Catalog
from qcs.app.style.contrast import contrast_ratio
from qcs.app.style.themes import (
    BASE_THEMES,
    BRAND_DIR,
    BRAND_ORDER,
    BUILTIN_THEMES,
    DEFAULT_THEME,
    ThemeError,
    opposite_theme,
    parse_theme,
    resolve_theme,
)
from qcs.app.style.tokens import GATE_HUES, build_tokens, contrast_pairs

BRANDS = list(BRAND_ORDER)

# 每個主題的圓角尺度（xs, sm, md, lg）；pill 因為 Qt 的限制取 14（見 tools/make_themes.py）
SCALES = {
    "studio": (5, 8, 11, 18),
    "clay": (4, 8, 12, 16),
    "emerald": (1, 2, 2, 2),
    "mono": (4, 8, 8, 8),
    "orbit": (4, 8, 16, 16),
    "arcade": (4, 4, 8, 16),
    "aurum": (2, 4, 6, 8),
    "sable": (2, 4, 6, 6),
    "rosso": (2, 4, 6, 8),
    "apex": (2, 3, 4, 6),
    "cove": (4, 6, 8, 12),
    "folio": (4, 6, 12, 20),
    "halo": (6, 10, 14, 24),
    "tide": (4, 10, 12, 16),
}


def full_tokens(theme_id: str) -> dict:
    """某個主題實際用的權杖：基本款推出來的，再蓋上主題的覆寫（和 tokens_from_settings 一樣的順序）。"""
    spec = BUILTIN_THEMES[theme_id]
    return build_tokens(
        spec.mode, contrast=spec.contrast, surface=spec.surface, overrides=dict(spec.overrides)
    )


def test_apple_light_is_the_default_theme() -> None:
    assert DEFAULT_THEME == "studio-light"
    assert next(iter(BUILTIN_THEMES)) == "studio-light"  # 主題卡片的第一張
    spec, warning = resolve_theme("no-such-theme", {})
    assert spec.id == "studio-light" and warning


def test_there_are_twenty_five_builtin_themes_and_five_base_themes() -> None:
    assert len(BUILTIN_THEMES) == 25 and len(BASE_THEMES) == 5
    assert set(BRANDS) == set(BUILTIN_THEMES) - set(BASE_THEMES)
    assert [f.stem for f in sorted(BRAND_DIR.glob("*.json"))] == sorted(BRANDS)


@pytest.mark.parametrize("theme_id", BRANDS)
def test_brand_theme_files_are_complete(theme_id: str) -> None:
    data = json.loads((BRAND_DIR / f"{theme_id}.json").read_text(encoding="utf-8"))
    spec = BUILTIN_THEMES[theme_id]
    assert spec.builtin and spec.mode == data["mode"] and spec.surface == "flat"
    tokens = data["tokens"]
    for category in GATE_HUES:  # 七類閘都有顏色
        assert all(f"gate.{category}{end}" in tokens for end in ("", ".hi", ".lo", ".on"))
    assert all(isinstance(v, (str, int, float)) for v in tokens.values())  # 和使用者主題同一套驗證
    parse_theme(
        {"id": "x" + theme_id, "base": "light", "tokens": tokens}, fallback_id="x" + theme_id
    )


@pytest.mark.parametrize("theme_id", BRANDS)
def test_brand_theme_passes_every_contrast_pair(theme_id: str) -> None:
    t = full_tokens(theme_id)
    for fg, bg, minimum in contrast_pairs("standard"):
        assert contrast_ratio(t[fg], t[bg]) >= minimum, (fg, bg, t[fg], t[bg])
    # 面板是不透明的（平面），文字在背景漸層兩端也要清楚
    assert t["color.bg-top"] == t["color.bg-bottom"] == t["color.bg"]
    assert t["glass.fill"] == t["color.card"]


@pytest.mark.parametrize("theme_id", BRANDS)
def test_brand_theme_uses_its_own_radius_scale(theme_id: str) -> None:
    brand = theme_id.split("-")[0]
    t = full_tokens(theme_id)
    got = tuple(t[f"radius.{k}"] for k in ("xs", "sm", "md", "lg"))
    assert got == SCALES[brand], (theme_id, got)
    assert (
        0 < t["radius.pill"] <= 20 or brand == "emerald"
    )  # Qt 的限制：pill 不能超過控制項高度的一半


def test_studio_radius_scale_matches_the_design_file_and_emerald_is_square() -> None:
    studio = full_tokens("studio-light")
    assert (studio["radius.sm"], studio["radius.md"], studio["radius.lg"]) == (8, 11, 18)
    emerald = full_tokens("emerald-dark")
    assert {emerald[f"radius.{k}"] for k in ("sm", "md", "lg", "xl", "tab", "pill")} == {2}


def test_each_brand_has_one_accent_from_its_design_file() -> None:
    assert full_tokens("studio-light")["color.accent"] == "#0066cc"
    assert full_tokens("emerald-light")["color.accent"] == "#76b900"
    assert full_tokens("clay-light")["color.accent"] == "#d97757"
    assert full_tokens("mono-dark")["color.accent"] == "#ffffff"
    assert full_tokens("clay-light")["color.bg"] == "#f0eee6"  # 羊皮紙米色，不是純白
    assert full_tokens("arcade-dark")["color.accent"] == "#0070d1"
    assert full_tokens("arcade-light")["color.accent-text"] != "#0070d1"  # 連結用較深的 #0064b7
    # Orbit 沒有強調色：只有黑與白
    assert full_tokens("orbit-dark")["color.accent"] == "#ffffff"
    assert full_tokens("orbit-light")["color.accent"] == "#000000"
    assert full_tokens("orbit-dark")["color.bg"] == "#000000"


def test_brand_modes() -> None:
    assert {t: BUILTIN_THEMES[t].mode for t in BRANDS} == {
        "studio-light": "light",
        "studio-dark": "dark",
        "clay-light": "light",
        "clay-dark": "dark",
        "emerald-light": "light",
        "emerald-dark": "dark",
        "mono-dark": "dark",
        "orbit-light": "light",
        "orbit-dark": "dark",
        "arcade-light": "light",
        "arcade-dark": "dark",
        "aurum-dark": "dark",
        "sable-dark": "dark",
        "rosso-dark": "dark",
        "apex-dark": "dark",
        "cove-light": "light",
        "folio-light": "light",
        "halo-light": "light",
        "tide-light": "light",
        "tide-dark": "dark",
    }


def test_brand_themes_are_not_valid_bases_for_user_themes() -> None:
    with pytest.raises(ThemeError):
        parse_theme({"base": "studio-light"}, fallback_id="mine")
    with pytest.raises(ThemeError):  # 也不能用內建的 id
        parse_theme({"id": "studio-light", "base": "light"}, fallback_id="mine")


def test_toggle_theme_stays_in_the_same_brand() -> None:
    assert opposite_theme("studio-light", {}) == "studio-dark"
    assert opposite_theme("studio-dark", {}) == "studio-light"
    assert opposite_theme("clay-light", {}) == "clay-dark"
    assert opposite_theme("emerald-dark", {}) == "emerald-light"
    assert opposite_theme("mono-dark", {}) == "studio-light"  # Mono 沒有淺色：回到預設
    assert opposite_theme("orbit-dark", {}) == "orbit-light"
    assert opposite_theme("arcade-light", {}) == "arcade-dark"
    for theme_id in BRANDS:
        name, mode = theme_id.rsplit("-", 1)
        opposite = "light" if mode == "dark" else "dark"
        other = f"{name}-{opposite}"
        if other in BRANDS:
            assert opposite_theme(theme_id, {}) == other
            assert opposite_theme(other, {}) == theme_id
        else:
            assert opposite_theme(theme_id, {}) == f"studio-{opposite}"


@pytest.mark.parametrize("language", ["zh_TW", "en"])
@pytest.mark.parametrize("theme_id", BRANDS)
def test_every_brand_theme_has_a_title_description_and_command(language, theme_id) -> None:
    catalog = Catalog(language)
    key = BUILTIN_THEMES[theme_id].title_key
    assert catalog.has(key) and catalog.has(f"{key}.desc")
    command = "cmd.view.theme_" + theme_id.replace("-", "_")
    assert catalog.has(command)
    family, mode = theme_id.rsplit("-", 1)
    name = family.title()
    if language == "zh_TW":
        label = "深色" if mode == "dark" else "淺色"
        assert catalog.tr(key) == f"{name}（{label}）"
        assert catalog.tr(command) == f"使用 {name} {label}主題"
    else:
        assert catalog.tr(key) == f"{name} ({mode.title()})"
        assert catalog.tr(command) == f"Use {name} {mode} theme"


@pytest.mark.parametrize(
    ("theme_id", "source", "zh_detail", "en_detail"),
    [
        ("studio-light", "Apple", "預設主題", "default theme"),
        ("studio-dark", "Apple", "較亮的藍", "brighter blue"),
        ("clay-light", "Anthropic", "標題與內文", ("body text", "serif text and headings")),
        ("clay-dark", "Anthropic", "暖灰邊線", "warm gray"),
        ("emerald-light", "NVIDIA", "唯一的強調色", "only accent"),
        ("emerald-dark", "NVIDIA", "螢光綠", ("neon green", "vivid green")),
        ("mono-dark", "xAI", "只有深色", "Dark only"),
        ("orbit-light", "SpaceX", "黑色按鈕", "black buttons"),
        ("orbit-dark", "SpaceX", "字距略放寬", "letter spacing"),
        ("arcade-light", "PlayStation", "膠囊按鈕", "pill buttons"),
        ("arcade-dark", "PlayStation", "近黑卡片", "Near-black cards"),
    ],
)
def test_theme_descriptions_name_the_inspiration_and_distinguish_each_variant(
    theme_id: str, source: str, zh_detail: str, en_detail: str | tuple[str, ...]
) -> None:
    key = f"{BUILTIN_THEMES[theme_id].title_key}.desc"
    zh = Catalog("zh_TW").tr(key)
    en = Catalog("en").tr(key)
    assert zh.startswith(f"靈感來自 {source}。") and zh_detail in zh
    details = (en_detail,) if isinstance(en_detail, str) else en_detail
    assert en.startswith(f"Inspired by {source}. ")
    assert any(detail.casefold() in en.casefold() for detail in details)
    assert "／" not in zh  # 每張卡片只介紹這個版本，不把淺色與深色文案併在一起。


def test_typography_tokens_are_present_and_sane() -> None:
    for theme_id in BRANDS:
        t = full_tokens(theme_id)
        assert isinstance(t["font.ui.prefer"], str) and t["font.ui.prefer"]
        assert -1.0 <= float(t["font.tracking"]) <= 1.0
    assert "SF Pro" in full_tokens("studio-light")["font.ui.prefer"]
    assert float(full_tokens("studio-light")["font.tracking"]) < 0  # Studio 的字距是收緊的


def test_style_generator_reproduces_shipped_files(tmp_path: Path, monkeypatch) -> None:
    """不能把預設底色推出來的輸入框、按下色寫死，也不能改動既有主題的停用字。"""
    from tools import make_themes

    monkeypatch.setattr(make_themes, "OUT", tmp_path)
    assert make_themes.main(write=True) == 0
    assert {p.stem for p in tmp_path.glob("*.json")} == set(BRANDS)
    for name in BRANDS:
        filename = f"{name}.json"
        assert (tmp_path / filename).read_bytes() == (BRAND_DIR / filename).read_bytes(), name


@pytest.mark.parametrize(
    ("theme_id", "accent"),
    [
        ("aurum-dark", "#ffc000"),
        ("sable-dark", "#ffffff"),
        ("rosso-dark", "#da291c"),
        ("apex-dark", "#1c69d4"),
        ("cove-light", "#016a71"),
        ("folio-light", "#000000"),
        ("halo-light", "#3a8fd2"),
        ("tide-light", "#4176e6"),
        ("tide-dark", "#ffffff"),
    ],
)
def test_new_design_accents_stand_out_on_canvas_and_cards(theme_id: str, accent: str) -> None:
    t = full_tokens(theme_id)
    assert t["color.accent"] == accent
    assert t["radius.pill"] == 14
    for surface in ("color.bg", "color.card"):
        assert contrast_ratio(accent, t[surface]) >= 3.0


def test_harness_uses_its_own_dark_surfaces_not_an_inverted_home_page() -> None:
    t = full_tokens("tide-dark")
    assert t["color.bg"] == "#0a0a0a" and t["color.card"] == "#0f0f0f"
    assert t["color.surface-raised"] == "#1d1d1d"
    assert t["color.accent-container"] == "#254163" and t["glass.hover"] == "#1e293a"
    assert t["color.accent"] == "#ffffff" and t["color.on-accent"] == "#000000"
    assert full_tokens("tide-light")["color.accent"] == "#4176e6"
    for language in ("zh_TW", "en"):
        catalog = Catalog(language)
        assert "DeepSeek Harness" in catalog.tr(BUILTIN_THEMES["tide-dark"].title_key + ".desc")
