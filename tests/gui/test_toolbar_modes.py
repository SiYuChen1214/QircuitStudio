"""工具列的工作區切換（全面／電路／分析／程式碼）：一鍵切換，選中狀態跟著目前的工作區。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

pytestmark = pytest.mark.gui


def toolbar(gui):
    return gui.window.docking.docks["app.toolbar"].widget()


def open_ids(gui) -> set[str]:
    return {pid for pid, dock in gui.window.docking.docks.items() if not dock.isClosed()}


def test_four_modes_with_short_labels_that_differ_from_the_ribbon_tabs(gui) -> None:
    control = toolbar(gui).mode_control
    assert control is not None
    assert [b.text() for b in control._buttons.values()] == ["全面", "編輯", "結果", "程式碼"]


def test_clicking_a_mode_switches_the_workspace(gui) -> None:
    control = toolbar(gui).mode_control
    control._buttons["analysis"].click()
    QApplication.processEvents()
    assert gui.window.workspaces.current == "builtin.analysis"
    assert "results.histogram" in open_ids(gui)
    toolbar(gui).mode_control._buttons["code"].click()
    QApplication.processEvents()
    assert gui.window.workspaces.current == "builtin.code"
    assert "code.view" in open_ids(gui) and "results.histogram" not in open_ids(gui)
    toolbar(gui).mode_control._buttons["edit"].click()
    QApplication.processEvents()
    assert gui.window.workspaces.current == "builtin.edit"
    assert "gates.palette" in open_ids(gui) and "code.view" not in open_ids(gui)


def test_the_highlighted_mode_follows_the_current_workspace(gui) -> None:
    ws = gui.window.workspaces
    for workspace_id, key in (
        ("builtin.all", "all"),
        ("builtin.analysis", "analysis"),
        ("builtin.code", "code"),
        ("builtin.edit", "edit"),
    ):
        ws.switch(workspace_id)
        QApplication.processEvents()
        assert toolbar(gui).mode_control.value == key, workspace_id
    ws.switch("builtin.report")  # 報告截圖模式沒有工具列，但回來時三個都不亮
    ws.switch("builtin.edit")
    gui.ctx.run_command("view.workspace.report")
    QApplication.processEvents()
    assert toolbar(gui).mode_control.value is None


def test_shortcuts_for_the_first_three_workspaces_did_not_change(gui) -> None:
    ids = [e.id for e in gui.window.workspaces.entries()[:5]]
    assert ids == [
        "builtin.edit",
        "builtin.analysis",
        "builtin.report",
        "builtin.code",
        "builtin.all",
    ]
    for n, expected in ((1, "Ctrl+Alt+1"), (2, "Ctrl+Alt+2"), (3, "Ctrl+Alt+3")):
        assert gui.ctx.keymap.keys_for(gui.ctx.commands.get(f"workspace.switch_{n}")) == (expected,)
    assert gui.ctx.run_command("workspace.switch_2")
    assert gui.window.workspaces.current == "builtin.analysis"


def test_the_code_workspace_is_in_the_view_menu_and_the_command_palette(gui) -> None:
    from qcs.gui.commands.palette import rank_commands

    assert "view.workspace.code" in {c.id for c in rank_commands(gui.ctx, "程式碼模式")}
    assert gui.ctx.run_command("view.workspace.code")
    assert gui.window.workspaces.current == "builtin.code"


# ── 「全面」：全部面板，也是預設 ─────────────────────────────
def test_the_default_workspace_is_everything_and_it_is_highlighted(gui) -> None:
    assert gui.window.workspaces.current == "builtin.all"
    assert toolbar(gui).mode_control.value == "all"
    assert open_ids(gui) == set(gui.window.docking.docks)


def test_everything_brings_back_every_panel_after_a_narrower_mode(gui) -> None:
    ws = gui.window.workspaces
    ws.switch("builtin.code")
    assert "results.histogram" not in open_ids(gui)
    toolbar(gui).mode_control._buttons["all"].click()
    QApplication.processEvents()
    assert ws.current == "builtin.all"
    assert open_ids(gui) == set(gui.window.docking.docks)


def test_reset_layout_goes_back_to_everything(gui) -> None:
    ws = gui.window.workspaces
    ws.switch("builtin.edit")
    assert gui.ctx.run_command("view.reset_layout")
    QApplication.processEvents()
    assert ws.current == "builtin.all"
    assert open_ids(gui) == set(gui.window.docking.docks)


def test_the_current_mode_is_guessed_from_the_open_panels(gui) -> None:
    ws = gui.window.workspaces
    ws.switch("builtin.analysis")
    ws.current = None
    ws.infer_current()
    assert ws.current == "builtin.analysis"
    gui.window.docking.docks["results.bloch"].toggleView(False)  # 使用者自己調過：不亮
    ws.infer_current()
    assert ws.current is None


def test_switching_builtin_modes_only_toggles_panels_after_the_first_time(gui, monkeypatch) -> None:
    """快路徑：版面結構還是預設版面的子集時，不再還原整個版面（QtAds 的 restoreState 要 0.8 秒）。"""
    docking = gui.window.docking
    gui.ctx.run_command("view.workspace.edit")  # 第一次：完整流程，之後才算「乾淨」
    calls: list[int] = []
    original = docking.manager.restoreState
    monkeypatch.setattr(docking.manager, "restoreState", lambda s: calls.append(1) or original(s))
    for key in ("analysis", "code", "all", "edit"):
        gui.ctx.run_command(f"view.workspace.{key}")
        opened = {p for p, d in docking.docks.items() if not d.isClosed()}
        manager = gui.window.workspaces
        assert manager.current == f"builtin.{key}"
        assert "circuit.canvas" in opened
    assert calls == []


def test_returning_to_everything_does_not_rebuild_unchanged_statevector(gui, monkeypatch) -> None:
    assert gui.ctx.run_command("view.workspace.analysis")
    panel = gui.window.docking.docks["results.statevector"].widget()
    refreshed = []
    original = panel.refresh
    monkeypatch.setattr(panel, "refresh", lambda: refreshed.append(True) or original())
    assert gui.ctx.run_command("view.workspace.all")
    assert refreshed == []


def test_mode_commands_keep_workspace_animation(gui, qtbot) -> None:
    from qcs.gui.motion import _Ghost

    gui.ctx.settings.set("appearance.motion", "on")
    assert gui.ctx.run_command("view.workspace.analysis")
    qtbot.waitUntil(lambda: not gui.window.findChildren(_Ghost), timeout=6000)
    assert gui.ctx.run_command("view.workspace.all")
    assert gui.window.workspaces.current == "builtin.all"
    assert gui.window.findChildren(_Ghost)  # 模式按鈕仍啟動逐面板過場
    qtbot.waitUntil(lambda: not gui.window.findChildren(_Ghost), timeout=6000)


def test_builtin_workspace_memory_is_flushed_after_switch(gui) -> None:
    workspaces = gui.window.workspaces
    saved = gui.ctx.paths.workspaces_dir / "_builtin" / "builtin.all.json"
    assert workspaces.switch("builtin.edit")
    assert "builtin.all" in workspaces._pending_memory
    workspaces.flush_memory()
    assert saved.is_file()
    assert not workspaces._pending_memory


def test_restored_builtin_layout_uses_fast_path_on_first_switch(gui, monkeypatch) -> None:
    import base64
    import json
    from xml.etree import ElementTree

    from PySide6.QtCore import qCompress, qUncompress

    docking = gui.window.docking
    assert gui.window.workspaces.switch("builtin.analysis")
    docking.set_canvas_ratio(0.55)
    last = gui.ctx.paths.workspaces_dir / "last.json"
    saved = docking.save_state()
    xml = ElementTree.fromstring(bytes(qUncompress(base64.b64decode(saved["dock_state"]))))
    for area in xml.iter("Area"):
        tabs = area.findall("Widget")
        step = next((tab for tab in tabs if tab.get("Name") == "results.steps"), None)
        if step is not None:
            area.remove(step)
            area.insert(0, step)
            break
    else:
        pytest.fail("The test requires the results tabs in the saved layout")
    saved["dock_state"] = base64.b64encode(bytes(qCompress(ElementTree.tostring(xml)))).decode()
    last.write_text(json.dumps(saved), encoding="utf-8")
    assert docking.restore_from_file(last)
    assert docking._pristine
    area = docking.docks["results.steps"].dockAreaWidget()
    assert area.dockWidgets()[0].objectName() == "results.steps"

    def unexpected_reset(**_kw):
        pytest.fail("Canonical saved layout must not rebuild on the first switch")

    monkeypatch.setattr(docking, "reset_layout", unexpected_reset)
    assert gui.window.workspaces.switch("builtin.code")
    assert set(docking.open_panel_ids()) == {"app.toolbar", "circuit.canvas", "code.view"}
    assert gui.window.workspaces.switch("builtin.analysis")
    assert (
        docking.docks["results.steps"].dockAreaWidget().dockWidgets()[0].objectName()
        == "results.steps"
    )


def test_a_user_workspace_makes_the_next_builtin_switch_use_the_full_path(gui, monkeypatch) -> None:
    from PySide6.QtCore import Qt

    docking = gui.window.docking
    assert gui.window.workspaces.switch("builtin.edit")
    root = docking.manager.rootSplitter()
    original_orientation = root.orientation()
    other = (
        Qt.Orientation.Horizontal
        if original_orientation == Qt.Orientation.Vertical
        else Qt.Orientation.Vertical
    )
    root.setOrientation(other)
    assert docking.restore_state(docking.save_state())
    assert not docking._pristine

    reset = docking.reset_layout
    calls = []

    def tracked_reset(**kwargs):
        calls.append(kwargs)
        return reset(**kwargs)

    monkeypatch.setattr(docking, "reset_layout", tracked_reset)
    assert gui.window.workspaces.switch("builtin.analysis")
    assert calls == [{"reopen": False}]
    assert docking._pristine
    assert docking.manager.rootSplitter().orientation() == original_orientation


# ── 第三輪外部檢查：分析區高度、外掛面板、分頁列淡出 ──────────────
def _plugin_panel(gui, panel_id: str = "test.plugin_panel"):
    from PySide6.QtWidgets import QLabel

    from qcs.app.panels import PanelSpec

    spec = PanelSpec(
        id=panel_id,
        title_key=panel_id,
        title_literal="外掛面板",
        factory=lambda _ctx: QLabel("外掛"),
        default_area="center",
        relative_to="code.view",
    )
    gui.ctx.panels.register(spec)
    return spec


def test_the_analysis_workspace_starts_with_a_large_results_area(gui) -> None:
    """實測：分析工作區的結果區只有約 22%，圖表與工具幾乎看不見，要等第一次執行才加大。"""
    gui.window.resize(1360, 820)
    gui.window.show()
    QApplication.processEvents()
    docking = gui.window.docking
    gui.window.workspaces.switch("builtin.analysis")
    QApplication.processEvents()
    ratio = docking.canvas_ratio()
    assert ratio is not None and 0.35 <= ratio <= 0.45
    gui.window.workspaces.switch("builtin.edit")
    QApplication.processEvents()
    assert docking.canvas_ratio() > 0.7  # 編輯模式沒有結果區，不受影響


def test_switching_workspaces_keeps_plugin_panels_that_are_open(gui) -> None:
    ws = gui.window.workspaces
    _plugin_panel(gui)
    docking = gui.window.docking
    try:
        assert docking.is_panel_open("test.plugin_panel")
        for workspace_id in ("builtin.edit", "builtin.analysis", "builtin.code", "builtin.all"):
            ws.switch(workspace_id)
            assert docking.is_panel_open("test.plugin_panel"), workspace_id
            assert ws.current == workspace_id  # 外掛面板開著，不影響「亮哪一格」
        docking.hide_panel("test.plugin_panel")  # 使用者自己關掉的，切換後不會被打開
        ws.switch("builtin.edit")
        assert not docking.is_panel_open("test.plugin_panel")
    finally:
        gui.ctx.panels.unregister("test.plugin_panel")


def test_a_runtime_plugin_tab_keeps_the_builtin_fast_path(gui, monkeypatch) -> None:
    ws = gui.window.workspaces
    host = gui.window.docking
    _plugin_panel(gui)

    def unexpected_rebuild(*_args):
        pytest.fail("Adding a registered tab must not force a layout rebuild on each switch")

    monkeypatch.setattr(host.manager, "restoreState", unexpected_rebuild)
    try:
        assert ws.switch("builtin.edit")
        assert ws.switch("builtin.all")
        dock = host.docks["test.plugin_panel"]
        assert dock.dockAreaWidget() is host.docks["code.view"].dockAreaWidget()
    finally:
        gui.ctx.panels.unregister("test.plugin_panel")


@pytest.mark.parametrize("already_moved", [False, True])
def test_reset_redocks_a_plugin_registered_after_startup(gui, qapp, already_moved) -> None:
    host = gui.window.docking
    ws = gui.window.workspaces
    if already_moved:
        host.docks["results.histogram"].setFloating()
        qapp.processEvents()
    spec = _plugin_panel(gui)
    dock = host.docks[spec.id]
    try:
        assert host.show_panel(spec.id)
        dock.setFloating()
        qapp.processEvents()
        assert dock.isInFloatingContainer()
        ws.save_current("plugin")
        assert ws.reset_to_default()
        qapp.processEvents()
        assert not dock.isInFloatingContainer()
        assert dock.dockAreaWidget() is host.docks["code.view"].dockAreaWidget()
        assert host.show_panel(spec.id)
        assert dock.isVisible() and dock.window() is gui.window
        assert ws.switch("user.plugin")
        qapp.processEvents()
        assert dock.isInFloatingContainer()
        assert ws.switch("builtin.code")
        qapp.processEvents()
        assert not dock.isInFloatingContainer()
        assert dock.dockAreaWidget() is host.docks["code.view"].dockAreaWidget()
        host.manager.addDockWidgetTabToArea(dock, host.docks["gates.palette"].dockAreaWidget())
        qapp.processEvents()
        assert dock.dockAreaWidget() is host.docks["gates.palette"].dockAreaWidget()
        for workspace_id in ("builtin.edit", "builtin.all"):
            assert ws.switch(workspace_id)
            qapp.processEvents()
            assert host.is_panel_open(spec.id)
            assert dock.dockAreaWidget() is host.docks["code.view"].dockAreaWidget()
            assert host._has_default_topology()
        host.hide_panel(spec.id)
        host.docks["results.histogram"].setFloating()
        qapp.processEvents()
        assert ws.switch("builtin.edit")
        qapp.processEvents()
        assert dock.isClosed() and not dock.isInFloatingContainer()
        assert dock.dockAreaWidget() is host.docks["code.view"].dockAreaWidget()
        # 全面工作區會打開所有面板，包含使用者曾關閉的外掛。
        assert ws.reset_to_default()
        qapp.processEvents()
        assert host.is_panel_open(spec.id) and not dock.isInFloatingContainer()
        assert dock.dockAreaWidget() is host.docks["code.view"].dockAreaWidget()
    finally:
        gui.ctx.panels.unregister(spec.id)
    assert host._has_default_topology()


def test_the_report_workspace_stays_clean_without_plugin_panels(gui) -> None:
    _plugin_panel(gui)
    try:
        gui.window.workspaces.switch("builtin.report")
        assert not gui.window.docking.is_panel_open("test.plugin_panel")
    finally:
        gui.ctx.panels.unregister("test.plugin_panel")
        gui.window.workspaces.switch("builtin.all")


def test_workspace_buttons_do_not_share_names_with_ribbon_tabs(gui) -> None:
    """實測：功能區分頁「電路」「分析」和右上的工作區按鈕同名，不容易分辨哪個是命令、哪個是版面。"""
    control = toolbar(gui).mode_control
    labels = {b.text() for b in control._buttons.values()}
    ribbon = toolbar(gui).ribbon
    tabs = {button.text() for button in ribbon._tab_buttons.values()}
    assert tabs, "功能區分頁讀不到"
    assert labels.isdisjoint(tabs), labels & tabs
    assert "功能區" in control.toolTip() and "命令" in control.toolTip()
