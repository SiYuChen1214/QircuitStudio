from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication

from qcs.gui.canvas.view import CircuitView
from qcs.gui.commands.palette import CommandPalette, rank_commands
from qcs.gui.widgets.cards import EmptyState
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]
PANEL_IDS = {
    "app.toolbar",
    "gates.palette",
    "gate.inspector",
    "circuit.canvas",
    "code.view",
    "experiment.card",
    "results.histogram",
    "results.statevector",
    "results.numbers",
    "results.bloch",
    "results.advanced",
    "results.info",
    "noise.editor",
    "results.compare",
    "results.steps",
    "results.scan",
    "results.transpile",
    "physics.model",
    "results.vqe",
}
RESULT_PANELS = (
    "results.histogram",
    "results.statevector",
    "results.numbers",
    "results.bloch",
    "results.advanced",
    "results.info",
)


# ── 啟動與面板 ───────────────────────────────────────
def test_window_starts_with_all_default_panels_open(gui) -> None:
    assert set(gui.window.docking.docks) == PANEL_IDS
    assert set(gui.window.docking.open_panel_ids()) == PANEL_IDS


def test_reset_layout_keeps_the_circuit_canvas_visible_with_real_size(gui, qapp) -> None:
    """回歸：重設版面曾讓中央的電路畫布消失（面板「開著」但沒有畫面）。"""
    gui.window.resize(1360, 820)
    gui.window.show()
    qapp.processEvents()
    gui.ctx.run_command("view.reset_layout")
    qapp.processEvents()
    widget = gui.window.docking.docks["circuit.canvas"].widget()
    assert widget.isVisible()
    assert widget.width() > 300 and widget.height() > 150


def test_every_result_panel_has_an_empty_state_with_text(gui) -> None:
    for panel_id in RESULT_PANELS:
        dock = gui.window.docking.docks[panel_id]
        empty = dock.widget().findChild(EmptyState)
        assert empty is not None, f"{panel_id} 沒有空白狀態提示"
        assert empty.title_label.text().strip()
        assert empty.body_label.text().strip()


@pytest.mark.parametrize("panel_id", ["code.view", "physics.model", "results.vqe"])
def test_panels_can_be_hidden_and_shown_via_commands(gui, panel_id) -> None:
    host = gui.window.docking
    host.hide_panel(panel_id)
    assert not host.is_panel_open(panel_id)
    assert gui.ctx.run_command(f"view.show_panel.{panel_id}")
    assert host.is_panel_open(panel_id)


# ── 選單／命令 ───────────────────────────────────────
def test_every_menu_action_comes_from_a_registered_command(gui) -> None:
    menu_actions: list[QAction] = []
    for top in gui.window.menuBar().actions():
        menu_actions += [a for a in top.menu().actions() if not a.isSeparator()]
    assert menu_actions
    for action in menu_actions:
        assert action.objectName().startswith("action:"), action.text()
        assert action.objectName().removeprefix("action:") in gui.ctx.commands


def test_shortcuts_come_from_the_keymap(gui) -> None:
    undo = gui.window.actions.actions["edit.undo"]
    assert "Ctrl+Z" in [s.toString() for s in undo.shortcuts()]
    gui.ctx.keymap.set_keys("edit.undo", ["F7"])
    undo = gui.window.actions.actions["edit.undo"]  # 改鍵後選單會重建
    assert [s.toString() for s in undo.shortcuts()] == ["F7"]


def test_undo_action_enabled_follows_document(gui) -> None:
    assert not gui.window.actions.actions["edit.undo"].isEnabled()
    gui.window.actions.actions["circuit.add_qubit"].trigger()
    assert gui.window.actions.actions["edit.undo"].isEnabled()
    gui.window.actions.actions["edit.undo"].trigger()
    assert not gui.window.actions.actions["edit.undo"].isEnabled()


def test_add_qubit_updates_canvas_and_status_bar_then_undo(gui) -> None:
    label = gui.window.qubits_label
    assert "2" in label.text()
    height_before = (
        gui.window.docking.docks["circuit.canvas"]
        .widget()
        .findChild(CircuitView)
        .scene_.sceneRect()
        .height()
    )
    gui.ctx.run_command("circuit.add_qubit")
    assert "3" in label.text()
    view = gui.window.docking.docks["circuit.canvas"].widget().findChild(CircuitView)
    assert view.scene_.sceneRect().height() > height_before  # 多一條量子線，畫布變高
    gui.ctx.run_command("edit.undo")
    assert "2" in label.text()


# ── 命令面板（Ctrl+P）────────────────────────────────
def test_palette_search_for_theme_finds_theme_commands(gui) -> None:
    ids = [c.id for c in rank_commands(gui.ctx, "主題")]
    assert "view.toggle_theme" in ids
    assert "view.theme_dark" in ids
    assert ids.index("view.toggle_theme") < len(ids)


def test_palette_matches_english_and_keywords(gui) -> None:
    assert "view.theme_dark" in [c.id for c in rank_commands(gui.ctx, "dark")]
    assert "settings.reload" in [c.id for c in rank_commands(gui.ctx, "強調色")]


def test_palette_only_lists_enabled_commands(gui) -> None:
    assert "edit.undo" not in [c.id for c in rank_commands(gui.ctx, "復原")]
    gui.ctx.run_command("circuit.add_qubit")
    assert "edit.undo" in [c.id for c in rank_commands(gui.ctx, "復原")]


def test_ctrl_p_command_opens_palette_and_enter_runs_selection(gui, qtbot) -> None:
    assert gui.ctx.run_command("view.command_palette")
    palette = gui.window._palette
    assert isinstance(palette, CommandPalette)
    assert palette.isVisible()
    # 注意：不要用 qtbot.keyClicks 輸入中文，QTest 在離屏模式遇到非拉丁字元會讓 Qt 直接崩潰
    palette.input.setText(
        "夜間"
    )  # 只有基本款的深色主題有這個關鍵字（品牌款的深色主題也叫「深色」）
    assert palette.visible_command_ids()[0] == "view.theme_dark"
    before = gui.ctx.settings.get("appearance.theme")
    assert before == "studio-light"  # 預設主題
    qtbot.keyClick(palette.input, Qt.Key.Key_Return)
    assert not palette.isVisible()
    qtbot.waitUntil(lambda: gui.ctx.settings.get("appearance.theme") == "dark")


def test_recent_commands_float_to_top_on_empty_query(gui) -> None:
    from qcs.gui.commands.palette import remember_recent

    remember_recent(gui.ctx, "help.about")
    assert rank_commands(gui.ctx, "")[0].id == "help.about"


# ── 主題 ────────────────────────────────────────────
def test_toggle_theme_changes_whole_ui_stylesheet(gui, qapp) -> None:
    light_css = qapp.styleSheet()
    light_bg = gui.theme.tokens["color.bg"]
    assert light_css
    gui.ctx.run_command("view.toggle_theme")
    assert (
        gui.ctx.settings.get("appearance.theme") == "studio-dark"
    )  # 預設是 studio-light：換成同一家的深色
    assert qapp.styleSheet() != light_css
    assert gui.theme.tokens["color.bg"] != light_bg
    assert gui.theme.tokens["color.bg-top"] in qapp.styleSheet()  # 視窗底色是 bg-top→bg-bottom 漸層
    gui.ctx.run_command("view.toggle_theme")
    assert qapp.styleSheet() == light_css


def test_changing_accent_in_settings_file_and_reloading_recolors_everything(gui, qapp) -> None:
    """ROADMAP 驗收：在設定檔改強調色，重新載入後全介面配色跟著改變。"""
    before = gui.theme.tokens["color.accent"]
    gui.ctx.paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"appearance.accent": "#d93a3a"}}),
        encoding="utf-8",
    )
    assert gui.ctx.run_command("settings.reload")
    after = gui.theme.tokens["color.accent"]
    assert after != before
    assert after in qapp.styleSheet()
    assert gui.theme.tokens["color.bg-top"] in qapp.styleSheet()


def _run_via_palette(gui, qtbot, text: str) -> str:
    """走和使用者一樣的路徑：Ctrl+P → 輸入 → Enter。回傳被選中執行的命令 id。"""
    assert gui.ctx.run_command("view.command_palette")
    palette = gui.window._palette
    palette.input.setText(text)  # 不用 keyClicks：QTest 輸入中文會讓離屏模式崩潰
    chosen = palette.visible_command_ids()[0]
    qtbot.keyClick(palette.input, Qt.Key.Key_Return)
    QApplication.processEvents()  # 命令排到按鍵事件處理完才執行
    return chosen


def test_reload_via_palette_does_not_overwrite_hand_edited_settings(gui, qtbot) -> None:
    """回歸測試：從 Ctrl+P 執行「重新載入設定檔」時，不可以先把舊的設定寫回檔案，蓋掉手改的內容。

    過去的錯誤：命令面板先把命令記進「最近使用」（會觸發設定存檔），才執行重新載入。
    """
    before = gui.theme.tokens["color.accent"]
    _run_via_palette(gui, qtbot, "新增量子")  # 先用過別的命令，「最近使用」不是空的
    settings_file = gui.ctx.paths.settings_file
    settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"appearance.accent": "#d93a3a"}}),
        encoding="utf-8",
    )
    assert _run_via_palette(gui, qtbot, "重新載入") == "settings.reload"
    assert gui.theme.tokens["color.accent"] != before
    assert gui.theme.tokens["color.accent"] in gui.theme.stylesheet
    saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert saved["values"]["appearance.accent"] == "#d93a3a"  # 手改的內容還在


def test_using_palette_does_not_write_settings_file(gui, qtbot) -> None:
    _run_via_palette(gui, qtbot, "新增量子")
    assert not gui.ctx.paths.settings_file.exists()
    assert "circuit.add_qubit" in gui.ctx.recent_commands
    assert gui.ctx.paths.recent_commands_file.exists()


def test_recent_commands_persist_across_sessions(gui, qapp, qtbot, paths) -> None:
    _run_via_palette(gui, qtbot, "新增量子")
    again = make_gui(qapp, qtbot, paths)
    assert rank_commands(again.ctx, "")[0].id == "circuit.add_qubit"


def test_settings_reload_command_is_in_palette_under_accent_search(gui) -> None:
    assert rank_commands(gui.ctx, "重新載入")[0].id == "settings.reload"


def test_radius_setting_changes_stylesheet_live(gui, qapp) -> None:
    gui.ctx.settings.set("appearance.radius", 4)
    assert "border-radius: 4px" in qapp.styleSheet()
    gui.ctx.settings.set("appearance.radius", 24)
    assert "border-radius: 24px" in qapp.styleSheet()


# ── 版面記憶 ─────────────────────────────────────────
def test_closing_window_saves_layout_file(gui) -> None:
    gui.window.close()
    saved = gui.ctx.paths.workspaces_dir / "last.json"
    data = json.loads(saved.read_text(encoding="utf-8"))
    assert data["format_version"] == 5
    assert set(data["open_panels"]) == PANEL_IDS


def test_corrupt_layout_file_falls_back_to_default_layout(qapp, qtbot, paths) -> None:
    (paths.workspaces_dir / "last.json").write_text("{ 壞掉的版面", encoding="utf-8")
    g = make_gui(qapp, qtbot, paths)
    assert set(g.window.docking.open_panel_ids()) == PANEL_IDS


def test_layout_with_wrong_version_falls_back_to_default(qapp, qtbot, paths) -> None:
    (paths.workspaces_dir / "last.json").write_text(
        json.dumps({"format_version": 999, "dock_state": "AAAA"}), encoding="utf-8"
    )
    g = make_gui(qapp, qtbot, paths)
    assert set(g.window.docking.open_panel_ids()) == PANEL_IDS


def _run_helper(mode: str, program: Path) -> dict:
    env = {**os.environ, "PYTHONPATH": str(ROOT), "QT_QPA_PLATFORM": "offscreen"}
    result = subprocess.run(
        [sys.executable, str(ROOT / "tests" / "gui" / "_restart_helper.py"), mode, str(program)],
        capture_output=True, text=True, env=env, cwd=ROOT, timeout=120, encoding="utf-8",
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_layout_survives_a_real_restart(tmp_path) -> None:
    """ROADMAP 驗收：關掉程式再打開，版面和上次一樣。用兩個獨立行程驗證，不是同一行程內存取。"""
    (tmp_path / "plugins").mkdir()
    assert _run_helper("save", tmp_path) == {"saved": True}
    assert (tmp_path / "data" / "workspaces" / "last.json").exists()
    opened = _run_helper("check", tmp_path)["open"]
    assert set(opened) == PANEL_IDS - {"results.histogram"}


def test_reset_layout_command_restores_hidden_panels(gui) -> None:
    gui.window.docking.hide_panel("results.histogram")
    gui.window.docking.hide_panel("code.view")
    assert gui.ctx.run_command("view.reset_layout")
    assert set(gui.window.docking.open_panel_ids()) == PANEL_IDS


# ── 錯誤顯示 ─────────────────────────────────────────
def test_command_error_shows_friendly_dialog_without_blocking(gui) -> None:
    gui.ctx.document.model.num_qubits = 1
    gui.ctx.commands.get("circuit.remove_qubit")  # when 條件已擋掉，所以直接觸發錯誤回報
    from qcs.app.commands import Command

    def boom(c):
        raise ValueError("測試用的錯誤")

    gui.ctx.commands.register(
        Command(id="t.boom", title_key="x", category="cat.edit", handler=boom)
    )
    assert gui.ctx.run_command("t.boom") is False
    assert len(gui.window._error_boxes) == 1
    assert gui.window._error_boxes[0].text() == gui.ctx.tr("error.invalid.title")


def test_experiment_panel_can_be_shrunk_below_its_content_height(gui) -> None:
    """實驗設定的內容很長；面板不能因此有很大的最小高度，否則分隔線拖不動。"""
    panel = gui.window.docking.docks["experiment.card"].widget()
    assert panel.minimumSizeHint().height() < 250
