"""工作區切換、管理頁、工具列下拉選單、快捷鍵設定。"""

from __future__ import annotations

import itertools
import json

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox

from qcs.app.keymap import key_id
from qcs.gui.dialogs.keymap_dialog import KeymapDialog
from qcs.gui.panels.results import HistogramPanel
from qcs.gui.workspaces import WorkspaceDialog

pytestmark = pytest.mark.gui


def manager(gui):
    return gui.window.workspaces


def open_ids(gui) -> set[str]:
    return set(gui.window.docking.open_panel_ids())


# ── 內建三組 ───────────────────────────────────────────
def test_builtin_workspaces_show_the_right_panels(gui) -> None:
    m = manager(gui)
    assert [e.id for e in m.entries()[:4]] == [
        "builtin.edit",
        "builtin.analysis",
        "builtin.report",
        "builtin.code",
    ]
    m.switch("builtin.edit")
    assert open_ids(gui) == {
        "app.toolbar",
        "circuit.canvas",
        "gates.palette",
        "gate.inspector",
        "experiment.card",
        "noise.editor",
    }  # 編輯時預設收合程式碼
    m.switch("builtin.code")
    assert open_ids(gui) == {"app.toolbar", "circuit.canvas", "code.view"}
    m.switch("builtin.analysis")
    assert "results.histogram" in open_ids(gui) and "gates.palette" not in open_ids(gui)
    m.switch("builtin.report")
    assert open_ids(gui) == {"circuit.canvas", "results.histogram", "results.statevector"}
    assert "app.toolbar" not in open_ids(gui)  # 報告截圖模式沒有工具列
    m.switch("builtin.edit")
    assert "app.toolbar" in open_ids(gui)  # 回到別的工作區，工具列又出現


def test_beginner_workspace_command_shows_only_the_basic_panels(gui) -> None:
    assert gui.ctx.run_command("view.workspace.beginner")
    assert manager(gui).current == "builtin.beginner"
    assert open_ids(gui) == {
        "app.toolbar",
        "circuit.canvas",
        "gates.palette",
        "gate.inspector",
        "results.histogram",
        "results.bloch",
    }
    assert gui.ctx.run_command("view.workspace.all")  # 研究用的面板還在，切回全面就全部出現
    assert "noise.editor" in open_ids(gui) and "results.vqe" in open_ids(gui)


def test_switching_away_does_not_reveal_result_tabs_about_to_close(gui, qtbot) -> None:
    m, docking = manager(gui), gui.window.docking
    assert m.switch("builtin.analysis")
    assert docking.show_panel("results.statevector")
    qtbot.waitUntil(lambda: docking.docks["results.statevector"].isVisible())
    area = docking.docks["results.statevector"].dockAreaWidget()
    became_visible = []
    for name, dock in docking.docks.items():
        if name != "results.statevector" and dock.dockAreaWidget() is area:
            dock.visibilityChanged.connect(
                lambda visible, name=name: became_visible.append(name) if visible else None
            )

    assert m.switch("builtin.code")
    assert not became_visible
    assert open_ids(gui) == {"app.toolbar", "circuit.canvas", "code.view"}
    assert m.switch("builtin.analysis")
    assert m._results_tab() == "results.statevector"


def test_report_mode_uses_paper_theme_and_restores_it(gui) -> None:
    s = gui.ctx.settings
    s.set("appearance.theme", "dark")
    manager(gui).switch("builtin.report")
    assert s.get("appearance.theme") == "paper"
    manager(gui).switch("builtin.edit")
    assert s.get("appearance.theme") == "dark"


def test_user_choice_made_inside_report_mode_is_not_overwritten(gui) -> None:
    s = gui.ctx.settings
    s.set("appearance.theme", "dark")
    manager(gui).switch("builtin.report")
    s.set("appearance.theme", "dark")  # 使用者自己又改了
    manager(gui).switch("builtin.edit")
    assert s.get("appearance.theme") == "dark"


def test_closing_in_report_mode_does_not_leave_the_paper_theme_saved(gui) -> None:
    """在報告截圖模式直接關程式：原本的主題要還原後才存檔，不然下次啟動就是白色。"""
    s = gui.ctx.settings
    s.set("appearance.theme", "dark")
    manager(gui).switch("builtin.report")
    assert s.get("appearance.theme") == "paper"  # 模式裡確實換了
    gui.window.close()
    saved = json.loads(gui.ctx.paths.settings_file.read_text(encoding="utf-8"))["values"]
    assert saved["appearance.theme"] == "dark"


def test_closing_keeps_a_theme_the_user_chose_inside_report_mode(gui) -> None:
    s = gui.ctx.settings
    s.set("appearance.theme", "dark")
    manager(gui).switch("builtin.report")
    s.set("appearance.theme", "light")  # 使用者在模式裡自己選了別的
    gui.window.close()
    saved = json.loads(gui.ctx.paths.settings_file.read_text(encoding="utf-8"))["values"]
    assert saved["appearance.theme"] == "light"


# ── 驗收：存兩組、來回切換 10 次 ─────────────────────────
def test_two_user_workspaces_switch_ten_times_restores_layout_and_panel_state(
    gui, monkeypatch
) -> None:
    m, docking = manager(gui), gui.window.docking
    histogram = docking.docks["results.histogram"].widget()
    assert isinstance(histogram, HistogramPanel)

    docking.hide_panel("code.view")
    histogram.restore_state({"basis": "X", "mode": "prob"})
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("A版", True))
    assert m.prompt_and_save()
    state_a = {"open": open_ids(gui), "panel": histogram.save_state()}

    docking.show_panel("code.view")
    docking.hide_panel("results.bloch")
    docking.hide_panel("gate.inspector")
    histogram.restore_state({"basis": "Z", "mode": "counts"})
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("B版", True))
    assert m.prompt_and_save()
    state_b = {"open": open_ids(gui), "panel": histogram.save_state()}
    assert state_a["open"] != state_b["open"] and state_a["panel"] != state_b["panel"]

    for i in range(10):
        want, ident = (state_a, "user.A版") if i % 2 == 0 else (state_b, "user.B版")
        assert m.switch(ident)
        assert open_ids(gui) == want["open"], i
        assert histogram.save_state() == want["panel"], i
        assert m.current == ident


def test_save_overwrite_needs_confirmation(gui, monkeypatch) -> None:
    m = manager(gui)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("X", True))
    assert m.prompt_and_save()
    gui.window.docking.hide_panel("code.view")
    monkeypatch.setattr(m, "_confirm_overwrite", lambda name: False)
    assert not m.prompt_and_save()
    saved = m.ctx.workspaces.get("X").layout["open_panels"]
    assert "code.view" in saved  # 沒有被取代
    monkeypatch.setattr(m, "_confirm_overwrite", lambda name: True)
    assert m.prompt_and_save()
    assert "code.view" not in m.ctx.workspaces.get("X").layout["open_panels"]


def test_save_dialog_and_manager_preserve_an_existing_file_with_a_different_title(gui, monkeypatch):
    m = manager(gui)
    m.save_current("AB")
    original = gui.ctx.workspaces.get("AB")
    errors = []
    monkeypatch.setattr(gui.ctx, "report_error", lambda _where, exc: errors.append(str(exc)))
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_kw: ("A:B", True))
    gui.window.docking.hide_panel("code.view")
    assert not m.prompt_and_save()
    assert errors and m.current == "user.AB"
    assert gui.ctx.workspaces.get("AB") == original

    dialog = WorkspaceDialog(m, gui.window)
    dialog.fill(select="user.AB")
    dialog.rename_selected()
    assert m.current == "user.A:B" and dialog.selected() == ("user.A:B", False)
    assert gui.ctx.workspaces.get("A:B").layout == original.layout
    assert gui.ctx.workspaces.get("AB") is None
    monkeypatch.setattr(QInputDialog, "getItem", lambda *_a, **_kw: ("A:B", True))
    gui.window.actions.actions["workspace.switch"].trigger()
    assert m.current == "user.A:B" and "code.view" in open_ids(gui)


def test_cannot_use_a_builtin_name(gui, monkeypatch) -> None:
    errors = []
    monkeypatch.setattr(gui.ctx, "report_error", lambda where, exc: errors.append(str(exc)))
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("編輯模式", True))
    assert not manager(gui).prompt_and_save()
    assert errors and "內建" in errors[0]


def test_workspace_commands_and_shortcuts(gui) -> None:
    assert gui.ctx.run_command("workspace.switch_2")
    assert manager(gui).current == "builtin.analysis"
    assert gui.ctx.keymap.keys_for(gui.ctx.commands.get("workspace.switch_3")) == ("Ctrl+Alt+3",)
    gui.ctx.run_command("workspace.switch_9")  # 沒有第 9 個：安靜略過
    assert manager(gui).current == "builtin.analysis"


def test_toolbar_is_a_dock_panel_with_the_four_icon_buttons(gui) -> None:
    from PySide6.QtWidgets import QToolButton

    dock = gui.window.docking.docks["app.toolbar"]
    buttons = dock.widget().findChildren(QToolButton, "ToolbarButton")
    assert [b.defaultAction().objectName() for b in buttons] == [
        "action:edit.undo",
        "action:edit.redo",
        "action:sim.run",
        "action:sim.cancel",
    ]
    assert all(not b.icon().isNull() for b in buttons)


def test_manage_dialog_rename_delete_and_builtin_protection(gui, monkeypatch) -> None:
    m = manager(gui)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Mine", True))
    m.prompt_and_save()
    dialog = WorkspaceDialog(m, gui.window)
    dialog.list.setCurrentRow(0)  # 內建
    assert not dialog.rename_button.isEnabled() and not dialog.delete_button.isEnabled()
    dialog.fill(select="user.Mine")
    assert dialog.rename_button.isEnabled()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Renamed", True))
    dialog.rename_selected()
    assert m.ctx.workspaces.get("Renamed") is not None and m.ctx.workspaces.get("Mine") is None
    dialog.delete_selected()
    assert m.ctx.workspaces.get("Renamed") is None
    assert m.current is None


def test_broken_workspace_layout_falls_back_to_default(gui) -> None:
    gui.ctx.workspaces.save("broken", {"format_version": 3, "dock_state": "!!!", "all_panels": []})
    errors = []
    gui.ctx.report_error = lambda where, exc: errors.append(str(exc))
    assert manager(gui).switch("user.broken")
    assert errors and "無法還原" in errors[0]
    assert "circuit.canvas" in open_ids(gui)


def test_last_layout_file_is_separate_from_workspaces(gui) -> None:
    gui.window.save_layout()
    assert (gui.ctx.paths.workspaces_dir / "last.json").exists()
    assert gui.ctx.workspaces.list_user()[0] == []


# ── 快捷鍵設定 ─────────────────────────────────────────
def dialog_for(gui) -> KeymapDialog:
    return KeymapDialog(gui.ctx, gui.window)


def select_command(dialog: KeymapDialog, command_id: str) -> None:
    for row, cmd in enumerate(dialog.rows):
        if cmd.id == command_id:
            dialog.table.selectRow(row)
            return
    raise AssertionError(command_id)


def test_keymap_dialog_lists_every_command(gui) -> None:
    d = dialog_for(gui)
    assert {c.id for c in d.rows} == {c.id for c in gui.ctx.commands}


def test_keymap_dialog_search_finds_by_chinese_english_and_key(gui) -> None:
    d = dialog_for(gui)
    for query, expected in (
        ("快捷鍵", "settings.keymap"),
        ("zoom", "view.zoom_in"),
        ("F5", "sim.run"),
    ):
        d.search.setText(query)
        assert expected in {c.id for c in d.rows}, query
    d.search.setText("")


def test_changing_a_shortcut_takes_effect_immediately_and_is_saved(gui) -> None:
    d = dialog_for(gui)
    select_command(d, "view.zoom_reset")
    d.editor.setKeySequence(QKeySequence("Ctrl+Shift+9"))
    assert d.apply_edit()
    action = gui.window.actions.actions["view.zoom_reset"]
    assert [s.toString() for s in action.shortcuts()] == ["Ctrl+Shift+9"]
    assert json.loads(gui.ctx.paths.keymap_file.read_text(encoding="utf-8"))["view.zoom_reset"] == [
        "Ctrl+Shift+9"
    ]
    d.reset_selected()
    assert [s.toString() for s in gui.window.actions.actions["view.zoom_reset"].shortcuts()] == [
        "Ctrl+0"
    ]


def test_conflict_is_detected_and_can_be_resolved_or_cancelled(gui) -> None:
    d = dialog_for(gui)
    select_command(d, "view.zoom_reset")
    d.editor.setKeySequence(QKeySequence("F5"))  # F5 屬於 sim.run
    assert "F5" in d.message.text() and "執行" in d.message.text()  # 顯示衝突的命令名稱
    assert not d.apply_edit(resolve="cancel")
    assert gui.ctx.keymap.keys_for(gui.ctx.commands.get("view.zoom_reset")) == ("Ctrl+0",)
    assert d.apply_edit(resolve="steal")
    assert gui.ctx.keymap.keys_for(gui.ctx.commands.get("view.zoom_reset")) == ("F5",)
    assert gui.ctx.keymap.keys_for(gui.ctx.commands.get("sim.run")) == ()
    assert gui.ctx.keymap.conflicts() == {}  # 拿走之後沒有衝突
    d.reset_all(confirm=False)
    assert gui.ctx.keymap.overrides == {}
    assert gui.ctx.keymap.keys_for(gui.ctx.commands.get("sim.run")) == ("F5",)


def test_taking_the_delete_key_from_another_command_is_a_conflict(gui) -> None:
    """錄製的 Delete 鍵寫成 Del，預設值寫的是 Delete。只比對字串就查不到衝突，結果兩個命令都失效。"""
    d = dialog_for(gui)
    select_command(d, "circuit.clear")
    d.editor.setKeySequence(QKeySequence(Qt.Key.Key_Delete))
    assert d.message.text()
    assert not d.apply_edit(resolve="cancel")
    assert d.apply_edit(resolve="steal")
    actions = gui.window.actions.actions
    assert actions["circuit.clear"].shortcuts() == [QKeySequence(Qt.Key.Key_Delete)]
    assert actions["circuit.delete_selection"].shortcuts() == []


def test_two_spellings_match_exactly_when_qt_reads_the_same_key() -> None:
    short = "Del|Esc|PgUp|PgDown|Ins|Ctrl+,|Ctrl++|Ctrl+=|Ctrl+Shift++|+|Ctrl+X|Ctrl+Shift+X"
    other = "Delete|Escape|Page Up|Page Down|Insert|ctrl+shift+x|Shift+Ctrl+X"
    chords = "Ctrl+K|Ctrl+K, Ctrl+S|Alt+Shift+F5|Shift+Alt+F5"
    keys = f"{short}|{other}|{chords}".split("|")
    for a, b in itertools.combinations(keys, 2):
        assert (key_id(a) == key_id(b)) == (QKeySequence(a) == QKeySequence(b)), (a, b)


def test_clear_shortcut_and_conflict_marker(gui) -> None:
    d = dialog_for(gui)
    select_command(d, "view.zoom_in")
    assert d.clear_keys()
    assert gui.window.actions.actions["view.zoom_in"].shortcuts() == []
    gui.ctx.keymap.set_keys("view.zoom_out", ["F5"])  # 製造衝突
    d.fill()
    texts = [d.table.item(r, 2).text() for r in range(d.table.rowCount())]
    assert any(t.startswith("⚠") for t in texts)
    d.reset_all(confirm=False)


def test_choosing_a_long_command_does_not_widen_the_dialog(gui) -> None:
    """命令名稱長短差很多。放在一般標籤裡會把整個視窗撐寬，改選短的也不會縮回來。"""
    gui.ctx.catalog.load("en")  # 英文名稱比較長
    d = dialog_for(gui)
    d.show()
    width = d.width()
    titles = [gui.ctx.command_title(cmd) for cmd in d.rows]
    d.table.selectRow(titles.index(max(titles, key=len)))
    d.layout().activate()
    assert d.width() == width


def test_the_shortcut_field_asks_in_the_interface_language(gui) -> None:
    """Qt 每次重設這個欄位，都會換回自己的英文提示「Press shortcut」。"""
    d = dialog_for(gui)
    line = d.editor.findChild(QLineEdit)
    asked = {line.placeholderText()}
    for command_id in ("view.zoom_reset", "settings.keymap"):  # 有快捷鍵的、沒有快捷鍵的
        select_command(d, command_id)
        asked.add(line.placeholderText())
    d.editor.setKeySequence(QKeySequence("Ctrl+Shift+9"))
    d.editor.clear()
    asked.add(line.placeholderText())
    assert asked == {"按下快捷鍵…"}


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_shortcut_prompt_is_readable_at_the_largest_font(gui, language) -> None:
    gui.ctx.catalog.load(language)
    gui.ctx.settings.set("appearance.font_size", 20)
    d = dialog_for(gui)
    d.show()
    d.layout().activate()
    line = d.editor.findChild(QLineEdit)
    padding = line.sizeHint().width() - 17 * line.fontMetrics().horizontalAdvance("x")
    needed = line.fontMetrics().horizontalAdvance(line.placeholderText()) + padding
    assert line.width() >= needed


def test_keymap_command_opens_the_dialog(gui) -> None:
    assert gui.ctx.run_command("settings.keymap")
    assert isinstance(gui.ctx.services["keymap_dialog"], KeymapDialog)


# ── 命令面板與選單：介面上的動作都是命令 ─────────────────
def test_every_menu_and_toolbar_action_is_a_registered_command(gui) -> None:
    actions = gui.window.actions
    in_menus = {
        a.objectName().removeprefix("action:")
        for menu in actions.menus.values()
        for a in menu.actions()
        if a.objectName().startswith("action:")
    }
    assert in_menus <= {c.id for c in gui.ctx.commands}
    for menu in actions.menus.values():
        for a in menu.actions():
            assert a.objectName().startswith("action:"), a.text()  # 選單裡沒有非命令的動作
    toolbar_ids = {
        a.objectName().removeprefix("action:")
        for a in gui.window.toolbar.actions()
        if a.objectName().startswith("action:")
    }
    assert toolbar_ids <= {c.id for c in gui.ctx.commands}


def test_every_enabled_command_is_in_the_palette(gui) -> None:
    from qcs.gui.commands.palette import rank_commands

    cc = gui.ctx.command_context
    enabled = {c.id for c in gui.ctx.commands if gui.ctx.commands.is_enabled(c.id, cc)}
    assert {c.id for c in rank_commands(gui.ctx, "")} == enabled


def test_workspace_commands_are_found_by_chinese_and_english(gui) -> None:
    from qcs.gui.commands.palette import rank_commands

    for query in ("工作區", "workspace", "切換工作區"):
        assert "workspace.switch" in {c.id for c in rank_commands(gui.ctx, query)}, query
    assert Qt is not None and QMessageBox is not None


def test_switching_workspaces_after_a_restored_layout_does_not_crash(qapp, qtbot, paths) -> None:
    """回歸：關掉程式再開（還原上次版面）之後，用下拉選單切工作區曾經因為區域物件已被刪除而當掉。"""
    from tests.gui.conftest import make_gui

    first = make_gui(qapp, qtbot, paths)
    first.window.workspaces.switch("builtin.analysis")
    first.window.save_layout()
    first.window.close()
    second = make_gui(qapp, qtbot, paths)  # 還原上次的版面
    m = second.window.workspaces
    for ident in (
        "builtin.edit",
        "builtin.analysis",
        "builtin.report",
        "builtin.edit",
        "builtin.report",
    ):
        assert m.switch(ident)
    assert m.switch("builtin.analysis") and m.current == "builtin.analysis"
    second.window.docking.reset_layout()


def test_builtin_switch_after_a_user_workspace_restore_does_not_crash(gui, monkeypatch) -> None:
    """回歸：還原過使用者工作區（QtAds 會重建區域物件）之後再切內建工作區，不能用到已刪除的區域。"""
    m, docking = manager(gui), gui.window.docking
    docking.hide_panel("code.view")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("U", True))
    m.prompt_and_save()
    for ident in (
        "builtin.analysis",
        "user.U",
        "builtin.edit",
        "user.U",
        "builtin.report",
        "builtin.edit",
    ):
        assert m.switch(ident), ident
    docking.reset_layout()


def test_switching_with_the_event_loop_running_does_not_use_deleted_areas(gui, qapp) -> None:
    """回歸（使用者回報的當機）：隱藏面板後 QtAds 會（在事件迴圈裡）刪掉空的區域物件；
    實際操作時切換之間事件迴圈有在跑，下一次切換就不能再用到舊的區域參照。"""
    m = manager(gui)
    for ident in (
        "builtin.report",
        "builtin.edit",
        "builtin.analysis",
        "builtin.report",
        "builtin.analysis",
        "builtin.edit",
    ):
        assert m.switch(ident), ident
        for _ in range(5):
            qapp.processEvents()
    gui.window.docking.reset_layout()


def test_default_sizes_ignore_stale_area_references(gui) -> None:
    """回歸：建立時存下的區域參照在版面重排後會失效（C++ 物件已刪除）；調整大小不能再用它們。"""
    import shiboken6
    from PySide6.QtWidgets import QWidget

    docking = gui.window.docking
    dead = QWidget()
    shiboken6.delete(dead)
    docking.areas = {pid: dead for pid in docking.areas}  # 全部換成已刪除的物件
    docking.apply_default_sizes()  # 舊寫法會丟 RuntimeError: already deleted
    docking.reset_layout()


def _deleted_widget():
    import shiboken6
    from PySide6.QtWidgets import QWidget

    dead = QWidget()
    shiboken6.delete(dead)
    return dead


def test_panel_operations_survive_a_stale_area_wrapper(gui) -> None:
    """QtAds 刪掉舊區域、新區域用到同一個位址時，PySide 可能交回已失效的包裝物件。
    向 QtAds 要區域的每個操作都要當作「暫時沒有區域」略過，不能丟 RuntimeError。"""
    docking = gui.window.docking
    dead = _deleted_widget()
    for dock in docking.docks.values():
        dock.dockAreaWidget = lambda d=dead: d  # 模擬 QtAds 交回失效的包裝物件
    try:
        assert docking.show_panel("code.view")  # 面板照樣打開，只是不切到它的分頁
        assert docking.toggle_panel_maximized("code.view") is False
        assert docking.canvas_ratio() is None
        assert docking.set_canvas_ratio(0.5) is False
        docking.toggle_canvas_maximized()
        docking.tidy_title_bars()
        docking.apply_default_sizes()
    finally:
        for dock in docking.docks.values():
            del dock.dockAreaWidget
    assert docking.canvas_ratio() is not None  # 換回真的區域後一切正常


def test_title_bar_falls_back_when_title_bar_returns_a_stale_wrapper(gui) -> None:
    import shiboken6

    from qcs.gui.docking.host import _title_bar

    area = gui.window.docking.docks["circuit.canvas"].dockAreaWidget()
    real = area.titleBar()
    dead = _deleted_widget()
    area.titleBar = lambda: dead
    try:
        bar = _title_bar(area)
    finally:
        del area.titleBar
    assert bar is not None
    assert shiboken6.getCppPointer(bar)[0] == shiboken6.getCppPointer(real)[0]


def test_builtin_workspaces_are_listed_in_the_view_menu(gui) -> None:
    """編輯、分析、報告截圖模式都在「檢視」選單裡，點了就切換。"""
    view_menu = next(
        a.menu() for a in gui.window.menuBar().actions() if a.menu().objectName() == "menu:cat.view"
    )
    names = {a.objectName() for a in view_menu.actions()}
    for key in ("edit", "analysis", "report"):
        assert f"action:view.workspace.{key}" in names
    next(
        a for a in view_menu.actions() if a.objectName() == "action:view.workspace.analysis"
    ).trigger()
    assert manager(gui).current == "builtin.analysis"


def test_manage_dialog_marks_the_current_workspace_without_shifting_the_text(gui) -> None:
    """實測：目前的那列用「● 」當前綴，其他列用空白，兩者寬度不同，文字沒有對齊。
    現在每一列文字前面都是同樣大小的圖示（目前的那列是圓點，其他是空白），文字一定對齊。"""
    m = manager(gui)
    m.switch("builtin.analysis")
    dialog = WorkspaceDialog(m, gui.window)
    texts = [dialog.list.item(r).text() for r in range(dialog.list.count())]
    assert all(not t.startswith("●") and not t.startswith(" ") for t in texts)
    sizes = {
        dialog.list.item(r).icon().actualSize(QSize(64, 64)).width()
        for r in range(dialog.list.count())
    }
    assert len(sizes) == 1 and sizes != {0}

    def dot(row: int) -> bool:
        image = dialog.list.item(row).icon().pixmap(10, 10).toImage()
        return image.pixelColor(image.width() // 2, image.height() // 2).alpha() > 0

    on = [r for r in range(dialog.list.count()) if dot(r)]
    assert on == [1]  # 分析模式
    assert any("全面" in t for t in texts)


def test_long_plain_tooltips_wrap_instead_of_stretching_across_the_screen(gui) -> None:
    """實測：狀態向量的說明提示一行排到底，橫跨整個螢幕。純文字提示改用自動換行的圓角提示框。"""
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QApplication, QPushButton

    from qcs.gui.widgets import rounded_tip

    button = QPushButton("x", gui.window)
    button.setToolTip("很長的說明。" * 40)
    button.show()
    event = QHelpEvent(QEvent.Type.ToolTip, QPoint(3, 3), button.mapToGlobal(QPoint(3, 3)))
    QApplication.sendEvent(button, event)
    assert rounded_tip.tip_visible()
    tip = rounded_tip._tip
    assert tip.width() <= rounded_tip.MAX_WIDTH + 30 and tip.height() > 60  # 換成多行
    QApplication.sendEvent(button, QEvent(QEvent.Type.Leave))
    assert not rounded_tip.tip_visible()
    button.deleteLater()
