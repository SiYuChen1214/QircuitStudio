"""主題系統（不需要 Qt）：五個內建主題的對比度、平面質感、使用者主題檔、設定遷移、縮放讀取。"""

from __future__ import annotations

import json
import random
import re
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from qcs.app.settings import Settings
from qcs.app.startup import read_ui_scale
from qcs.app.style.contrast import contrast_ratio
from qcs.app.style.oklch import hex_to_oklch
from qcs.app.style.render import render_qss
from qcs.app.style.themes import (
    BUILTIN_THEMES,
    DEFAULT_THEME,
    ThemeError,
    import_theme,
    is_valid_theme_id,
    load_user_themes,
    opposite_theme,
    parse_theme,
    resolve_theme,
)
from qcs.app.style.tokens import GATE_HUES, build_tokens, contrast_pairs

TEMPLATE = Path(__file__).resolve().parents[2] / "qcs" / "gui" / "theme" / "base.qss.tpl"
THEME_IDS = list(BUILTIN_THEMES)


def tokens_for(theme_id: str, accent: str = "#b48cff", **kwargs):
    th = BUILTIN_THEMES[theme_id]
    return build_tokens(th.mode, accent, contrast=th.contrast, surface=th.surface, **kwargs)


def random_accents(n: int, seed: int = 11) -> list[str]:
    rng = random.Random(seed)
    return [f"#{rng.randrange(0x1000000):06x}" for _ in range(n)]


# ── 對比度：每個主題 × 強調色 ──────────────────────────────
@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_every_builtin_theme_passes_its_contrast_checks_for_50_random_accents(
    theme_id: str,
) -> None:
    """ROADMAP 驗收：隨機 50 個強調色 × 各主題，所有「文字／背景」組合都達標。"""
    th = BUILTIN_THEMES[theme_id]
    failures = []
    for accent in [*random_accents(50), "#000000", "#ffffff", "#808080", "#ff0000", "#00ff00"]:
        t = tokens_for(theme_id, accent)
        for fg, bg, minimum in contrast_pairs(th.contrast):
            ratio = contrast_ratio(t[fg], t[bg])
            if ratio < minimum:
                failures.append(f"{theme_id} {accent}: {fg} on {bg} = {ratio:.2f} < {minimum}")
    assert not failures, "\n".join(failures[:15])


@pytest.mark.parametrize("theme_id", ["high-contrast-light", "high-contrast-dark"])
def test_high_contrast_text_reaches_7_to_1(theme_id: str) -> None:
    t = tokens_for(theme_id)
    for bg in ("color.bg", "color.surface", "color.card", "color.surface-raised"):
        assert contrast_ratio(t["color.text"], t[bg]) >= 7.0
        assert contrast_ratio(t["color.text-muted"], t[bg]) >= 7.0
    assert contrast_ratio(t["color.on-accent"], t["color.accent"]) >= 7.0
    assert contrast_ratio(t["color.border-strong"], t["color.card"]) >= 4.5


def test_high_contrast_pairs_are_stricter_than_standard() -> None:
    standard = {(a, b): m for a, b, m in contrast_pairs("standard")}
    high = {(a, b): m for a, b, m in contrast_pairs("high")}
    assert standard.keys() == high.keys()
    assert all(high[k] > standard[k] for k in standard)
    assert max(standard.values()) == 4.5 and max(high.values()) == 7.0


@settings(max_examples=40, deadline=None)
@given(st.integers(0, 0xFFFFFF), st.sampled_from(THEME_IDS))
def test_contrast_holds_for_any_accent_in_any_theme(rgb: int, theme_id: str) -> None:
    th = BUILTIN_THEMES[theme_id]
    t = tokens_for(theme_id, f"#{rgb:06x}")
    for fg, bg, minimum in contrast_pairs(th.contrast):
        assert contrast_ratio(t[fg], t[bg]) >= minimum, (theme_id, fg, bg)


# ── 質感 ────────────────────────────────────────────────
def test_glass_themes_are_translucent_and_flat_themes_are_opaque() -> None:
    for theme_id, th in BUILTIN_THEMES.items():
        t = tokens_for(theme_id)
        glass_is_translucent = "rgba" in t["glass.fill"]
        assert glass_is_translucent == (th.surface == "glass" and th.contrast == "standard"), (
            theme_id
        )
        if not glass_is_translucent:
            for key in ("glass.fill", "glass.fill-strong", "glass.hover", "glass.border"):
                assert re.fullmatch(r"#[0-9a-f]{6}", t[key]), (theme_id, key, t[key])
            assert t["color.bg-top"] == t["color.bg-bottom"] == t["color.bg"]  # 沒有漸層


def test_paper_is_white_with_dark_text() -> None:
    t = tokens_for("paper")
    assert t["color.bg"] == t["color.card"] == "#ffffff"
    assert hex_to_oklch(t["color.text"])[0] < 0.3
    assert t["mode"] == "light"


def test_high_contrast_borders_are_not_decorative() -> None:
    t = tokens_for("high-contrast-dark")
    assert t["color.border"] == t["color.border-strong"]


@pytest.mark.parametrize("theme_id", THEME_IDS)
def test_qss_template_renders_for_every_theme(theme_id: str) -> None:
    css = render_qss(TEMPLATE.read_text(encoding="utf-8"), tokens_for(theme_id))
    assert css and not re.search(r"\{\{|\}\}", css)


def test_standard_themes_keep_their_look() -> None:
    """淺色與深色是原本的樣子：改版不能偷偷改了配色。"""
    light, dark = tokens_for("light"), tokens_for("dark")
    assert (light["color.bg"], dark["color.bg"]) == (
        build_tokens("light", accent="#b48cff")["color.bg"],
        "#000000",
    )
    assert "rgba" in light["glass.fill"] and "rgba" in dark["glass.fill"]


# ── 動態效果 ─────────────────────────────────────────────
@pytest.mark.parametrize(
    ("motion", "fast", "normal"), [("on", 120, 220), ("reduced", 60, 110), ("off", 0, 0)]
)
def test_motion_setting_scales_animation_durations(motion: str, fast: int, normal: int) -> None:
    t = build_tokens("light", motion=motion)
    assert (t["motion.fast"], t["motion.normal"]) == (fast, normal)


# ── 閘類別色 ─────────────────────────────────────────────
def test_custom_gate_color_is_used_when_readable() -> None:
    t = tokens_for("light", gate_colors={"pauli": "#e05a47"})
    assert hex_to_oklch(t["gate.pauli"])[2] == pytest.approx(hex_to_oklch("#e05a47")[2], abs=5)
    assert t["gate.clifford"] == tokens_for("light")["gate.clifford"]  # 沒指定的類別不受影響


@settings(max_examples=60, deadline=None)
@given(
    st.integers(0, 0xFFFFFF),
    st.sampled_from(sorted(GATE_HUES)),
    st.sampled_from(THEME_IDS),
)
def test_any_custom_gate_color_keeps_its_label_readable(rgb: int, category: str, theme_id: str):
    """使用者亂選閘的顏色，閘上的字仍然看得清楚（程式會微調明度）。"""
    th = BUILTIN_THEMES[theme_id]
    t = tokens_for(theme_id, gate_colors={category: f"#{rgb:06x}"})
    minimum = 7.0 if th.contrast == "high" else 4.5
    for end in ("", ".hi", ".lo"):
        assert contrast_ratio(t[f"gate.{category}.on"], t[f"gate.{category}{end}"]) >= minimum


def test_theme_overrides_are_applied_last() -> None:
    t = tokens_for("dark", overrides={"gate.pauli": "#123456", "radius.gate": 10})
    assert (t["gate.pauli"], t["radius.gate"]) == ("#123456", 10)


# ── 使用者主題檔 ─────────────────────────────────────────
def write_theme(folder: Path, name: str, data) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_user_theme_inherits_mode_contrast_and_surface_from_base(tmp_path: Path) -> None:
    write_theme(
        tmp_path,
        "ocean.json",
        {"title": "海洋", "base": "high-contrast-dark", "tokens": {"gate.pauli": "#0099ff"}},
    )
    themes, warnings = load_user_themes(tmp_path)
    assert not warnings
    spec = themes["ocean"]  # 沒寫 id：用檔名
    assert (spec.mode, spec.contrast, spec.surface) == ("dark", "high", "flat")
    assert spec.title == "海洋" and not spec.builtin
    assert spec.overrides == {"gate.pauli": "#0099ff"}


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("{ 這不是 json", "JSON"),
        ("[1, 2]", "物件"),
        ({"id": "Bad Id"}, "id"),
        ({"id": "dark"}, "重複"),
        ({"base": "neon"}, "base"),
        ({"title": "  "}, "title"),
        ({"tokens": [1]}, "tokens"),
        ({"tokens": {"gate.pauli": {"a": 1}}}, "gate.pauli"),
        ({"tokens": {"x": True}}, "x"),
        ({"format_version": 99}, "新版本"),
    ],
)
def test_bad_theme_files_are_skipped_with_a_plain_message(tmp_path: Path, data, expected) -> None:
    write_theme(tmp_path, "good.json", {"title": "好的"})
    write_theme(tmp_path, "bad.json", data)
    themes, warnings = load_user_themes(tmp_path)
    assert list(themes) == ["good"]  # 壞掉的不影響好的
    assert len(warnings) == 1 and "bad.json" in warnings[0] and expected in warnings[0]


def test_duplicate_theme_ids_across_files_are_reported(tmp_path: Path) -> None:
    write_theme(tmp_path, "a.json", {"id": "same"})
    write_theme(tmp_path, "b.json", {"id": "same"})
    themes, warnings = load_user_themes(tmp_path)
    assert list(themes) == ["same"] and "重複" in warnings[0]


def test_missing_theme_folder_is_fine(tmp_path: Path) -> None:
    assert load_user_themes(tmp_path / "nope") == ({}, [])


def test_import_theme_validates_then_copies(tmp_path: Path) -> None:
    src = write_theme(tmp_path / "downloads", "Cool Theme.json", {"base": "paper", "title": "酷"})
    spec = import_theme(src, tmp_path / "themes")
    assert spec.id == "cool-theme" and (tmp_path / "themes" / "cool-theme.json").is_file()
    assert "cool-theme" in load_user_themes(tmp_path / "themes")[0]
    bad = write_theme(tmp_path / "downloads", "bad.json", {"base": "neon"})
    with pytest.raises(ThemeError, match="base"):
        import_theme(bad, tmp_path / "themes")
    assert not (tmp_path / "themes" / "bad.json").exists()  # 壞檔不會被複製進去


def test_parse_theme_accepts_minimal_object() -> None:
    spec = parse_theme({}, fallback_id="mine")
    assert (spec.id, spec.mode, spec.surface) == ("mine", "light", "glass")


def test_resolve_theme_falls_back_with_a_warning() -> None:
    spec, warning = resolve_theme("nope", {})
    assert spec.id == DEFAULT_THEME and "nope" in warning
    assert resolve_theme("paper", {})[1] is None


def test_theme_id_rules() -> None:
    assert all(is_valid_theme_id(x) for x in ("light", "my-theme", "a_1", "x" * 40))
    assert not any(is_valid_theme_id(x) for x in ("", "Dark", "a b", "-x", "x" * 41, 3, None))


def test_opposite_theme_keeps_contrast_family() -> None:
    assert opposite_theme("light", {}) == "dark" and opposite_theme("dark", {}) == "light"
    assert opposite_theme("high-contrast-light", {}) == "high-contrast-dark"
    assert opposite_theme("high-contrast-dark", {}) == "high-contrast-light"
    assert opposite_theme("paper", {}) == "dark"
    user = {"mine": parse_theme({"base": "dark"}, fallback_id="mine")}
    assert opposite_theme("mine", user) == "light"
    assert opposite_theme("gone", {}) == "dark"


# ── 設定：舊名稱遷移、驗證 ───────────────────────────────
def settings_with(ctx, values: dict) -> Settings:
    """把 values 寫成設定檔，再重新載入（和使用者手改設定檔、重開程式一樣）。"""
    ctx.paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": values}), encoding="utf-8"
    )
    ctx.settings.load()
    return ctx.settings


def test_legacy_appearance_mode_is_migrated_to_theme(ctx) -> None:
    s = settings_with(ctx, {"appearance.mode": "dark"})
    assert s.get("appearance.theme") == "dark"


def test_explicit_theme_wins_over_legacy_mode(ctx) -> None:
    s = settings_with(ctx, {"appearance.mode": "dark", "appearance.theme": "paper"})
    assert s.get("appearance.theme") == "paper"


def test_migrated_value_is_saved_under_the_new_name(ctx) -> None:
    s = settings_with(ctx, {"appearance.mode": "dark"})
    s.save()
    saved = json.loads(ctx.paths.settings_file.read_text(encoding="utf-8"))["values"]
    assert saved["appearance.theme"] == "dark" and "appearance.mode" not in saved


def test_theme_setting_accepts_user_ids_and_rejects_garbage(ctx) -> None:
    s = settings_with(ctx, {})
    s.set("appearance.theme", "my-theme")
    for bad in ("My Theme", "", "a/b", 5):
        with pytest.raises(ValueError):
            s.set("appearance.theme", bad)


def test_new_appearance_settings_have_safe_ranges(ctx) -> None:
    s = settings_with(ctx, {})
    assert s.get("appearance.scale") == 100 and s.get("appearance.motion") == "on"
    assert s.get("appearance.gate.pauli") == ""  # 空字串＝自動
    for key, value in (
        ("appearance.scale", 50),
        ("appearance.scale", 250),
        ("appearance.motion", "x"),
    ):
        with pytest.raises(ValueError):
            s.set(key, value)
    s.set("appearance.gate.pauli", "#e05a47")
    s.reset("appearance.gate.pauli")
    assert s.get("appearance.gate.pauli") == ""


# ── 介面縮放（啟動前直接讀設定檔）────────────────────────
@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ('{"values": {"appearance.scale": 150}}', 150),
        ('{"values": {"appearance.scale": 75}}', 75),
        ('{"values": {"appearance.scale": 200}}', 200),
        ('{"values": {"appearance.scale": 74}}', 100),
        ('{"values": {"appearance.scale": 201}}', 100),
        ('{"values": {"appearance.scale": "150"}}', 100),
        ('{"values": {"appearance.scale": true}}', 100),
        ('{"values": {}}', 100),
        ("{ 壞掉", 100),
        ("[]", 100),
    ],
)
def test_read_ui_scale_never_blocks_startup(tmp_path: Path, content: str, expected: int) -> None:
    path = tmp_path / "settings.json"
    path.write_text(content, encoding="utf-8")
    assert read_ui_scale(path) == expected


def test_read_ui_scale_missing_file(tmp_path: Path) -> None:
    assert read_ui_scale(tmp_path / "nope.json") == 100


def test_chart_frame_is_a_hairline_in_standard_themes_and_text_colored_in_high_contrast() -> None:
    from qcs.app.style.tokens import build_tokens

    for theme in ("dark", "light"):
        t = build_tokens(theme)
        assert t["color.frame"] == t["color.border"], theme  # 舊 dark 主題原本是一圈白框
        assert t["color.frame"] != t["color.text"], theme
    for mode in ("dark", "light"):
        t = build_tokens(mode, contrast="high")
        assert t["color.frame"] == t["color.text"], mode


def test_a_theme_saved_by_notepad_with_a_byte_order_mark_opens(tmp_path) -> None:
    from qcs.app.style.themes import read_theme_file

    path = tmp_path / "mine.json"
    path.write_text(json.dumps({"base": "dark", "title": "我的主題"}), encoding="utf-8-sig")
    assert read_theme_file(path).title == "我的主題"
