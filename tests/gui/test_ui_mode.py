"""介面模式（ui.mode：入門／完整）：切換命令、膠囊、各模式各記一份功能區隱藏清單。

驗收重點（ROADMAP 階段 14）：切換不改變電路與專案檔；入門工作區的研究面板確實沒開，
但命令面板仍找得到它們；既有使用者的預設是完整模式，版面不被改動。
"""

from __future__ import annotations

import pytest

from qcs.app.builtin import BEGINNER_RIBBON_HIDDEN
from qcs.app.project import save_project_to
from qcs.gui.dialogs.ribbon_visibility_dialog import RibbonVisibilityDialog
from qcs.gui.ribbon_layout import RIBBON_TABS, item_key
from tests.gui.test_ribbon import all_button_ids, ribbon

pytestmark = pytest.mark.gui


def toolbar(gui):
    return gui.window.toolbar


def test_default_mode_is_full_so_existing_users_see_no_change(gui) -> None:
    assert gui.ctx.settings.get("ui.mode") == "research"
    assert "analysis" in ribbon(gui)._tab_buttons
    assert gui.ctx.settings.get("ribbon.hidden") == []


def test_beginner_command_hides_research_buttons_but_keeps_run(gui) -> None:
    gui.ctx.run_command("ui.mode.beginner")
    assert gui.ctx.settings.get("ui.mode") == "beginner"
    rb = ribbon(gui)
    ids = all_button_ids(rb)
    assert "analysis" not in rb._tab_buttons
    assert "noise.add_rule" not in ids and "gate.new_matrix" not in ids
    assert "sim.run" in ids and "file.save" in ids and "inspect.step_next" in ids
    assert "physics.ground" not in ids  # 自動放進「常用」的模型命令也跟著藏
    # 藏起來的命令仍在命令面板（鐵則 5）
    registered = {c.id for c in gui.ctx.commands}
    assert {"compare.run", "noise.add_rule", "gate.new_matrix"} <= registered


def test_switching_back_restores_the_full_ribbon(gui) -> None:
    gui.ctx.run_command("ui.mode.beginner")
    gui.ctx.run_command("ui.mode.research")
    rb = ribbon(gui)
    assert "analysis" in rb._tab_buttons
    assert "noise.add_rule" in all_button_ids(rb)


def test_toggle_command_flips_the_mode(gui) -> None:
    gui.ctx.run_command("ui.toggle_mode")
    assert gui.ctx.settings.get("ui.mode") == "beginner"
    gui.ctx.run_command("ui.toggle_mode")
    assert gui.ctx.settings.get("ui.mode") == "research"


def test_beginner_mode_brings_the_beginner_workspace_and_back(gui) -> None:
    manager = gui.window.workspaces
    manager.switch("builtin.edit")
    gui.ctx.run_command("ui.mode.beginner")
    assert manager.current == "builtin.beginner"
    assert "noise.editor" not in set(gui.window.docking.open_panel_ids())
    gui.ctx.run_command("ui.mode.research")
    assert manager.current == "builtin.edit"  # 回到進入入門前用的工作區，不是一律「全面」


def test_choosing_another_workspace_inside_beginner_mode_does_not_change_the_mode(gui) -> None:
    manager = gui.window.workspaces
    gui.ctx.run_command("ui.mode.beginner")
    manager.switch("builtin.analysis")
    assert gui.ctx.settings.get("ui.mode") == "beginner"
    gui.ctx.run_command("ui.mode.research")  # 使用者自己選了工作區：尊重它，不再硬切
    assert manager.current == "builtin.analysis"


def test_switching_mode_never_changes_the_circuit_or_the_saved_project(gui, tmp_path) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    snapshot = gui.ctx.document.model.snapshot()
    before = save_project_to(gui.ctx, tmp_path / "a.qcs").read_bytes()
    gui.ctx.run_command("ui.mode.beginner")
    assert gui.ctx.document.model.snapshot() == snapshot
    gui.ctx.run_command("ui.mode.research")
    assert gui.ctx.document.model.snapshot() == snapshot
    after = save_project_to(gui.ctx, tmp_path / "b.qcs").read_bytes()
    assert after == before


def test_capsule_follows_the_setting_and_clicking_it_switches_the_mode(gui) -> None:
    assert toolbar(gui).ui_mode_control.value == "research"
    toolbar(gui).ui_mode_control._buttons["beginner"].click()
    assert gui.ctx.settings.get("ui.mode") == "beginner"
    assert toolbar(gui).ui_mode_control.value == "beginner"
    gui.ctx.run_command("ui.mode.research")  # 用命令切回去：膠囊也要跟著
    assert toolbar(gui).ui_mode_control.value == "research"


def test_each_mode_keeps_its_own_hidden_list(gui) -> None:
    gui.ctx.settings.set("ribbon.hidden", ["file"])  # 完整模式自己藏掉檔案分頁
    assert "file" not in ribbon(gui)._tab_buttons
    gui.ctx.run_command("ui.mode.beginner")
    assert "file" in ribbon(gui)._tab_buttons  # 入門用的是另一份清單
    assert gui.ctx.settings.get("ribbon.hidden") == ["file"]  # 沒被入門覆蓋
    gui.ctx.run_command("ui.mode.research")
    assert "file" not in ribbon(gui)._tab_buttons


def test_visibility_dialog_edits_the_list_of_the_current_mode(gui) -> None:
    gui.ctx.run_command("ui.mode.beginner")
    dialog = RibbonVisibilityDialog(gui.ctx)
    assert dialog.key == "ribbon.hidden.beginner"
    dialog.show_all()
    dialog.accept()
    assert gui.ctx.settings.get("ribbon.hidden.beginner") == []
    assert gui.ctx.settings.get("ribbon.hidden") == []  # 完整模式那份沒被動到
    reopened = RibbonVisibilityDialog(gui.ctx)
    reopened.reset_to_default()  # 入門的預設是入門版功能區，不是全部顯示
    reopened.accept()
    restored = gui.ctx.settings.get("ribbon.hidden.beginner")
    assert "analysis" in restored and "sim/noise" in restored
    assert "file/exchange/file.import_qasm" in restored
    assert not any(path.startswith(("home/run", "sim/run")) for path in restored)


def test_every_beginner_preset_path_matches_a_real_tab_group_or_button() -> None:
    """路徑打錯字不會報錯、只會悄悄沒作用；這裡逐條對照功能區的真實結構。"""
    tabs = {t.key: t for t in RIBBON_TABS}
    for path in BEGINNER_RIBBON_HIDDEN:
        parts = path.split("/")
        assert parts[0] in tabs, path
        if len(parts) == 1:
            continue
        if parts[0] == "home" and parts[1].startswith("cat."):
            continue  # 沒排進分頁、自動放進「常用」的命令，群組鍵是命令分類（cat.*）
        groups = {g.key: g for g in tabs[parts[0]].groups}
        assert parts[1] in groups, path
        if len(parts) == 3:
            assert parts[2] in {item_key(i) for i in groups[parts[1]].items}, path
        assert len(parts) <= 3, path


def test_report_mode_can_be_left_with_the_leave_command(gui) -> None:
    """報告截圖模式沒有功能區：切進去後要有辦法（Esc）回到原本的工作區。"""
    manager = gui.window.workspaces
    manager.switch("builtin.edit")
    gui.ctx.run_command("view.workspace.report")
    assert manager.current == "builtin.report"
    assert gui.ctx.commands.get("workspace.leave_report").default_keys == ("Esc",)
    gui.ctx.run_command("workspace.leave_report")
    assert manager.current == "builtin.edit"


def test_leave_report_does_nothing_outside_report_mode(gui) -> None:
    manager = gui.window.workspaces
    manager.switch("builtin.edit")
    gui.ctx.run_command("workspace.leave_report")  # when 不成立：被略過
    assert manager.current == "builtin.edit"


def test_window_buttons_follow_the_ribbon_after_it_is_rebuilt(gui, qtbot) -> None:
    """切介面模式、收合功能區會重建／改變分頁列：右上角的視窗按鈕要重新對位，不能停在舊位置。"""
    window = gui.window
    window.show()
    qtbot.waitUntil(lambda: window.isVisible())
    for action in (
        lambda: gui.ctx.run_command("ui.mode.beginner"),
        lambda: window.toolbar.ribbon.set_collapsed(True),
        lambda: window.toolbar.ribbon.set_collapsed(False),
        lambda: gui.ctx.run_command("ui.mode.research"),
    ):
        window.title_bar.move(window.title_bar.x(), window.title_bar.y() + 9)  # 故意弄歪
        action()
        qtbot.waitUntil(
            lambda: window.title_bar.y() == window._title_bar_y(window.title_bar), timeout=3000
        )
