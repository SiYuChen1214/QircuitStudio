"""樣式片段的純邏輯（不需要 Qt）：掃描、驗證、權杖合併、{{權杖}} 替換、建立範例。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qcs.app.style.snippets import (
    STARTER_QSS,
    STARTER_TOKENS,
    Snippet,
    SnippetError,
    clean_name,
    create_snippet,
    kind_of,
    merged_token_overrides,
    parse_token_snippet,
    read_snippet,
    render_snippet_qss,
    scan_snippets,
)
from qcs.app.style.tokens import build_tokens


def write(folder: Path, name: str, text: str | bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text, encoding="utf-8")
    return path


# ── 判斷檔案種類 ─────────────────────────────────────────
@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("cards.qss", "qss"),
        ("CARDS.QSS", "qss"),
        ("gates.tokens.json", "tokens"),
        ("Gates.Tokens.JSON", "tokens"),
        ("notes.txt", None),
        ("settings.json", None),  # 一般 JSON 不是權杖片段
        (".hidden.qss", None),
        ("~backup.qss", None),
        ("cards.qss~", None),
        ("cards.qss.tmp", None),
        ("cards.qss.bak", None),
        ("cards.qss.swp", None),
    ],
)
def test_kind_of(filename: str, expected) -> None:
    assert kind_of(filename) == expected


# ── 權杖片段 ─────────────────────────────────────────────
def test_token_snippet_accepts_strings_and_numbers() -> None:
    assert parse_token_snippet('{"gate.pauli": "#e05a47", "radius.gate": 10, "x": 1.5}') == {
        "gate.pauli": "#e05a47",
        "radius.gate": 10,
        "x": 1.5,
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("radius.md", '"abc"'),
        ("font.size.base", "0"),
        ("space.2", '"12px"'),
        ("font.ui", "32"),
        ("gate.pauli", "23"),
        ("glass.hover", "1"),
        ("font.tracking", "1e999"),
        ("radius.lg", "999999999999"),
    ],
)
def test_wrong_token_type_identifies_the_key(key: str, value: str) -> None:
    with pytest.raises(SnippetError) as raised:
        parse_token_snippet(f'{{"{key}": {value}}}')
    assert key in str(raised.value)


def test_numeric_strings_and_custom_token_names_still_work() -> None:
    parsed = parse_token_snippet('{"radius.md":"9","_color.text":"hint","custom.key":1.5}')
    assert parsed == {"radius.md": "9", "custom.key": 1.5}


def test_empty_token_snippet_is_an_empty_object() -> None:
    assert parse_token_snippet("") == {} and parse_token_snippet("  \n ") == {}


def test_keys_starting_with_underscore_are_comments() -> None:
    parsed = parse_token_snippet(
        '{"_說明": "只是註解", "_gate.pauli": "#fff", "gate.clifford": "#000"}'
    )
    assert parsed == {"gate.clifford": "#000"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("{ 壞掉", "JSON"),
        ("[1, 2]", "物件"),
        ('"hello"', "物件"),
        ('{"a": true}', "文字或數字"),
        ('{"a": null}', "文字或數字"),
        ('{"a": {"b": 1}}', "文字或數字"),
        ('{"a": [1]}', "文字或數字"),
        ('{"": "x"}', "不為空"),
    ],
)
def test_bad_token_snippets_explain_themselves(text: str, expected: str) -> None:
    with pytest.raises(SnippetError, match=expected):
        parse_token_snippet(text)


def test_starter_files_are_valid_and_change_nothing() -> None:
    assert parse_token_snippet(STARTER_TOKENS) == {}  # 範例全是註解
    render_snippet_qss(STARTER_QSS, build_tokens("dark"))  # 範例裡的 {{權杖}} 都存在


# ── 讀檔 ────────────────────────────────────────────────
def test_read_snippet_handles_bom_from_notepad(tmp_path: Path) -> None:
    path = write(tmp_path, "a.qss", b"\xef\xbb\xbfQLabel { color: red; }")  # UTF-8 的 BOM
    snippet = read_snippet(path)
    assert not snippet.error and snippet.text.startswith("QLabel")


def test_read_snippet_reports_non_utf8(tmp_path: Path) -> None:
    path = write(tmp_path, "a.qss", "QLabel { /* 中文 */ }".encode("big5"))
    assert "UTF-8" in read_snippet(path).error


def test_read_snippet_reports_bad_tokens_without_raising(tmp_path: Path) -> None:
    snippet = read_snippet(write(tmp_path, "a.tokens.json", "{ nope"))
    assert snippet.kind == "tokens" and "JSON" in snippet.error and not snippet.tokens


def test_read_snippet_rejects_non_snippet_names(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="不是片段檔"):
        read_snippet(write(tmp_path, "a.txt", "x"))


# ── 掃描資料夾 ───────────────────────────────────────────
def test_scan_sorts_by_name_and_ignores_non_snippets(tmp_path: Path) -> None:
    for name in ("20-b.qss", "10-a.qss", "Z.tokens.json", "readme.txt", ".hidden.qss", "x.qss~"):
        write(tmp_path, name, "{}" if name.endswith(".json") else "")
    (tmp_path / "folder.qss").mkdir()  # 資料夾就算取名叫 .qss 也不是片段
    names = [s.name for s in scan_snippets(tmp_path)]
    assert names == ["10-a.qss", "20-b.qss", "Z.tokens.json"]


def test_scan_marks_enabled_from_the_settings_list(tmp_path: Path) -> None:
    write(tmp_path, "a.qss", "")
    write(tmp_path, "b.qss", "")
    snippets = scan_snippets(tmp_path, ["b.qss", "gone.qss"])
    assert {s.name: s.enabled for s in snippets} == {"a.qss": False, "b.qss": True}


def test_new_snippets_are_off_by_default(tmp_path: Path) -> None:
    write(tmp_path, "a.qss", "")
    assert not scan_snippets(tmp_path)[0].enabled


def test_scan_missing_folder(tmp_path: Path) -> None:
    assert scan_snippets(tmp_path / "nope") == []


def test_active_needs_enabled_and_no_error() -> None:
    p = Path("x")
    assert Snippet("a.qss", "qss", p, enabled=True).active
    assert not Snippet("a.qss", "qss", p, enabled=False).active
    assert not Snippet("a.qss", "qss", p, enabled=True, error="壞").active
    assert Snippet("my-cards.qss", "qss", p).title == "my-cards"
    assert Snippet("g.tokens.json", "tokens", p).title == "g"


# ── {{權杖}} 替換 ────────────────────────────────────────
def test_snippet_qss_placeholders_follow_the_theme() -> None:
    css = "QLabel { color: {{color.accent}}; background: {{color.bg}}; border-radius: {{radius.lg}}px; }"
    dark, light = build_tokens("dark"), build_tokens("light")
    assert dark["color.accent"] in render_snippet_qss(css, dark)
    assert render_snippet_qss(css, dark) != render_snippet_qss(css, light)


def test_unknown_token_in_a_snippet_is_a_plain_error() -> None:
    with pytest.raises(SnippetError, match=r"不存在的權杖「color\.nope」"):
        render_snippet_qss("a { color: {{color.nope}}; }", build_tokens())


def test_snippet_without_placeholders_is_unchanged() -> None:
    css = 'QLabel[qcsRole="heading"] { font-weight: 700; }'
    assert render_snippet_qss(css, build_tokens()) == css


# ── 權杖合併 ─────────────────────────────────────────────
def token_snippet(name: str, tokens: dict, **kw) -> Snippet:
    return Snippet(name, "tokens", Path(name), tokens=tokens, **kw)


def test_later_token_snippets_override_earlier_ones() -> None:
    merged = merged_token_overrides(
        [
            token_snippet("10.tokens.json", {"a": 1, "b": 1}, enabled=True),
            token_snippet("20.tokens.json", {"b": 2}, enabled=True),
        ]
    )
    assert merged == {"a": 1, "b": 2}


def test_disabled_and_broken_token_snippets_are_not_merged() -> None:
    merged = merged_token_overrides(
        [
            token_snippet("a.tokens.json", {"a": 1}, enabled=False),
            token_snippet("b.tokens.json", {"b": 1}, enabled=True, error="壞"),
            token_snippet("c.tokens.json", {"c": 1}, enabled=True),
            Snippet("d.qss", "qss", Path("d"), enabled=True),
        ]
    )
    assert merged == {"c": 1}


# ── 建立新片段 ───────────────────────────────────────────
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("my cards", "my-cards"),
        ("  圓角卡片  ", "圓角卡片"),
        ("a/b\\c", "a-b-c"),
        ("../../evil", "evil"),
        ("my.qss", "my"),
        ("my.tokens.json", "my"),
        ("a" * 200, "a" * 60),
        ("???", ""),
        ("", ""),
    ],
)
def test_clean_name(raw: str, expected: str) -> None:
    assert clean_name(raw) == expected


def test_create_snippet_writes_a_valid_starter_file(tmp_path: Path) -> None:
    folder = tmp_path / "snippets"  # 資料夾還不存在也要能建立
    qss = create_snippet(folder, "my cards", "qss")
    tokens = create_snippet(folder, "my gates", "tokens")
    assert (qss.name, tokens.name) == ("my-cards.qss", "my-gates.tokens.json")
    assert qss.read_text(encoding="utf-8") == STARTER_QSS
    assert not read_snippet(tokens).error and not read_snippet(qss).error


def test_create_snippet_never_overwrites(tmp_path: Path) -> None:
    first = create_snippet(tmp_path, "x", "qss")
    first.write_text("/* 我的修改 */", encoding="utf-8")
    second = create_snippet(tmp_path, "x", "qss")
    third = create_snippet(tmp_path, "x", "qss")
    assert (second.name, third.name) == ("x-2.qss", "x-3.qss")
    assert first.read_text(encoding="utf-8") == "/* 我的修改 */"


@pytest.mark.parametrize("raw", ["", "   ", "???", "../"])
def test_create_snippet_rejects_empty_names(tmp_path: Path, raw: str) -> None:
    with pytest.raises(SnippetError, match="名稱"):
        create_snippet(tmp_path, raw, "qss")
    assert not list(tmp_path.glob("*"))


def test_snippet_names_cannot_escape_the_folder(tmp_path: Path) -> None:
    folder = tmp_path / "snippets"
    path = create_snippet(folder, "../../outside", "qss")
    assert path.parent == folder and not (tmp_path / "outside.qss").exists()


# ── 設定 ────────────────────────────────────────────────
def test_enabled_list_setting(ctx) -> None:
    assert ctx.settings.get("style.snippets_enabled") == []
    ctx.settings.set("style.snippets_enabled", ["a.qss", "b.tokens.json"])
    saved = json.loads(ctx.paths.settings_file.read_text(encoding="utf-8"))["values"]
    assert saved["style.snippets_enabled"] == ["a.qss", "b.tokens.json"]
    for bad in ([1], ["a", None], "a.qss"):
        with pytest.raises(ValueError):
            ctx.settings.set("style.snippets_enabled", bad)
