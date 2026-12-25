"""《擴充指南》的樣式片段是公開 API：選擇器與權杖要和程式一致，範例要真的能用。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from qcs.app.style.snippets import (
    STARTER_QSS,
    STARTER_TOKENS,
    parse_token_snippet,
    render_snippet_qss,
)
from qcs.app.style.themes import BUILTIN_THEMES
from qcs.app.style.tokens import build_tokens
from qcs.gui.panels.gate_palette import CATEGORY_ORDER
from qcs.gui.theme.qss_check import check_qss

ROOT = Path(__file__).resolve().parents[2]
GUIDE = (ROOT / "docs" / "擴充指南.md").read_text(encoding="utf-8")
GUIDE = GUIDE[GUIDE.index("\n## 樣式片段") : GUIDE.index("\n## 外掛")]
TEMPLATE = (ROOT / "qcs" / "gui" / "theme" / "base.qss.tpl").read_text(encoding="utf-8")
TEMPLATE_NO_COMMENTS = re.sub(r"/\*.*?\*/", "", TEMPLATE, flags=re.DOTALL)
GATE_VARIANT = re.compile(r"gate\.\w+\.(hi|lo|on)")
TOKEN_PREFIXES = ("color.", "glass.", "gate.", "font.", "radius.", "space.", "motion.", "theme.")


def all_token_names() -> set[str]:
    return set(build_tokens("dark"))


# ── 選擇器 ──────────────────────────────────────────────
# QtAds 與 Qt 內部的元件名稱，不是我們設定的 objectName，不屬於公開的選擇器約定
INTERNAL_IDS = {"tabsContainerWidget", "tabCloseButton", "dockWidgetScrollArea"}


def test_every_object_name_in_the_template_is_documented() -> None:
    ids = set(re.findall(r"#([A-Za-z][A-Za-z0-9_]*)", TEMPLATE_NO_COMMENTS)) - INTERNAL_IDS
    assert ids, "沒有抓到任何 #名稱，正規表示式可能壞了"
    missing = sorted(i for i in ids if f"#{i}" not in GUIDE)
    assert not missing, f"指南沒有說明這些元件名稱：{missing}"


def test_every_qcs_property_value_in_the_template_is_documented() -> None:
    pairs = set(re.findall(r"\[(qcs[A-Za-z]+)=\"([^\"]+)\"\]", TEMPLATE_NO_COMMENTS))
    assert len(pairs) >= 10
    missing = sorted(
        f'{name}="{value}"' for name, value in pairs if f'{name}="{value}"' not in GUIDE
    )
    assert not missing, f"指南沒有說明這些屬性選擇器：{missing}"
    bare = set(re.findall(r"\[(qcs[A-Za-z]+)\]", TEMPLATE_NO_COMMENTS))
    assert all(f"[{name}]" in GUIDE for name in bare), bare


def test_gate_categories_in_the_guide_match_the_palette() -> None:
    for category in CATEGORY_ORDER:
        assert f"`{category}`" in GUIDE, category


# ── 權杖 ────────────────────────────────────────────────
def test_every_token_named_in_the_guide_exists() -> None:
    names = {t for t in re.findall(r"`([a-z0-9.\-]+)`", GUIDE) if t.startswith(TOKEN_PREFIXES)}
    assert len(names) > 40
    # `.hi`、`.on` 之類的後綴說明不是完整名稱，上面的正規表示式不會抓到
    unknown = sorted(n for n in names if n not in all_token_names())
    assert not unknown, f"指南提到了不存在的權杖：{unknown}"


def test_every_token_is_documented() -> None:
    required = {k for k in all_token_names() if not GATE_VARIANT.fullmatch(k)}
    missing = sorted(k for k in required if f"`{k}`" not in GUIDE)
    assert not missing, f"指南沒有說明這些權杖：{missing}"
    for suffix in (".hi", ".lo", ".on"):
        assert f"`{suffix}`" in GUIDE or f"（{suffix[1:]}" in GUIDE or suffix in GUIDE


def test_token_names_used_by_the_circuit_canvas_exist() -> None:
    """畫布讀的權杖，使用者在 .tokens.json 裡覆寫才有效。指南舉例的 radius.md 就是其中之一。"""
    canvas = (ROOT / "qcs" / "gui" / "canvas" / "scene.py").read_text(encoding="utf-8")
    used = set(re.findall(r'tokens\["([a-z0-9.\-]+)"\]', canvas))
    assert "radius.md" in used and used <= all_token_names()


# ── 範例 ────────────────────────────────────────────────
def code_blocks(language: str) -> list[str]:
    return re.findall(rf"```{language}\n(.*?)```", GUIDE, flags=re.DOTALL)


def test_the_guide_has_examples() -> None:
    assert len(code_blocks("qss")) >= 5 and len(code_blocks("json")) >= 1


@pytest.mark.parametrize("theme_id", list(BUILTIN_THEMES))
def test_every_qss_example_renders_and_parses_in_every_theme(qapp, theme_id: str) -> None:
    spec = BUILTIN_THEMES[theme_id]
    tokens = build_tokens(spec.mode, contrast=spec.contrast, surface=spec.surface)
    for block in code_blocks("qss"):
        rendered = render_snippet_qss(block, tokens)
        result = check_qss(rendered)
        assert not result.error and not result.warnings, (block, result)
        assert "{{" not in rendered


def test_every_json_example_is_a_valid_token_snippet_with_known_names() -> None:
    for block in code_blocks("json"):
        tokens = parse_token_snippet(block)
        assert tokens
        unknown = set(tokens) - all_token_names()
        assert not unknown, f"範例用了不存在的權杖：{unknown}"


def test_starter_files_use_only_documented_tokens() -> None:
    placeholders = set(re.findall(r"\{\{\s*([\w.\-]+)\s*\}\}", STARTER_QSS))
    assert placeholders <= all_token_names()
    commented = {k.lstrip("_") for k in re.findall(r'"(_[^"]+)"\s*:', STARTER_TOKENS)} - {
        "說明",
        "範例",
    }
    assert (
        commented and commented <= all_token_names()
    )  # 範例裡被註解掉的權杖，拿掉底線就要真的有效


def test_guide_documents_the_safety_net() -> None:
    for phrase in ("安全模式", "Shift", "停用全部", "預設是關的", "存檔"):
        assert phrase in GUIDE, phrase
