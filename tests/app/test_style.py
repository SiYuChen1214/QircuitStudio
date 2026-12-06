import random
import re
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from qcs.app.style.contrast import contrast_ratio, readable_on
from qcs.app.style.oklch import (
    hex_to_oklch,
    hex_to_rgb,
    oklch_to_hex,
    oklch_to_linear_srgb,
    oklch_to_srgb,
    rgb_to_hex,
    srgb_to_oklch,
)
from qcs.app.style.render import render_qss, text_color_tokens
from qcs.app.style.tokens import CONTRAST_EXEMPT_TEXT_TOKENS, CONTRAST_PAIRS, build_tokens

TEMPLATE = Path(__file__).resolve().parents[2] / "qcs" / "gui" / "theme" / "base.qss.tpl"


def random_accents(n: int, seed: int = 1) -> list[str]:
    rng = random.Random(seed)
    return [f"#{rng.randrange(0x1000000):06x}" for _ in range(n)]


# ── OKLCH 已知值 ──────────────────────────────────────
def test_white_and_black() -> None:
    lightness, chroma, _ = srgb_to_oklch((1, 1, 1))
    assert lightness == pytest.approx(1.0, abs=1e-4)
    assert chroma == pytest.approx(0.0, abs=1e-4)
    assert srgb_to_oklch((0, 0, 0))[0] == pytest.approx(0.0, abs=1e-6)


def test_known_oklch_of_pure_red() -> None:
    # Björn Ottosson 的參考值：sRGB 純紅 ≈ OKLCH(0.628, 0.2577, 29.23°)
    lightness, chroma, hue = srgb_to_oklch((1, 0, 0))
    assert lightness == pytest.approx(0.6280, abs=1e-3)
    assert chroma == pytest.approx(0.2577, abs=1e-3)
    assert hue == pytest.approx(29.23, abs=0.01)  # 參考值只給到小數第 2 位


@settings(max_examples=200, deadline=None)
@given(st.integers(0, 255), st.integers(0, 255), st.integers(0, 255))
def test_srgb_oklch_roundtrip(r: int, g: int, b: int) -> None:
    rgb = (r / 255, g / 255, b / 255)
    assert oklch_to_srgb(srgb_to_oklch(rgb)) == pytest.approx(rgb, abs=1e-4)


def test_out_of_gamut_chroma_is_reduced_not_clipped_in_hue() -> None:
    wild = (0.7, 0.4, 150.0)  # 彩度遠超過 sRGB 能表示的範圍
    assert any(not (0 <= c <= 1) for c in oklch_to_linear_srgb(wild))
    rgb = oklch_to_srgb(wild)
    assert all(0 <= c <= 1 for c in rgb)
    lightness, chroma, hue = srgb_to_oklch(rgb)
    assert lightness == pytest.approx(0.7, abs=0.01)
    assert chroma < 0.4
    assert hue == pytest.approx(150.0, abs=3)


def test_hex_helpers() -> None:
    assert rgb_to_hex(hex_to_rgb("#3a74d9")) == "#3a74d9"
    with pytest.raises(ValueError):
        hex_to_rgb("#123")
    assert re.fullmatch(r"#[0-9a-f]{6}", oklch_to_hex((0.5, 0.1, 200)))


# ── 對比度 ───────────────────────────────────────────
def test_contrast_known_values() -> None:
    assert contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast_ratio("#777777", "#ffffff") == pytest.approx(4.48, abs=0.02)


def test_readable_on_always_at_least_4_5() -> None:
    for color in random_accents(500, seed=7):
        assert contrast_ratio(readable_on(color), color) >= 4.5, color


# ── 權杖：驗收標準「50 個強調色 × 淺深兩種模式，所有文字/背景組合 ≥ 4.5」──
@pytest.mark.parametrize("mode", ["light", "dark"])
def test_all_contrast_pairs_hold_for_50_random_accents(mode: str) -> None:
    failures = []
    extremes = ["#000000", "#ffffff", "#808080", "#ff0000", "#00ff00", "#0000ff"]
    for accent in [*random_accents(50), *extremes]:
        t = build_tokens(mode, accent)  # type: ignore[arg-type]
        for fg, bg, minimum in CONTRAST_PAIRS:
            ratio = contrast_ratio(t[fg], t[bg])
            if ratio < minimum:
                failures.append(f"{mode} {accent}: {fg} on {bg} = {ratio:.2f} < {minimum}")
    assert not failures, "\n".join(failures[:20])


@settings(max_examples=60, deadline=None)
@given(st.integers(0, 0xFFFFFF), st.sampled_from(["light", "dark"]))
def test_contrast_pairs_hold_for_any_accent(rgb: int, mode: str) -> None:
    t = build_tokens(mode, f"#{rgb:06x}")  # type: ignore[arg-type]
    for fg, bg, minimum in CONTRAST_PAIRS:
        assert contrast_ratio(t[fg], t[bg]) >= minimum, (fg, bg)


def test_every_text_color_used_in_qss_is_in_the_contrast_list() -> None:
    """避免「測試通過，但介面其實用了沒檢查過的顏色當文字色」。"""
    checked = {fg for fg, _bg, _min in CONTRAST_PAIRS} | CONTRAST_EXEMPT_TEXT_TOKENS
    used = text_color_tokens(TEMPLATE.read_text(encoding="utf-8"))
    assert used, "沒有找到任何 color: 規則，正規表示式可能壞了"
    assert used <= checked, f"這些文字色權杖沒有列入對比度檢查：{sorted(used - checked)}"


def test_text_tokens_are_checked_against_every_background() -> None:
    pairs = {(fg, bg) for fg, bg, _ in CONTRAST_PAIRS}
    for fg in ("color.text", "color.text-muted", "color.accent-text"):
        for bg in ("color.bg", "color.surface", "color.card", "color.surface-raised"):
            assert (fg, bg) in pairs


# ── 權杖內容 ──────────────────────────────────────────
def test_tokens_have_required_groups() -> None:
    t = build_tokens("light", "#3a74d9")
    for key in (
        "color.bg",
        "color.card",
        "color.accent",
        "radius.lg",
        "space.4",
        "font.size.base",
        "gate.pauli",
        "gate.measure.on",
    ):
        assert key in t, key


def test_radius_density_and_font_scale() -> None:
    t = build_tokens("light", "#3a74d9", radius=20, density="compact", font_size=16)
    assert t["radius.sm"] < t["radius.md"] < t["radius.lg"] < t["radius.xl"]
    assert t["radius.lg"] == 20
    assert t["space.4"] == round(16 * 0.75)
    sizes = [t[f"font.size.{s}"] for s in ("xs", "sm", "base", "lg", "xl", "2xl")]
    assert sizes == sorted(sizes)
    assert t["font.size.base"] == 16


def test_overrides_are_applied_last() -> None:
    t = build_tokens("dark", "#3a74d9", overrides={"gate.pauli": "#ff0000"})
    assert t["gate.pauli"] == "#ff0000"


def test_light_is_lighter_than_dark() -> None:
    light, dark = build_tokens("light"), build_tokens("dark")
    assert hex_to_oklch(light["color.bg"])[0] > hex_to_oklch(dark["color.bg"])[0]


def test_accent_hue_flows_into_neutrals() -> None:
    """One UI 的做法：中性色略帶強調色的色相。"""
    red = build_tokens("light", "#d93a3a")
    blue = build_tokens("light", "#3a74d9")
    assert red["color.bg"] != blue["color.bg"]


# ── QSS 樣板 ─────────────────────────────────────────
def test_template_renders_with_no_unresolved_placeholders() -> None:
    for mode in ("light", "dark"):
        css = render_qss(TEMPLATE.read_text(encoding="utf-8"), build_tokens(mode))  # type: ignore[arg-type]
        assert not re.search(r"\{\{|\}\}", css)


def test_unknown_token_in_template_raises() -> None:
    with pytest.raises(KeyError, match="不存在的權杖"):
        render_qss("a { color: {{color.nope}}; }", build_tokens())
