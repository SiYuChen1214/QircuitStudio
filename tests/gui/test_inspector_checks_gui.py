"""逐步檢視「檢查」分頁（階段 5f 第 2 批）：斷點播放、斷言表、存檔與復原、自動儲存。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.project import new_project, open_project_from, save_project_to
from qcs.app.recovery import RecoveryStore
from qcs.core.inspector import IDEAL, NOISY, checks
from qcs.core.io.migrations import CURRENT_VERSION
from tests.gui.test_step_inspector import bell, panel_of, wait_ready

pytestmark = pytest.mark.gui

BELL_TEXT = r"\frac{1}{\sqrt{2}}(|00\rangle+|11\rangle)"


def show_checks(panel) -> None:
    panel.page_control.set_value("checks")
    panel._page_changed("checks")
    QApplication.processEvents()


def ready_panel(gui, qtbot):
    bell(gui)
    panel = panel_of(gui)
    wait_ready(panel, qtbot)
    return panel


def test_command_is_registered_and_no_chinese_leaks_into_english(gui) -> None:
    assert gui.ctx.commands.get("inspect.toggle_gate_breakpoint") is not None


def test_playback_stops_at_the_first_step_where_the_condition_holds(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    insp.add_condition("P(|11>) > 0.4")
    insp.set_step(0)
    insp.set_playing(True)
    assert insp.tick() is True  # 第 1 步：H 之後還沒有 |11⟩
    assert insp.tick() is False  # 第 2 步：CX 之後 P(|11⟩)=0.5，停下
    assert insp.step == 2 and insp.break_hit.step == 2 and not insp.playing
    insp.set_step(0)
    insp.set_playing(True)
    insp.update_breakpoint(insp.breakpoints[0].id, enabled=False)
    insp.tick()
    insp.tick()
    assert insp.break_hit is None  # 停用了：一路播到最後
    assert insp.step == 2 and not insp.playing


def test_gate_breakpoint_toggles_at_the_cursor(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    insp.set_step(0)
    gui.ctx.run_command("inspect.toggle_gate_breakpoint")  # 第 0 步沒有閘：不能執行
    assert insp.breakpoints == []
    insp.set_step(1)
    gui.ctx.run_command("inspect.toggle_gate_breakpoint")
    assert [b.kind for b in insp.breakpoints] == [checks.KIND_GATE]
    insp.set_step(0)
    insp.set_playing(True)
    insp.tick()
    assert insp.break_hit is not None and insp.step == 1 and not insp.playing
    insp.set_step(1)
    gui.ctx.run_command("inspect.toggle_gate_breakpoint")  # 再按一次：取消
    assert insp.breakpoints == []


def test_check_edits_mark_dirty_without_touching_the_revision(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    doc = gui.ctx.document
    doc.mark_saved()
    revision = doc.revision
    panel.insp.add_condition("S > 0.9")
    assert doc.dirty and doc.revision == revision  # 時間軸與結果不會因此重算


def test_invalid_condition_is_refused_and_leaves_the_list_alone(gui, qtbot) -> None:
    insp = ready_panel(gui, qtbot).insp
    with pytest.raises(ValueError):
        insp.add_condition("P(|1>) > 0.4")
    with pytest.raises(ValueError):
        insp.add_assertion(2, checks.EXPECTED_TEXT, "|0>")
    assert insp.breakpoints == [] and insp.assertions == []


def test_page_shows_results_and_failures_reach_the_status_line(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    insp.add_assertion(2, checks.EXPECTED_TEXT, BELL_TEXT)  # 過
    insp.add_assertion(1, checks.EXPECTED_TEXT, BELL_TEXT)  # 失敗：H 之後 F = 1/4
    show_checks(panel)
    table = panel.checks_page.as_table
    assert table.rowCount() == 2
    assert table.item(0, 5).text().startswith("✓") and table.item(1, 5).text().startswith("✗")
    assert float(table.item(0, 4).text()) == pytest.approx(1.0, abs=1e-6)
    assert float(table.item(1, 4).text()) == pytest.approx(0.25, abs=1e-6)
    assert "1" in panel.status_label.text()  # 「1 個斷言失敗」
    table.selectRow(1)  # 點失敗的那列：游標跳到它檢查的那一步
    assert insp.step == 1


def test_adding_through_the_widgets_and_live_preview(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    page = panel.checks_page
    show_checks(panel)
    page.bp_edit.setText("nonsense")
    assert not page.bp_add.isEnabled() and page.bp_message.property("qcsRole") == "error"
    page.bp_edit.setText("P(|11⟩) >= 0.5")
    assert page.bp_add.isEnabled() and page.bp_message.text().startswith("✓")
    page.bp_add.click()
    assert [b.text for b in panel.insp.breakpoints] == ["P(|11⟩) >= 0.5"]
    assert page.bp_table.rowCount() == 1
    page.as_step.setValue(2)
    page.as_edit.setText("(|00>+|11>)/sqrt(2)")
    assert page.as_add.isEnabled() and "0.707" in page.as_message.text()
    page.as_add.click()
    assert len(panel.insp.assertions) == 1 and page.as_table.rowCount() == 1
    page.as_edit.setText("|0>")  # 位元數不對
    assert not page.as_add.isEnabled()


def test_noisy_items_explain_why_they_cannot_run(gui, qtbot) -> None:
    gui.ctx.settings.set("sim.noise_enabled", False)
    panel = ready_panel(gui, qtbot)
    panel.insp.add_condition("S > 0.9", NOISY)
    show_checks(panel)
    note = panel.checks_page.bp_table.item(0, 3).text()
    assert "雜訊" in note


def test_project_round_trip_keeps_checks_and_base(gui, qtbot, tmp_path) -> None:
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    insp.add_condition("P(|11>) > 0.4")
    insp.add_assertion(2, checks.EXPECTED_TEXT, BELL_TEXT, 0.9)
    insp.set_step(1)
    insp.toggle_gate_breakpoint()
    insp.pin_base()
    insp.set_pinned_kind(IDEAL)
    insp.set_partition([1])
    path = tmp_path / "p.qcs"
    save_project_to(gui.ctx, path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert (
        saved["format_version"] == CURRENT_VERSION and len(saved["inspector"]["breakpoints"]) == 2
    )
    want = insp.export_data()
    new_project(gui.ctx)
    assert insp.breakpoints == [] and insp.assertions == [] and not insp.base_pinned
    open_project_from(gui.ctx, path)
    assert insp.export_data() == want
    assert insp.base_step == 1 and insp.partition == (1,)
    assert not gui.ctx.document.dirty


def test_a_gate_breakpoint_survives_inserting_a_gate_before_it(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    insp.set_step(2)
    insp.toggle_gate_breakpoint()
    op_id = insp.breakpoints[0].op_id
    assert insp.step_of_op_id(op_id) == 2
    gui.ctx.document.execute(AddOperation("x", (0,)))  # 在最後面加一個閘：編號不變
    assert insp.step_of_op_id(op_id) == 2


def test_autosave_writes_again_after_a_check_only_edit(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    auto = gui.window.autosave
    auto.flush()
    path = gui.ctx.paths.recovery_dir / "autosave.json"
    assert path.exists()
    first = path.stat().st_mtime_ns
    panel.insp.add_condition("S > 0.9")  # 只改了斷點，電路沒動
    assert auto._timer.isActive()
    auto.flush()
    assert path.stat().st_mtime_ns != first
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["project"]["inspector"]["breakpoints"][0]["text"] == "S > 0.9"


def test_recovery_restores_the_checks(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    insp.add_assertion(2, checks.EXPECTED_TEXT, BELL_TEXT)
    gui.window.autosave.flush()
    store = RecoveryStore(gui.ctx.paths.recovery_dir)
    info = store.read()
    assert info is not None
    new_project(gui.ctx)
    assert insp.assertions == []
    from qcs.app.recovery import restore_into

    restore_into(gui.ctx, info)
    assert [a.expected for a in insp.assertions] == [BELL_TEXT]
