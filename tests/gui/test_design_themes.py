"""風格主題：由命令面板搜尋、套用、儲存和下次啟動的預覽使用同一個主題代號。"""

from __future__ import annotations

import json

import pytest

from qcs.app.style.themes import BUILTIN_THEMES
from qcs.gui.commands.palette import rank_commands
from qcs.gui.early import splash_tokens

INSPIRATIONS = {
    "aurum-dark": "Lamborghini",
    "sable-dark": "Bugatti",
    "rosso-dark": "Ferrari",
    "apex-dark": "BMW M",
    "cove-light": "Perplexity",
    "folio-light": "OpenAI",
    "halo-light": "Gemini",
    "tide-light": "DeepSeek",
    "tide-dark": "DeepSeek Harness",
}


def test_design_commands_persist_without_overwriting_manual_radius(themed) -> None:
    ctx, engine = themed
    settings = ctx.settings
    settings.set("appearance.motion", "off")
    settings.set("appearance.radius_mode", "manual")
    settings.set("appearance.radius", 13)
    for theme_id, query in INSPIRATIONS.items():
        command = "view.theme_" + theme_id.replace("-", "_")
        assert rank_commands(ctx, query)[0].id == command
        assert ctx.run_command(command)
        spec = BUILTIN_THEMES[theme_id]
        assert settings.get("appearance.theme") == theme_id
        assert engine.tokens["color.accent"] == spec.overrides["color.accent"]
        assert engine.tokens["radius.lg"] == 13
        values = json.loads(ctx.paths.settings_file.read_text(encoding="utf-8"))["values"]
        assert values["appearance.theme"] == theme_id
        splash = splash_tokens(ctx.paths, values)
        for key in ("color.bg", "color.text", "color.accent"):
            assert splash[key] == engine.tokens[key]
    settings.set("appearance.radius_mode", "theme")
    for theme_id in INSPIRATIONS:
        settings.set("appearance.theme", theme_id)
        for key in ("radius.lg", "radius.tab", "radius.pill"):
            assert engine.tokens[key] == BUILTIN_THEMES[theme_id].overrides[key]
    settings.set("appearance.radius_mode", "manual")
    assert engine.tokens["radius.lg"] == settings.get("appearance.radius") == 13
    settings.set("appearance.theme", "tide-light")
    for expected in ("tide-dark", "tide-light"):
        assert ctx.run_command("view.toggle_theme")
        assert settings.get("appearance.theme") == expected
        assert engine.tokens["radius.lg"] == 13


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_original_search_terms_still_find_the_renamed_themes(ctx, language: str) -> None:
    ctx.catalog.load(language)
    for query, theme_id in (
        ("曜金", "aurum-dark"),
        ("Aurum", "aurum-dark"),
        ("DeepSeek", "tide-light"),
        ("DeepSeek Harness", "tide-dark"),
        ("Harness", "tide-dark"),
    ):
        assert rank_commands(ctx, query)[0].id == "view.theme_" + theme_id.replace("-", "_")
