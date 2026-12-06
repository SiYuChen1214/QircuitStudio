"""語言檔的完整性（階段 6 驗收：切換成英文後，介面上不會殘留中文）。

有兩組語言檔，規則一樣：
- `qcs/app/i18n/<語言>.json`：介面的字串表（選單、面板、對話框…）；
- `qcs/core/messages/<語言>.json`：程式產生的說明文字（錯誤訊息、提醒、匯出欄位、圖表標籤…）。
每種語言的鍵必須一模一樣、`{參數}` 一樣；英文檔裡不能有中文（語言的自稱除外）。
新增文字時，每個語言檔都要加；漏了這裡就會失敗。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from qcs.app.i18n import DEFAULT_LANGUAGE, Catalog, available_languages
from qcs.app.i18n import catalog as catalog_module
from qcs.core import messages
from qcs.core.messages import lmsg

CATALOGS = {
    "app": Path(catalog_module.__file__).parent,
    "messages": Path(messages.__file__).parent,
}
CJK = re.compile(r"[　-〿一-鿿＀-￯]")
PLACEHOLDER = re.compile(r"\{(\w+)\}")
# 語言的自稱：每種語言都用它自己的文字寫（和目前的介面語言無關）
AUTONYMS = {"setting.ui.language.choice.zh_TW"}


def load(catalog: str, language: str) -> dict[str, str]:
    return json.loads((CATALOGS[catalog] / f"{language}.json").read_text(encoding="utf-8"))


LANGUAGES = available_languages()
OTHERS = [lang for lang in LANGUAGES if lang != DEFAULT_LANGUAGE]
CASES = [(catalog, lang) for catalog in CATALOGS for lang in OTHERS]


def test_the_default_language_and_english_exist() -> None:
    assert LANGUAGES[0] == DEFAULT_LANGUAGE == "zh_TW"
    assert "en" in LANGUAGES
    assert messages.available_languages() == LANGUAGES  # 兩組語言檔的語言一致


@pytest.mark.parametrize(("catalog", "language"), CASES)
def test_every_language_has_exactly_the_same_keys(catalog, language) -> None:
    base, other = load(catalog, DEFAULT_LANGUAGE), load(catalog, language)
    missing = sorted(set(base) - set(other))
    extra = sorted(set(other) - set(base))
    assert not missing, f"{catalog}/{language} 少了這些鍵：{missing[:10]}（共 {len(missing)} 個）"
    assert not extra, f"{catalog}/{language} 多了這些鍵：{extra[:10]}（共 {len(extra)} 個）"


@pytest.mark.parametrize(("catalog", "language"), CASES)
def test_placeholders_match_the_default_language(catalog, language) -> None:
    base, other = load(catalog, DEFAULT_LANGUAGE), load(catalog, language)
    bad = {
        key: (sorted(PLACEHOLDER.findall(base[key])), sorted(PLACEHOLDER.findall(other[key])))
        for key in base
        if key in other
        and set(PLACEHOLDER.findall(base[key])) != set(PLACEHOLDER.findall(other[key]))
    }
    assert not bad, f"參數不一致：{dict(list(bad.items())[:5])}"


@pytest.mark.parametrize(("catalog", "language"), CASES)
def test_no_empty_strings(catalog, language) -> None:
    empty = [k for k, v in load(catalog, language).items() if v == ""]  # 只有空白的（分隔符）可以
    assert empty == []


@pytest.mark.parametrize("catalog", CATALOGS)
def test_english_has_no_chinese_left(catalog) -> None:
    left = {k: v for k, v in load(catalog, "en").items() if CJK.search(v) and k not in AUTONYMS}
    assert not left, (
        f"{catalog} 的英文檔裡還有中文：{dict(list(left.items())[:5])}（共 {len(left)} 個）"
    )


def test_message_keys_do_not_collide_with_interface_keys() -> None:
    """兩組鍵放在同一個命名空間時不能撞名（外掛或測試可能同時查兩邊）。"""
    assert not set(load("app", DEFAULT_LANGUAGE)) & set(load("messages", DEFAULT_LANGUAGE))


def test_every_message_key_used_in_the_source_exists() -> None:
    """程式裡寫的 lmsg("鍵") 都有對應的文字（打錯鍵的話使用者會看到鍵本身）。"""
    root = Path(__file__).resolve().parents[2] / "qcs"
    keys = set(load("messages", DEFAULT_LANGUAGE))
    used = {}
    pattern = re.compile(r"""lmsg\(\s*["']([^"']+)["']""")
    for py in root.rglob("*.py"):
        for key in pattern.findall(py.read_text(encoding="utf-8")):
            used.setdefault(key, py.name)
    missing = {k: f for k, f in used.items() if k not in keys}
    assert not missing, f"找不到訊息鍵：{missing}"


def test_the_language_setting_offers_exactly_the_available_languages(ctx) -> None:
    spec = ctx.setting_specs.get("ui.language")
    assert spec.choices == LANGUAGES and spec.requires_restart
    for code in LANGUAGES:  # 每個選項都有顯示名稱（語言的自稱）
        assert ctx.catalog.has(f"setting.ui.language.choice.{code}")


def test_switching_language_changes_the_text_and_keeps_plugin_strings() -> None:
    cat = Catalog("zh_TW")
    assert cat.tr("cmd.edit.undo") == "復原"
    cat.add({"myplugin.hello": "你好"})
    cat.load("en")
    assert cat.language == "en" and cat.tr("cmd.edit.undo") == "Undo"
    assert cat.tr("myplugin.hello") == "你好"  # 外掛的字串換語言後還在
    assert cat.tr("status.qubits", qubits=3) == "Qubits: 3"


def test_an_unknown_language_falls_back_to_the_default() -> None:
    cat = Catalog("klingon")
    assert cat.language == DEFAULT_LANGUAGE and cat.tr("cmd.edit.undo") == "復原"


def test_startup_applies_the_language_setting(paths) -> None:
    from qcs.app.settings import SETTINGS_FORMAT_VERSION
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context

    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": SETTINGS_FORMAT_VERSION, "values": {"ui.language": "en"}}),
        encoding="utf-8",
    )
    ctx, _host = build_context(paths, gui=False)
    load_user_data(ctx)
    assert ctx.catalog.language == "en" and ctx.tr("cmd.file.quit") == "Quit"
    assert messages.language() == "en"  # 錯誤訊息也跟著換
    from qcs.core.expr import evaluate

    with pytest.raises(ValueError, match="cannot be empty"):
        evaluate("")


def test_lmsg_formats_parameters_and_falls_back() -> None:
    messages.set_language("en")
    assert lmsg("core.sim.scan.01", name="p9") == 'Unknown noise strength "p9"'
    messages.set_language("zh_TW")
    assert lmsg("core.sim.scan.01", name="p9") == "不認得的雜訊強度「p9」"
    assert lmsg("no.such.key") == "no.such.key"  # 找不到：回傳鍵本身
    assert lmsg("core.sim.scan.01") == "不認得的雜訊強度「{name}」"  # 參數不齊全：不會當掉
    messages.set_language("klingon")  # 不認得的語言：用預設
    assert messages.language() == DEFAULT_LANGUAGE


def test_the_worker_environment_carries_the_language(monkeypatch) -> None:
    """spawn 出來的工作行程沒有 set_language：靠環境變數 QCS_LANGUAGE 沿用。"""
    messages.set_language("en")
    import os

    assert os.environ[messages.ENV_VAR] == "en"
    monkeypatch.setattr(messages, "_language", None)  # 像一個新行程：只有環境變數
    assert messages.language() == "en"


def test_a_spawned_worker_process_uses_the_same_language() -> None:
    """工作行程（spawn）是全新的 Python：語言靠環境變數沿用，它丟出的錯誤訊息也是同一種語言。"""
    from qcs.core.sim.worker import WorkerProcess

    messages.set_language("en")
    worker = WorkerProcess()
    try:
        assert worker.run_blocking("qcs.core.messages:language", ()) == "en"
    finally:
        worker.stop()
