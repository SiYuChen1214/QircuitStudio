"""最後套用的整份樣式表要驗證：路徑含特殊字元、基底壞掉時，片段狀態不能還顯示「已套用」。

實測發現：暫存路徑含大括號時 Qt 解析樣式表失敗（只印一行警告、整份丟掉），
片段管理卻還是顯示「已套用」。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qcs.gui.theme import engine
from qcs.gui.theme.qss_check import check_qss

pytestmark = pytest.mark.gui

# 實測（Qt 6）：不加引號時，單獨的 {、小括號、單引號、百分號會讓整份樣式表解析失敗
# （成對的 {x} 反而沒問題）；這些字元在 Windows 的資料夾名稱都合法，例如使用者名稱 O'Brien。
BAD_CHARS = {
    "open_brace": "{",
    "open_paren": "(",
    "close_paren": ")",
    "apostrophe": "'",
    "percent": "%",
}
BRACE_PATH = "C:/Users/some{one/AppData/Local/Temp/qcs-icons/chevron-down-aabbcc.png"
GOOD = "QPushButton#FinalProbe { background: #ff0000; border: none; }"


def put(gui, name: str, text: str) -> None:
    folder = gui.ctx.paths.snippets_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


@pytest.mark.parametrize("char", BAD_CHARS.values(), ids=BAD_CHARS.keys())
def test_qt_really_rejects_an_unquoted_path_with_these_characters_but_accepts_a_quoted_one(
    qapp, char
) -> None:
    """這個測試證明下面的測試有意義：不加引號會壞、加了引號才正常。"""
    path = f"C:/Users/a{char}b/AppData/x.png"
    assert check_qss(f"QComboBox::down-arrow {{ image: url({path}); }}").error
    assert not check_qss(f'QComboBox::down-arrow {{ image: url("{path}"); }}').error


def test_icon_path_with_special_characters_does_not_break_the_stylesheet(gui) -> None:
    """圖示路徑是權杖（樣式片段也能覆寫）；含 { 之類字元的路徑要能通過解析。"""
    put(gui, "icon.tokens.json", json.dumps({"icon.chevron-down": BRACE_PATH}))
    put(gui, "probe.qss", GOOD)
    gui.theme.set_snippet_enabled("icon.tokens.json", True)
    gui.theme.set_snippet_enabled("probe.qss", True)
    gui.theme.apply()
    assert gui.theme.tokens["icon.chevron-down"] == BRACE_PATH
    assert gui.theme.stylesheet_error == ""
    assert f'url("{BRACE_PATH}")' in gui.theme.stylesheet  # 加了引號
    probe = next(s for s in gui.theme.snippets if s.name == "probe.qss")
    assert probe.applied and not probe.error


def test_a_broken_base_stylesheet_marks_snippets_as_not_applied(gui, monkeypatch) -> None:
    """基底樣式表壞了（Qt 會把整份丟掉）：片段不能還顯示「已套用」，要說明原因。"""
    put(gui, "probe.qss", GOOD)
    gui.theme.set_snippet_enabled("probe.qss", True)
    gui.theme.apply()
    probe = next(s for s in gui.theme.snippets if s.name == "probe.qss")
    assert probe.applied  # 正常時有套用

    original = engine.render_qss
    monkeypatch.setattr(engine, "render_qss", lambda tpl, tokens: original(tpl, tokens) + "\n}}}\n")
    gui.ctx.settings.set("appearance.theme", "studio-dark")  # 觸發重新套用
    probe = next(s for s in gui.theme.snippets if s.name == "probe.qss")
    assert gui.theme.stylesheet_error
    assert not probe.applied and probe.error and "解析失敗" in probe.error


def test_a_good_stylesheet_has_no_error_for_every_builtin_theme(gui) -> None:
    for theme_id in gui.theme.themes():
        gui.ctx.settings.set("appearance.theme", theme_id)
        assert gui.theme.stylesheet_error == "", theme_id


def test_the_icon_png_exists_even_when_the_temp_path_has_unusual_characters(
    gui, tmp_path, monkeypatch
) -> None:
    weird = tmp_path / "a{b} c"
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(weird))
    path = Path(engine.chevron_icon_path("#123456"))
    assert path.is_file() and "{" in path.as_posix()
