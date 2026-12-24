"""主題的字型偏好與字距（font.ui.prefer、font.tracking），以及圓角權杖真的出現在樣式表裡。"""

from __future__ import annotations

import pytest
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from qcs.gui.theme import engine
from qcs.gui.theme.fonts import first_installed

pytestmark = pytest.mark.gui


def test_first_installed_picks_the_first_family_the_system_has(qapp, monkeypatch) -> None:
    # 離屏模式沒有系統字型，所以假裝系統只有這兩個
    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda *a: ["Some Font", "Other"]))
    assert first_installed("No Such Font, some font") == "Some Font"  # 不分大小寫，回傳系統裡的寫法
    assert first_installed("No Such Font, Another Missing One") is None
    assert first_installed("") is None


def test_a_theme_with_a_preferred_font_and_tracking_changes_the_app_font(
    themed, monkeypatch
) -> None:
    monkeypatch.setattr(engine, "first_installed", lambda spec: "Courier New")
    themed.ctx.settings.set(
        "appearance.theme", "studio-dark"
    )  # 預設已經是 studio-light：先換掉才會重新套用
    themed.ctx.settings.set("appearance.theme", "studio-light")
    font = QApplication.font()
    assert font.families()[0] == "Courier New"  # 品牌字型排在最前面
    assert font.letterSpacingType() == QFont.SpacingType.AbsoluteSpacing
    assert font.letterSpacing() == pytest.approx(-0.12, abs=0.02)  # Qt 把字距量化成 1/64 單位


def test_without_the_brand_font_the_normal_fonts_are_used(themed, monkeypatch) -> None:
    monkeypatch.setattr(engine, "first_installed", lambda spec: None)
    themed.ctx.settings.set("appearance.theme", "studio-light")  # 先是字距收緊的主題
    themed.ctx.settings.set("appearance.theme", "emerald-dark")
    families = QApplication.font().families()
    assert families[0] == themed.theme.tokens["font.ui"]
    assert QApplication.font().letterSpacing() == 0  # 從 Studio 換過來，字距要歸零


def test_switching_between_brands_updates_the_radii_in_the_stylesheet(themed) -> None:
    themed.ctx.settings.set("appearance.theme", "emerald-dark")
    assert themed.theme.tokens["radius.lg"] == 2
    assert "border-radius: 2px" in themed.theme.stylesheet
    themed.ctx.settings.set("appearance.theme", "studio-light")
    assert themed.theme.tokens["radius.lg"] == 18 and themed.theme.tokens["radius.sm"] == 8
    assert "border-radius: 18px" in themed.theme.stylesheet
    assert "border-radius: 5px" in themed.theme.stylesheet  # 勾選框用 radius.xs（原本寫死 6px）
    assert "border-radius: 6px" not in themed.theme.stylesheet


def test_users_own_appearance_choices_beat_a_builtin_brand_theme(themed) -> None:
    """沒改過就用主題的；在外觀設定改過的強調色、圓角、閘顏色，優先於內建品牌主題。"""
    themed.ctx.settings.set("appearance.theme", "studio-light")
    assert (
        themed.theme.tokens["radius.lg"] == 18 and themed.theme.tokens["color.accent"] == "#0066cc"
    )
    themed.ctx.settings.set("appearance.radius", 3)
    themed.ctx.settings.set("appearance.accent", "#ff0000")
    themed.ctx.settings.set("appearance.gate.phase", "#112233")
    t = themed.theme.tokens
    assert t["radius.lg"] == 3 and t["radius.sm"] != 8  # 圓角整組跟著使用者
    assert t["color.accent"] != "#0066cc"
    assert (
        t["gate.phase"] != themed.theme.tokens["gate.pauli"] and t["gate.clifford"] == "#007aff"
    )  # 沒改的類別照主題
    # 使用者的強調色在品牌主題的底色上，文字色與焦點環仍然合格
    from qcs.app.style.contrast import contrast_ratio

    for bg in ("color.bg", "color.card", "color.surface-raised"):
        assert contrast_ratio(t["color.accent-text"], t[bg]) >= 4.5, bg
    for bg in ("color.bg", "color.card"):
        assert contrast_ratio(t["color.focus-ring"], t[bg]) >= 3.0, bg
    themed.ctx.settings.set("appearance.theme", "emerald-dark")
    assert themed.theme.tokens["radius.lg"] == 3  # 換主題，使用者的選擇還在


def test_combobox_arrow_part_has_no_frame_of_its_own_and_uses_a_themed_icon(themed) -> None:
    """下拉箭頭那一塊若沒有明確定義，Qt 會畫自己的方框，右邊就會露出方角。"""
    from pathlib import Path

    css = themed.theme.stylesheet
    assert "QComboBox::drop-down" in css and "QComboBox::down-arrow" in css
    icon = Path(themed.theme.tokens["icon.chevron-down"])
    assert icon.is_file() and icon.suffix == ".png"
    assert icon.as_posix() in css  # 路徑用正斜線，QSS 才讀得懂
    old = icon
    themed.ctx.settings.set("appearance.theme", "emerald-dark")
    new = Path(themed.theme.tokens["icon.chevron-down"])
    assert new.is_file() and new != old  # 箭頭顏色跟著主題


def test_inset_tokens_follow_the_radius_so_square_content_stays_inside_rounded_frames(
    themed,
) -> None:
    """表格的表頭與格子底色是方形的：內縮 ≈ 0.3 × 圓角，方角才不超出圓弧（1 − cos45° ≈ 0.29）。"""
    import math

    for theme_id in ("studio-light", "emerald-dark", "clay-light", "mono-dark"):
        themed.ctx.settings.set("appearance.theme", theme_id)
        t = themed.theme.tokens
        assert t["inset.lg"] == math.ceil(t["radius.lg"] * 0.3), theme_id
        assert f"padding: {t['inset.lg']}px" in themed.theme.stylesheet
    themed.ctx.settings.set("appearance.theme", "studio-light")
    assert themed.theme.tokens["inset.lg"] == 6  # 18 × 0.3 = 5.4 → 6
    themed.ctx.settings.set("appearance.radius", 4)  # 使用者改圓角：內縮跟著變
    assert themed.theme.tokens["inset.lg"] == math.ceil(4 * 0.3)


def test_no_radius_in_the_stylesheet_exceeds_half_of_a_fixed_size(themed) -> None:
    """Qt 的樣式表不會把過大的圓角夾到一半（會直接變方形）：有固定寬高的元件，圓角不能超過邊長的一半。"""
    import re

    css = themed.theme.stylesheet
    for block in re.finditer(r"\{([^{}]*)\}", css):
        body = block.group(1)
        size = re.search(r"(?<![-\w])(?:width|height):\s*(\d+)px", body)
        radius = re.search(r"border-radius:\s*(\d+)px", body)
        if size and radius:
            assert int(radius.group(1)) <= int(size.group(1)) / 2, body.strip()[:120]


def test_spinbox_text_keeps_its_distance_from_the_frame_and_follows_density(themed) -> None:
    """數字框裡的輸入區預設貼著邊框（QSS 的 padding 管不到）：過濾器依 space.3 設文字邊距。"""
    from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox

    boxes = [QSpinBox(), QDoubleSpinBox()]
    for box in boxes:
        box.show()  # 第一次顯示才會 Polish
    gap = themed.theme.tokens["space.3"]
    assert gap > 0
    for box in boxes:
        assert box.lineEdit().textMargins().left() == gap
        assert box.lineEdit().textMargins().right() == gap
    themed.ctx.settings.set("appearance.density", "compact")  # 已經建好的也要跟著變
    new_gap = themed.theme.tokens["space.3"]
    assert new_gap != gap
    assert all(box.lineEdit().textMargins().left() == new_gap for box in boxes)
    for box in boxes:
        box.close()


def test_table_corner_button_and_scroll_corner_are_transparent(themed) -> None:
    css = themed.theme.stylesheet
    assert "QTableCornerButton::section" in css and "QAbstractScrollArea::corner" in css


def test_installed_ui_choice_beats_brand_but_not_explicit_roles_or_user_themes(themed, monkeypatch):
    from qcs.app.style.themes import ThemeSpec

    installed = ["Inter", "Noto Sans TC", "Georgia", "Segoe UI", "Microsoft JhengHei"]
    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda *_: installed))
    ctx, theme = themed
    ctx.services["screen_scale"] = 1.75  # 一般縮放；100% 另有規則
    ctx.settings.set("appearance.motion", "off")
    ctx.settings.set("appearance.theme", "clay-dark")
    key = "appearance.font_ui"
    assert theme.tokens["font.sans"] == QApplication.font().families()[0] == "Inter"
    for family in ("Segoe UI", "Microsoft JhengHei"):
        ctx.settings.set(key, family)
        assert theme.tokens["font.sans"] == QApplication.font().families()[0] == family
        assert theme.tokens["font.cjk"] == theme.tokens["font.cjk.serif"] == "Noto Sans TC"
        assert theme.tokens["font.display"] == theme.tokens["font.headline"] == "Georgia"

    custom = ThemeSpec("personal", "dark", builtin=False, overrides={"font.ui.prefer": "Inter"})
    assert engine.tokens_from_settings(ctx, custom)["font.ui.prefer"] == "Inter"
    override = engine.tokens_from_settings(ctx, snippet_tokens={"font.ui.prefer": "Segoe UI"})
    assert override["font.ui.prefer"] == "Segoe UI"

    ctx.settings.set(key, "Font from another PC")
    assert ctx.settings.get(key) == "Font from another PC"
    assert theme.tokens["font.sans"] == QApplication.font().families()[0] == "Inter"
    ctx.settings.set(key, "Segoe UI")
    ctx.settings.reset(key)
    assert theme.tokens["font.sans"] == QApplication.font().families()[0] == "Inter"


def test_cjk_matches_clay_without_overriding_manual_or_explicit_theme_fonts(themed, monkeypatch):
    from qcs.app.style.themes import ThemeSpec

    installed = [
        "Arial",
        "Inter",
        "Noto Sans TC",
        "IBM Plex Sans TC",
        "Microsoft JhengHei",
        "PMingLiU",
    ]
    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda *_: installed))
    traditional = QFontDatabase.WritingSystem.TraditionalChinese
    monkeypatch.setattr(
        QFontDatabase,
        "writingSystems",
        staticmethod(lambda family: [traditional] if family == "Microsoft JhengHei" else []),
    )
    ctx, theme = themed
    ctx.services["screen_scale"] = 1.75  # 一般縮放；100% 另有規則
    ctx.settings.set("appearance.motion", "off")
    ctx.settings.set("appearance.font_ui", "Arial")
    blank = ThemeSpec("plain", "dark", builtin=False)
    for expected in ("Noto Sans TC", "IBM Plex Sans TC"):
        for spec in (
            engine.BUILTIN_THEMES["clay-dark"],
            engine.BUILTIN_THEMES["studio-light"],
            blank,
        ):
            tokens = theme.preview_tokens(spec)
            assert tokens["font.ui"] == "Arial"
            assert tokens["font.cjk"] == tokens["font.cjk.serif"] == expected
        installed.remove(expected)
    explicit = ThemeSpec(
        "custom",
        "dark",
        builtin=False,
        overrides={
            "font.cjk.prefer": "Missing, Microsoft JhengHei",
            "font.cjk.serif.prefer": "PMingLiU",
        },
    )
    tokens = theme.preview_tokens(explicit)
    assert tokens["font.cjk"] == "Microsoft JhengHei"
    assert tokens["font.cjk.serif"] == "PMingLiU"
    installed.append("Noto Sans TC")
    ctx.settings.set("appearance.font_ui", "Microsoft JhengHei")
    assert theme.preview_tokens(blank)["font.cjk"] == "Microsoft JhengHei"
    assert theme.preview_tokens(engine.BUILTIN_THEMES["clay-dark"])["font.cjk"] == "Noto Sans TC"


def crisp_fonts(monkeypatch, *installed: str) -> None:
    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda *_: list(installed)))
    traditional = QFontDatabase.WritingSystem.TraditionalChinese
    chinese = ("Noto Sans TC", "Microsoft JhengHei UI")
    monkeypatch.setattr(
        QFontDatabase,
        "writingSystems",
        staticmethod(lambda family: [traditional] if family in chinese else []),
    )


@pytest.mark.parametrize("theme_id", ["studio-light", "clay-dark", "emerald-dark"])
def test_chinese_uses_the_hinted_system_font_only_at_100_percent(
    themed, monkeypatch, theme_id
) -> None:
    """Noto Sans TC 沒有為小字調過筆畫：100% 縮放時一橫會攤成兩列灰色，看起來糊。微軟正黑體有調過。"""
    crisp_fonts(monkeypatch, "Noto Sans TC", "Microsoft JhengHei UI", "Inter", "SF Pro Text")
    spec = engine.BUILTIN_THEMES[theme_id]
    for scale, expected in (
        (1.0, "Microsoft JhengHei UI"),
        (1.25, "Noto Sans TC"),
        (1.75, "Noto Sans TC"),
    ):
        themed.ctx.services["screen_scale"] = scale
        tokens = engine.tokens_from_settings(themed.ctx, spec)
        assert tokens["font.cjk"] == tokens["font.cjk.serif"] == expected, scale
        assert tokens["font.ui"] == expected


def test_100_percent_keeps_noto_when_there_is_nothing_sharper(themed, monkeypatch) -> None:
    crisp_fonts(monkeypatch, "Noto Sans TC", "Segoe UI")
    themed.ctx.services["screen_scale"] = 1.0
    assert engine.tokens_from_settings(themed.ctx)["font.cjk"] == "Noto Sans TC"


def test_100_percent_respects_a_chosen_font_and_custom_themes(themed, monkeypatch) -> None:
    from qcs.app.style.themes import ThemeSpec

    crisp_fonts(monkeypatch, "Noto Sans TC", "Microsoft JhengHei UI")
    themed.ctx.services["screen_scale"] = 1.0
    own = ThemeSpec("own", "dark", builtin=False, overrides={"font.cjk.prefer": "Noto Sans TC"})
    assert engine.tokens_from_settings(themed.ctx, own)["font.cjk"] == "Noto Sans TC"
    snippet = {"font.cjk.prefer": "Noto Sans TC"}
    assert engine.tokens_from_settings(themed.ctx, None, snippet)["font.cjk"] == "Noto Sans TC"

    themed.ctx.settings.set("appearance.font_ui", "Noto Sans TC")  # 自己選的就一直用它
    tokens = engine.tokens_from_settings(themed.ctx, engine.BUILTIN_THEMES["clay-dark"])
    assert tokens["font.ui"] == tokens["font.cjk"] == "Noto Sans TC"
