"""樣式片段：套用、驗證、存檔即時套用、安全模式、管理視窗與命令。"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QPushButton

from qcs.app.style.snippets import STARTER_QSS
from qcs.gui.canvas.view import CircuitView
from qcs.gui.commands.palette import rank_commands
from qcs.gui.dialogs import snippets_dialog
from qcs.gui.dialogs.snippets_dialog import COL_ON, COL_STATUS, SnippetsDialog
from qcs.gui.theme.qss_check import check_qss
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui

GOOD = "QPushButton#SnippetProbe { background: #ff0000; border: none; }"
BROKEN = "QPushButton#SnippetProbe { background: #00ff00;"  # 少了 }


@pytest.fixture
def styles(themed):
    # 比對實際畫出的顏色時只看穩定畫面，避免讀到換主題的淡入中間色。
    themed.ctx.settings.set("appearance.motion", "off")
    return themed


def put(gui, name: str, text: str) -> Path:
    folder = gui.ctx.paths.snippets_dir
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def enable(gui, *names: str) -> None:
    for name in names:
        gui.theme.set_snippet_enabled(name, True)


def probe_color(qapp, qtbot, button: QPushButton) -> tuple[int, int, int]:
    """元件實際畫出來的顏色（不是看樣式表的字串）。"""
    qapp.processEvents()
    image = button.grab().toImage()
    c = image.pixelColor(image.width() // 2, 3)
    return c.red(), c.green(), c.blue()


@pytest.fixture
def probe(qtbot) -> QPushButton:
    button = QPushButton("probe")
    button.setObjectName("SnippetProbe")
    button.resize(80, 30)
    qtbot.addWidget(button)
    button.show()
    return button


def close_message_boxes(widget) -> list[str]:
    texts = []
    for box in widget.findChildren(QMessageBox):
        texts.append(box.informativeText())
        box.close()
    return texts


# ── QSS 語法檢查 ─────────────────────────────────────────
@pytest.mark.parametrize(
    ("css", "has_error", "warnings"),
    [
        ("QLabel { color: #f00; }", False, 0),
        ("", False, 0),
        ("   \n  ", False, 0),
        ("QLabel { color: #f00;", True, 0),  # 少了 }
        ("QLabel { color: red; } }", True, 0),  # 多了 }
        ("QLabel { colour: red; }", False, 1),  # 拼錯的屬性：警告，仍可套用
        ("QLabel { colour: red; } QPushButton { backgroud: red; }", False, 2),
        ("QLabel { colour: red; } QPushButton { colour: red; }", False, 1),  # 同一個屬性只報一次
    ],
)
def test_check_qss(qapp, css: str, has_error: bool, warnings: int) -> None:
    result = check_qss(css)
    assert bool(result.error) == has_error
    assert len(result.warnings) == warnings


def test_check_qss_is_not_polluted_by_the_app_stylesheet(qapp) -> None:
    """暫時的元件也會套用整個應用程式的樣式表；別的片段拼錯的屬性不能算到這一個頭上。"""
    good = 'QLabel[qcsRole="heading"] { color: #123456; }'
    old = qapp.styleSheet()
    qapp.setStyleSheet("QLabel { colour: red; }")  # 另一個已套用、拼錯屬性的片段
    try:
        assert check_qss(good).warnings == []
        assert check_qss(good + " QLabel { colour: blue; }").warnings == [
            "不認得的屬性「colour」（是不是拼錯了？）。"
        ]  # 這個片段自己也拼錯同一個屬性，仍然抓得到
        assert check_qss("QLabel { color: red;").error  # 語法錯誤照樣抓得到
    finally:
        qapp.setStyleSheet(old)


def test_a_good_snippet_gets_no_warning_when_a_misspelled_one_is_also_applied(styles) -> None:
    put(styles, "10-good.qss", 'QLabel[qcsRole="heading"] { color: #123456; }')
    put(styles, "20-typo.qss", "QLabel { colour: red; }")
    put(styles, "30-good.qss", 'QPushButton[qcsRole="segment"] { color: #123456; }')
    enable(styles, "10-good.qss", "20-typo.qss", "30-good.qss")
    styles.theme.apply()  # 再套用一次：這時應用程式樣式表裡已經有拼錯的那一條
    good1, typo, good2 = styles.theme.snippets
    assert good1.warnings == [] and good2.warnings == []
    assert len(typo.warnings) == 1 and "colour" in typo.warnings[0]


def test_check_qss_restores_the_qt_message_handler(qapp) -> None:
    from PySide6.QtCore import qInstallMessageHandler

    seen: list[str] = []
    previous = qInstallMessageHandler(lambda _k, _c, m: seen.append(m))
    try:
        check_qss("QLabel { color: #f00;")  # 檢查內部會攔下警告，結束後要還給原本的處理器
        from PySide6.QtCore import qWarning

        qWarning("after-check")
        assert "after-check" in seen and not any("Could not parse" in m for m in seen)
    finally:
        qInstallMessageHandler(previous)


# ── 套用 ────────────────────────────────────────────────
def test_enabled_qss_snippet_is_appended_after_the_base_style(styles, qapp) -> None:
    base = styles.theme.stylesheet
    put(styles, "mine.qss", GOOD)
    styles.theme.apply()
    assert styles.theme.stylesheet == base  # 還沒開：新放進資料夾的片段預設是關的
    enable(styles, "mine.qss")
    sheet = qapp.styleSheet()
    assert sheet.startswith(base) and sheet.rstrip().endswith(GOOD)
    assert "/* 樣式片段：mine.qss */" in sheet
    assert styles.theme.snippets[0].applied


def test_snippet_really_changes_the_widgets_and_turning_it_off_restores_them(
    styles, qapp, qtbot, probe
) -> None:
    before = probe_color(qapp, qtbot, probe)
    assert before != (255, 0, 0)
    put(styles, "mine.qss", GOOD)
    enable(styles, "mine.qss")
    assert probe_color(qapp, qtbot, probe) == (255, 0, 0)
    styles.theme.set_snippet_enabled("mine.qss", False)
    assert probe_color(qapp, qtbot, probe) == before


def test_later_snippets_override_earlier_ones(styles, qapp, qtbot, probe) -> None:
    put(styles, "10-a.qss", GOOD)
    put(styles, "20-b.qss", GOOD.replace("#ff0000", "#0000ff"))
    enable(styles, "10-a.qss", "20-b.qss")
    assert probe_color(qapp, qtbot, probe) == (0, 0, 255)


def test_placeholders_follow_the_theme(styles, qapp) -> None:
    put(styles, "accent.qss", "QLabel { color: {{color.accent}}; }")
    enable(styles, "accent.qss")
    first = styles.theme.tokens["color.accent"]
    assert f"color: {first};" in qapp.styleSheet()
    styles.ctx.settings.set("appearance.accent", "#2ec4b6")
    second = styles.theme.tokens["color.accent"]
    assert second != first and f"color: {second};" in qapp.styleSheet()


def test_motion_change_updates_a_snippet_that_uses_the_duration(styles, qapp) -> None:
    put(styles, "timing.qss", "QLabel#MotionProbe { min-width: {{motion.fast}}px; }")
    enable(styles, "timing.qss")
    first = qapp.styleSheet()
    assert "QLabel#MotionProbe { min-width: 0px; }" in first
    styles.ctx.settings.set("appearance.motion", "on")
    duration = styles.theme.tokens["motion.fast"]
    assert duration > 0
    assert f"QLabel#MotionProbe {{ min-width: {duration}px; }}" in qapp.styleSheet()


def test_snippet_survives_theme_switches(styles, qapp, qtbot, probe) -> None:
    put(styles, "mine.qss", GOOD)
    enable(styles, "mine.qss")
    for theme_id in ("dark", "paper", "high-contrast-light", "light"):
        styles.ctx.settings.set("appearance.theme", theme_id)
        assert probe_color(qapp, qtbot, probe) == (255, 0, 0), theme_id


# ── 壞片段不拖累別人 ─────────────────────────────────────
def test_broken_snippet_is_skipped_and_good_ones_still_work(styles, qapp, qtbot, probe) -> None:
    """Qt 遇到語法錯誤會把「壞處之後」的規則全丟掉，所以每個片段要單獨驗證。"""
    base = styles.theme.stylesheet
    put(styles, "10-bad.qss", BROKEN)
    put(styles, "20-good.qss", GOOD)
    enable(styles, "10-bad.qss", "20-good.qss")
    bad, good = styles.theme.snippets
    assert bad.error and not bad.applied and good.applied and not good.error
    assert qapp.styleSheet().startswith(base)  # 基底樣式完整
    assert BROKEN not in qapp.styleSheet()
    assert probe_color(qapp, qtbot, probe) == (255, 0, 0)  # 壞片段後面的好片段照樣生效


def test_problem_is_reported_once_until_it_changes_or_is_fixed(styles) -> None:
    problems: list[tuple[str, str]] = []
    styles.theme.snippet_problem.connect(lambda n, m: problems.append((n, m)))
    path = put(styles, "bad.qss", BROKEN)
    enable(styles, "bad.qss")
    assert [n for n, _ in problems] == ["bad.qss"] and "語法" in problems[0][1]
    styles.theme.apply()
    styles.ctx.settings.set("appearance.radius", 8)  # 別的設定改變也會重新套用，不重複提醒
    assert len(problems) == 1
    path.write_text(GOOD, encoding="utf-8")  # 修好
    styles.theme.apply()
    assert not styles.theme.snippets[0].error and len(problems) == 1
    path.write_text(BROKEN, encoding="utf-8")  # 又壞了：再提醒一次
    styles.theme.apply()
    assert len(problems) == 2


def test_disabled_broken_snippet_is_not_reported(styles) -> None:
    problems: list = []
    styles.theme.snippet_problem.connect(lambda n, m: problems.append(n))
    put(styles, "bad.qss", BROKEN)
    styles.theme.apply()
    # 沒開的片段不驗證、也不打擾使用者（開了才檢查，這樣每次存檔不會白做工）
    assert not styles.theme.snippets[0].error and not problems
    enable(styles, "bad.qss")
    assert styles.theme.snippets[0].error and len(problems) == 1


def test_problem_shows_in_the_status_bar_not_a_dialog(gui) -> None:
    put(gui, "bad.qss", BROKEN)
    enable(gui, "bad.qss")
    message = gui.window.statusBar().currentMessage()
    assert "bad.qss" in message and "已略過" in message


def test_unknown_token_placeholder_is_a_plain_error(styles, qapp) -> None:
    base = styles.theme.stylesheet
    put(styles, "typo.qss", "QLabel { color: {{color.acent}}; }")
    enable(styles, "typo.qss")
    snippet = styles.theme.snippets[0]
    assert "color.acent" in snippet.error and not snippet.applied
    assert qapp.styleSheet() == base


def test_misspelled_property_is_applied_with_a_warning(styles) -> None:
    put(styles, "typo.qss", "QLabel { colour: red; }")
    enable(styles, "typo.qss")
    snippet = styles.theme.snippets[0]
    assert snippet.applied and not snippet.error and "colour" in snippet.warnings[0]


def test_non_utf8_snippet_is_reported(styles) -> None:
    path = styles.ctx.paths.snippets_dir / "big5.qss"
    path.write_bytes("QLabel { /* 中文 */ }".encode("big5"))
    enable(styles, "big5.qss")
    assert "UTF-8" in styles.theme.snippets[0].error


# ── 權杖片段 ─────────────────────────────────────────────
def test_bad_metric_at_startup_leaves_other_snippets_active(qapp, qtbot, paths) -> None:
    folder = paths.snippets_dir
    folder.mkdir(parents=True, exist_ok=True)
    names = ["10-good.tokens.json", "20-bad.tokens.json"]
    (folder / names[0]).write_text('{"radius.md": 8}', encoding="utf-8")
    (folder / names[1]).write_text('{"radius.md":"abc","gate.pauli":"#112233"}', encoding="utf-8")
    paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"style.snippets_enabled": names}}),
        encoding="utf-8",
    )
    gui = make_gui(qapp, qtbot, paths)
    good, bad = gui.theme.snippets
    assert good.applied and bad.enabled and not bad.applied
    assert gui.theme.tokens["radius.md"] == 8 and gui.theme.tokens["gate.pauli"] != "#112233"
    message = gui.window.statusBar().currentMessage()
    assert names[1] in message and "radius.md" in message
    assert gui.ctx.settings.get("style.snippets_enabled") == names


@pytest.mark.parametrize(
    ("key", "invalid"),
    [
        ("gate.pauli", "notacolor"),
        ("color.accent", "#zzzzzz"),
        ("glass.hover", "rgba(1,2,3)"),
        ("glass.fill", "rgba(2222, 0, 0, 42%)"),
    ],
)
def test_bad_color_is_skipped_as_a_unit_then_recovers(styles, dialog, key, invalid) -> None:
    before = styles.theme.tokens["radius.md"]
    path = put(styles, "color.tokens.json", json.dumps({key: invalid, "radius.md": 35}))
    styles.theme.apply()
    problems = []
    styles.theme.snippet_problem.connect(lambda name, reason: problems.append((name, reason)))
    dialog.select(path.name)
    dialog.table.item(0, COL_ON).setCheckState(Qt.CheckState.Checked)
    snippet = styles.theme.snippets[0]
    assert snippet.error and not snippet.applied and key in dialog.detail.text()
    assert problems == [(path.name, snippet.error)]
    assert styles.theme.tokens["radius.md"] == before
    path.write_text('{"gate.pauli":"red","radius.md":8}', encoding="utf-8")
    styles.theme.apply()
    assert styles.theme.snippets[0].applied and styles.theme.tokens["radius.md"] == 8


def test_snippet_supports_qt_colors_and_transparency(styles) -> None:
    name = "colors.tokens.json"
    put(styles, name, '{"gate.pauli":"#abc","glass.fill":"rgba(10, 20, 30, 0.5)"}')
    enable(styles, name)
    assert styles.theme.snippets[0].applied


def test_sanitized_name_is_explained_to_the_user(dialog) -> None:
    path = dialog.create("a:b?", "tokens")
    assert path.name == "a-b.tokens.json"
    assert "a:b?" in dialog.message.text() and path.name in dialog.message.text()


def test_token_snippet_overrides_tokens_everywhere(gui) -> None:
    default = gui.theme.tokens["gate.pauli"]
    put(gui, "gates.tokens.json", '{"gate.pauli": "#e05a47", "radius.gate": 11}')
    enable(gui, "gates.tokens.json")
    assert gui.theme.tokens["gate.pauli"] == "#e05a47" != default
    assert gui.theme.tokens["radius.gate"] == 11
    canvas = gui.window.findChildren(CircuitView)[0]
    assert canvas.tokens["gate.pauli"] == "#e05a47"  # 電路畫布讀的也是同一份權杖
    gui.theme.set_snippet_enabled("gates.tokens.json", False)
    assert gui.theme.tokens["gate.pauli"] == default and "radius.gate" not in gui.theme.tokens


def test_token_snippet_beats_the_theme_file_and_comments_are_ignored(styles) -> None:
    themes = styles.ctx.paths.themes_dir
    themes.mkdir(parents=True, exist_ok=True)
    (themes / "mine.json").write_text(
        json.dumps({"base": "dark", "tokens": {"gate.pauli": "#111111", "gate.phase": "#333333"}}),
        encoding="utf-8",
    )
    styles.theme.reload_themes()
    styles.ctx.settings.set("appearance.theme", "mine")
    assert styles.theme.tokens["gate.pauli"] == "#111111"
    put(styles, "over.tokens.json", '{"gate.pauli": "#222222", "_gate.phase": "#999999"}')
    enable(styles, "over.tokens.json")
    assert styles.theme.tokens["gate.pauli"] == "#222222"  # 片段最優先
    assert styles.theme.tokens["gate.phase"] == "#333333"  # _ 開頭的只是註解


def test_misspelled_token_name_gets_a_warning_but_still_applies(styles) -> None:
    """打錯名稱不會報錯、也不會有效果，所以要特別提醒；正確的名稱照常生效。"""
    put(styles, "gates.tokens.json", '{"gate.paulli": "#e05a47", "gate.clifford": "#abcdef"}')
    enable(styles, "gates.tokens.json")
    snippet = styles.theme.snippets[0]
    assert snippet.applied and not snippet.error
    assert len(snippet.warnings) == 1 and "gate.paulli" in snippet.warnings[0]
    assert styles.theme.tokens["gate.clifford"] == "#abcdef"
    put(styles, "ok.tokens.json", '{"gate.phase": "#123456", "_gate.paulli": "#fff"}')
    enable(styles, "ok.tokens.json")
    assert styles.theme.snippets[1].warnings == []  # 底線開頭的是註解，不提醒


def test_broken_token_snippet_is_skipped(styles) -> None:
    default = styles.theme.tokens["gate.pauli"]
    put(styles, "bad.tokens.json", '{"gate.pauli": ')
    put(styles, "good.tokens.json", '{"gate.clifford": "#abcdef"}')
    enable(styles, "bad.tokens.json", "good.tokens.json")
    assert styles.theme.tokens["gate.pauli"] == default
    assert styles.theme.tokens["gate.clifford"] == "#abcdef"
    assert "JSON" in styles.theme.snippets[0].error


# ── 存檔即時套用（驗收：1 秒內）─────────────────────────
def test_saving_a_snippet_applies_it_within_one_second(styles, qapp, qtbot) -> None:
    put(styles, "hot.qss", "/* v1 */ QLabel { color: #010101; }")
    enable(styles, "hot.qss")
    assert "#010101" in qapp.styleSheet()
    put(
        styles, "hot.qss", "/* v2 */ QLabel { color: #020202; }"
    )  # 原地改內容，沒有任何人呼叫重新載入
    qtbot.waitUntil(lambda: "#020202" in qapp.styleSheet(), timeout=1000)
    assert "#010101" not in qapp.styleSheet()


def test_editor_style_atomic_save_keeps_working(styles, qapp, qtbot) -> None:
    """很多編輯器存檔是「寫暫存檔、改名蓋掉原檔」，原本監看的檔案就消失了。"""
    path = put(styles, "hot.qss", "/* v1 */ QLabel { color: #010101; }")
    enable(styles, "hot.qss")
    for n in (2, 3, 4):
        tmp = path.with_suffix(".qss.tmp")
        tmp.write_text(f"/* v{n} */ QLabel {{ color: #0{n}0{n}0{n}; }}", encoding="utf-8")
        for _attempt in range(
            40
        ):  # Windows 上防毒或索引會短暫開著剛寫完的檔案；編輯器也是失敗就重試
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                qtbot.wait(25)
        else:
            pytest.fail("os.replace 一直被拒絕")
        qtbot.waitUntil(lambda n=n: f"#0{n}0{n}0{n}" in qapp.styleSheet(), timeout=3000)
    assert not any(s.name.endswith(".tmp") for s in styles.theme.snippets)  # 暫存檔不算片段


def test_a_broken_save_does_not_break_the_ui_and_fixing_it_recovers(
    styles, qapp, qtbot, probe
) -> None:
    base = styles.theme.stylesheet  # 還沒有任何片段時的基底樣式
    path = put(styles, "hot.qss", GOOD)
    enable(styles, "hot.qss")
    assert probe_color(qapp, qtbot, probe) == (255, 0, 0)
    path.write_text(BROKEN, encoding="utf-8")
    qtbot.waitUntil(lambda: styles.theme.snippets[0].error != "", timeout=3000)
    assert qapp.styleSheet().startswith(base) and probe_color(qapp, qtbot, probe) != (255, 0, 0)
    path.write_text(GOOD, encoding="utf-8")
    qtbot.waitUntil(lambda: probe_color(qapp, qtbot, probe) == (255, 0, 0), timeout=3000)


def test_new_and_deleted_files_are_picked_up(styles, qapp, qtbot) -> None:
    path = put(styles, "late.qss", "/* hi */ QLabel { color: #030303; }")
    qtbot.waitUntil(lambda: [s.name for s in styles.theme.snippets] == ["late.qss"], timeout=3000)
    enable(styles, "late.qss")
    assert "#030303" in qapp.styleSheet()
    path.unlink()
    qtbot.waitUntil(lambda: not styles.theme.snippets, timeout=3000)
    assert "#030303" not in qapp.styleSheet()


def test_many_rapid_saves_are_batched(styles, qapp, qtbot) -> None:
    path = put(styles, "hot.qss", "/* v0 */")
    enable(styles, "hot.qss")
    calls: list = []
    styles.theme.changed.connect(lambda _t: calls.append(1))
    for i in range(1, 8):  # 編輯器存一次檔常常連續觸發好幾個事件
        path.write_text(f"/* v{i} */ QLabel {{ color: #0{i}0{i}0{i}; }}", encoding="utf-8")
    qtbot.waitUntil(lambda: "#070707" in qapp.styleSheet(), timeout=3000)
    qtbot.wait(500)
    assert len(calls) <= 3  # 去抖動：不會每個事件都重畫整個介面


# ── 安全模式 ────────────────────────────────────────────
def test_safe_mode_loads_no_snippets_at_all(qapp, qtbot, paths, probe) -> None:
    folder = paths.snippets_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "mine.qss").write_text(GOOD, encoding="utf-8")
    (folder / "gates.tokens.json").write_text('{"gate.pauli": "#e05a47"}', encoding="utf-8")
    paths.settings_file.parent.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps(
            {
                "format_version": 1,
                "values": {"style.snippets_enabled": ["mine.qss", "gates.tokens.json"]},
            }
        ),
        encoding="utf-8",
    )
    safe = make_gui(qapp, qtbot, paths, safe_mode=True)
    assert safe.theme.safe_mode and safe.ctx.services["safe_mode"] is True
    assert "/* 樣式片段：" not in qapp.styleSheet() and GOOD not in qapp.styleSheet()
    assert safe.theme.tokens["gate.pauli"] != "#e05a47"
    assert all(s.enabled and not s.applied for s in safe.theme.snippets)  # 設定仍是開的，只是沒載入
    assert probe_color(qapp, qtbot, probe) != (255, 0, 0)
    assert safe.theme._watcher is None  # 不監看資料夾
    # 設定沒有被安全模式改掉：下次正常啟動，片段照常
    normal = make_gui(qapp, qtbot, paths)
    assert GOOD in qapp.styleSheet() and normal.theme.tokens["gate.pauli"] == "#e05a47"


def test_safe_mode_does_not_report_problems(qapp, qtbot, paths) -> None:
    folder = paths.snippets_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "bad.qss").write_text(BROKEN, encoding="utf-8")
    paths.settings_file.parent.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"style.snippets_enabled": ["bad.qss"]}}),
        encoding="utf-8",
    )
    safe = make_gui(qapp, qtbot, paths, safe_mode=True)
    problems: list = []
    safe.theme.snippet_problem.connect(lambda n, m: problems.append(n))
    safe.theme.apply()
    assert not problems


# ── 設定檔 ──────────────────────────────────────────────
def test_enabling_saves_to_settings_and_survives_restart(qapp, qtbot, paths) -> None:
    first = make_gui(qapp, qtbot, paths)
    put(first, "mine.qss", GOOD)
    enable(first, "mine.qss")
    saved = json.loads(paths.settings_file.read_text(encoding="utf-8"))["values"]
    assert saved["style.snippets_enabled"] == ["mine.qss"]
    second = make_gui(qapp, qtbot, paths)
    assert second.theme.snippets[0].applied


def test_snippet_folder_is_created_at_startup(styles) -> None:
    assert styles.ctx.paths.snippets_dir.is_dir()


# ── 管理視窗 ────────────────────────────────────────────
@pytest.fixture
def dialog(styles, qtbot) -> SnippetsDialog:
    d = SnippetsDialog(styles.ctx)
    qtbot.addWidget(d)
    d.show()
    return d


def test_empty_folder_shows_a_helpful_empty_state(dialog) -> None:
    assert dialog.empty_label.isVisibleTo(dialog) and not dialog.table.isVisibleTo(dialog)
    assert "新增片段" in dialog.empty_label.text()
    assert not dialog.disable_button.isEnabled()


def test_dialog_lists_snippets_with_kind_and_status(styles, dialog) -> None:
    put(styles, "10-a.qss", GOOD)
    put(styles, "20-b.qss", BROKEN)
    put(styles, "30-c.tokens.json", '{"gate.pauli": "#e05a47"}')
    enable(styles, "10-a.qss", "20-b.qss")
    t = dialog.table
    assert t.rowCount() == 3 and not dialog.empty_label.isVisibleTo(dialog)
    assert [t.item(r, 1).text() for r in range(3)] == ["10-a.qss", "20-b.qss", "30-c.tokens.json"]
    assert [t.item(r, 2).text() for r in range(3)] == ["樣式（QSS）", "樣式（QSS）", "權杖"]
    assert [t.item(r, COL_STATUS).data(Qt.ItemDataRole.UserRole) for r in range(3)] == [
        "applied",
        "error",
        "off",
    ]
    assert [t.item(r, COL_ON).checkState() == Qt.CheckState.Checked for r in range(3)] == [
        True,
        True,
        False,
    ]


def test_ticking_a_row_enables_and_applies_the_snippet(styles, dialog, qapp, qtbot, probe) -> None:
    put(styles, "mine.qss", GOOD)
    styles.theme.apply()  # 重新掃描資料夾（實際使用時由檔案監看自動做）
    row = dialog.row_of("mine.qss")
    assert probe_color(qapp, qtbot, probe) != (255, 0, 0)
    dialog.table.item(row, COL_ON).setCheckState(Qt.CheckState.Checked)
    assert styles.ctx.settings.get("style.snippets_enabled") == ["mine.qss"]
    assert probe_color(qapp, qtbot, probe) == (255, 0, 0)
    dialog.table.item(dialog.row_of("mine.qss"), COL_ON).setCheckState(Qt.CheckState.Unchecked)
    assert styles.ctx.settings.get("style.snippets_enabled") == []
    assert probe_color(qapp, qtbot, probe) != (255, 0, 0)


def test_detail_shows_the_error_and_warnings_of_the_selected_row(styles, dialog) -> None:
    put(styles, "bad.qss", BROKEN)
    put(styles, "typo.qss", "QLabel { colour: red; }")
    enable(styles, "bad.qss", "typo.qss")
    dialog.select("bad.qss")
    assert "語法" in dialog.detail.text()
    dialog.select("typo.qss")
    assert "colour" in dialog.detail.text()
    assert dialog.table.item(dialog.row_of("typo.qss"), COL_STATUS).text().startswith("已套用（1")


def test_new_qss_snippet_is_created_enabled_selected_and_harmless(
    styles, dialog, monkeypatch
) -> None:
    opened: list[Path] = []
    monkeypatch.setattr(snippets_dialog, "open_in_editor", opened.append)
    before = styles.theme.stylesheet
    path = dialog.create("My Cards", "qss", open_editor=True)
    assert path == styles.ctx.paths.snippets_dir / "My-Cards.qss"
    assert path.read_text(encoding="utf-8") == STARTER_QSS
    assert styles.ctx.settings.get("style.snippets_enabled") == ["My-Cards.qss"]
    assert dialog.selected_name() == "My-Cards.qss" and opened == [path]
    assert "My-Cards.qss" in dialog.message.text()
    assert styles.theme.snippets[0].applied and not styles.theme.snippets[0].error
    # 範例裡的規則全部是註解：建立之後介面看起來完全一樣（基底之後只多了註解）
    assert styles.theme.stylesheet.startswith(before)
    added = styles.theme.stylesheet[len(before) :]
    assert re.sub(r"/\*.*?\*/", "", added, flags=re.DOTALL).strip() == ""


def test_new_tokens_snippet_and_duplicate_names(styles, dialog) -> None:
    first = dialog.create("gates", "tokens")
    second = dialog.create("gates", "tokens")
    assert (first.name, second.name) == ("gates.tokens.json", "gates-2.tokens.json")
    assert [s.kind for s in styles.theme.snippets] == ["tokens", "tokens"]
    assert not any(s.error for s in styles.theme.snippets)


def test_creating_with_an_empty_name_explains_why(styles, dialog) -> None:
    assert dialog.create("???", "qss") is None
    assert "名稱" in dialog.message.text()
    assert any("名稱" in t for t in close_message_boxes(dialog))
    assert not list(styles.ctx.paths.snippets_dir.glob("*"))


def test_disable_all_button_is_the_emergency_exit(styles, dialog, qapp, qtbot, probe) -> None:
    put(styles, "a.qss", GOOD)
    put(styles, "b.tokens.json", '{"gate.pauli": "#e05a47"}')
    enable(styles, "a.qss", "b.tokens.json")
    assert dialog.disable_button.isEnabled()
    dialog.disable_button.click()
    assert styles.ctx.settings.get("style.snippets_enabled") == []
    assert probe_color(qapp, qtbot, probe) != (255, 0, 0)
    assert styles.theme.tokens["gate.pauli"] != "#e05a47"
    assert not dialog.disable_button.isEnabled() and "停用" in dialog.message.text()
    assert len(styles.theme.snippets) == 2  # 只是關掉，檔案都還在


def test_reload_button_picks_up_changes(styles, dialog) -> None:
    put(styles, "a.qss", GOOD)
    dialog.reload_button.click()
    assert dialog.row_of("a.qss") >= 0 and "1 個" in dialog.message.text()


def test_dialog_follows_files_changed_outside(styles, dialog, qtbot) -> None:
    put(styles, "late.qss", GOOD)
    qtbot.waitUntil(lambda: dialog.row_of("late.qss") >= 0, timeout=3000)


def test_edit_button_opens_that_file(styles, dialog, monkeypatch) -> None:
    opened: list[Path] = []
    monkeypatch.setattr(snippets_dialog, "open_in_editor", opened.append)
    path = put(styles, "a.qss", GOOD)
    styles.theme.apply()
    dialog.findChild(QPushButton, "SnippetEdit_a.qss").click()
    assert opened == [path]


def test_selection_survives_refresh(styles, dialog) -> None:
    put(styles, "a.qss", GOOD)
    put(styles, "b.qss", GOOD)
    styles.theme.apply()
    dialog.select("b.qss")
    styles.ctx.settings.set("appearance.radius", 5)  # 觸發重新套用與重畫
    assert dialog.selected_name() == "b.qss"


def test_safe_mode_banner_and_status(qapp, qtbot, paths) -> None:
    folder = paths.snippets_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "mine.qss").write_text(GOOD, encoding="utf-8")
    paths.settings_file.parent.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"style.snippets_enabled": ["mine.qss"]}}),
        encoding="utf-8",
    )
    safe = make_gui(qapp, qtbot, paths, safe_mode=True)
    d = SnippetsDialog(safe.ctx, safe.window)
    qtbot.addWidget(d)
    d.show()
    assert d.safe_banner.isVisibleTo(d) and "安全模式" in d.safe_banner.text()
    assert d.table.item(0, COL_STATUS).data(Qt.ItemDataRole.UserRole) == "safe"


def test_normal_mode_has_no_safe_banner(dialog) -> None:
    assert not dialog.safe_banner.isVisibleTo(dialog)


# ── 命令 ────────────────────────────────────────────────
def test_snippet_commands_are_in_the_palette(gui) -> None:
    ids = [c.id for c in rank_commands(gui.ctx, "樣式片段")]
    assert {
        "settings.snippets",
        "settings.snippets_reload",
        "settings.snippets_disable_all",
    } <= set(ids)
    assert "settings.snippets" in [c.id for c in rank_commands(gui.ctx, "css")]
    assert rank_commands(gui.ctx, "重新載入")[0].id == "settings.reload"  # 沒有搶走設定檔的重新載入


def test_snippets_command_opens_the_dialog(gui) -> None:
    assert gui.ctx.run_command("settings.snippets")
    opened = gui.ctx.services["snippets_dialog"]
    assert opened.isVisible() and opened.windowTitle() == "樣式片段"
    opened.close()


def test_reload_and_disable_all_commands(gui, qapp, qtbot, probe) -> None:
    put(gui, "a.qss", GOOD)
    enable(gui, "a.qss")
    path = put(gui, "a.qss", GOOD.replace("#ff0000", "#0000ff"))
    assert gui.ctx.run_command("settings.snippets_reload")  # 不等監看，直接重新套用
    assert probe_color(qapp, qtbot, probe) == (0, 0, 255) and path.exists()
    assert gui.ctx.run_command("settings.snippets_disable_all")
    assert gui.ctx.settings.get("style.snippets_enabled") == []
    assert probe_color(qapp, qtbot, probe) not in ((0, 0, 255), (255, 0, 0))
