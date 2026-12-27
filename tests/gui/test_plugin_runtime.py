"""外掛在執行中啟用、停用：閘和面板立刻出現、立刻消失（階段 3 的驗收標準）。"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import shiboken6
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QLabel

from qcs.app.edits import AddOperation
from qcs.app.plugins import PluginInUseError
from qcs.core.gates import GATES
from qcs.gui.docking.host import _cpp_id

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = "com.qcircuitstudio.example-gate-panel"
PANEL = f"{PLUGIN}.stats"
SHOW = f"view.show_panel.{PANEL}"


@pytest.fixture
def plug(gui, paths):
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")
    host = gui.ctx.plugins
    host.discover()
    yield gui, host
    GATES.unregister_owner(PLUGIN)


def settle(qtbot=None) -> None:
    """讓 deleteLater 排的銷毀真的發生（面板被銷毀時取消連接事件就靠它）。"""
    app = QApplication.instance()
    for _ in range(3):
        app.processEvents()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def palette_gate_ids(gui) -> set[str]:
    palette = gui.window.docking.docks["gates.palette"].widget()
    return {tile.spec.id for tile in palette.tiles}


def test_enabling_adds_the_gate_and_the_panel_and_disabling_removes_both(plug) -> None:
    gui, host = plug
    docking = gui.window.docking
    assert PANEL not in docking.docks and "dcx" not in palette_gate_ids(gui)

    host.enable(PLUGIN)
    assert host.plugins[PLUGIN].status == "enabled"
    assert PANEL in docking.docks and docking.is_panel_open(PANEL)
    assert "dcx" in palette_gate_ids(gui)
    assert gui.ctx.panels.get(PANEL).owner == PLUGIN

    host.disable(PLUGIN)
    settle()
    assert PANEL not in docking.docks and PANEL not in docking.areas
    assert "dcx" not in palette_gate_ids(gui)
    assert gui.ctx.panels.get(PANEL) is None
    assert not [d for d in docking.manager.dockWidgetsMap() if d == PANEL]


def test_the_new_panel_is_tabbed_with_the_code_panel_as_the_plugin_asked(plug) -> None:
    gui, host = plug
    docking = gui.window.docking
    host.enable(PLUGIN)
    mine = docking.docks[PANEL].dockAreaWidget()
    code = docking.docks["code.view"].dockAreaWidget()
    assert _cpp_id(mine) == _cpp_id(code)


def test_enable_and_disable_five_times_leaves_everything_as_it_was(plug) -> None:
    gui, host = plug
    docking = gui.window.docking
    baseline_docks = set(docking.docks)
    baseline_commands = {c.id for c in gui.ctx.commands}
    baseline_slots = len(gui.ctx.document.changed._slots)
    for _ in range(5):
        host.enable(PLUGIN)
        assert PANEL in docking.docks
        host.disable(PLUGIN)
        settle()
    assert set(docking.docks) == baseline_docks
    assert {c.id for c in gui.ctx.commands} == baseline_commands
    # 面板被銷毀時有取消連接：沒有留下去叫不存在的面板的接收者
    assert len(gui.ctx.document.changed._slots) == baseline_slots


def test_the_panel_follows_the_circuit_and_is_cleaned_up_with_the_plugin(plug) -> None:
    gui, host = plug
    ctx = gui.ctx
    host.enable(PLUGIN)
    label = gui.window.docking.docks[PANEL].widget().findChild(QLabel, "ExampleGateStatsText")
    assert "還是空的" in label.text()
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("dcx", (0, 1)))
    assert "DCX：1" in label.text() and label.text().count("：1") == 2  # DCX 與 H 各一個
    ctx.document.undo()
    ctx.document.undo()
    host.disable(PLUGIN)
    settle()
    assert not shiboken6.isValid(label)  # 面板（和它的內容）真的被銷毀了


def test_a_show_panel_command_is_created_for_the_plugin_panel_and_removed_with_it(plug) -> None:
    gui, host = plug
    ctx, docking = gui.ctx, gui.window.docking
    assert SHOW not in ctx.commands
    host.enable(PLUGIN)
    command = ctx.commands.get(SHOW)
    assert command is not None and command.owner == PLUGIN
    assert SHOW in gui.window.actions.actions  # 選單與快捷鍵的動作也建立了
    assert ctx.command_title(command) == "顯示面板：閘統計"
    docking.hide_panel(PANEL)
    assert not docking.is_panel_open(PANEL)
    assert ctx.run_command(SHOW)
    assert docking.is_panel_open(PANEL)
    host.disable(PLUGIN)
    assert SHOW not in ctx.commands
    assert SHOW not in gui.window.actions.actions  # 選單與快捷鍵的動作也跟著移除


def test_a_plugin_loaded_before_the_window_can_be_reopened_and_reloaded(
    themed, paths, qtbot
) -> None:
    """啟動時外掛先於主視窗載入，此時還沒有人接收 panels.changed。"""
    from qcs.gui.main_window import MainWindow
    from qcs.gui.widgets.ribbon import RibbonButton

    ctx, _theme = themed
    ctx.settings.set("appearance.motion", "off")
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")
    host = ctx.plugins
    host.discover()
    builtins = {cmd.id: cmd for cmd in ctx.commands if cmd.id.startswith("view.show_panel.")}
    try:
        assert host.enable(PLUGIN).status == "enabled"
        window = MainWindow(ctx, restore_layout=False)
        qtbot.addWidget(window)
        window.show()
        settle()
        for cycle in range(2):
            if cycle:
                assert host.enable(PLUGIN).status == "enabled"
                settle()
            assert PANEL in window.docking.docks
            command = ctx.commands.get(SHOW)
            assert command is not None and command.owner == PLUGIN
            actions = window.actions.actions
            for tab in ("view", "analysis"):
                page = window.toolbar.ribbon._page_widgets[tab]
                menu = next(
                    b.menu()
                    for b in page.findChildren(RibbonButton)
                    if b.menu() and actions["view.show_panel.physics.model"] in b.menu().actions()
                )
                assert menu.actions().count(actions[SHOW]) == 1
            window.docking.hide_panel(PANEL)
            assert not window.docking.is_panel_open(PANEL)
            actions[SHOW].trigger()
            assert window.docking.is_panel_open(PANEL)
            host.disable(PLUGIN)
            settle()
            assert PANEL not in window.docking.docks
            assert SHOW not in ctx.commands and SHOW not in window.actions.actions
            assert all(ctx.commands.get(key) is cmd for key, cmd in builtins.items())
    finally:
        if host.plugins[PLUGIN].status == "enabled":
            host.disable(PLUGIN)


def test_the_plugin_gate_can_be_placed_drawn_and_described(plug) -> None:
    gui, host = plug
    # This steady-state fixture does not start the desktop engine loader.
    gui.window._on_qiskit_ready("test", "test")
    ctx = gui.ctx
    host.enable(PLUGIN)
    palette = gui.window.docking.docks["gates.palette"].widget()
    palette._append("dcx")
    (op,) = ctx.document.model.operations
    assert op.gate == "dcx" and len(op.qubits) == 2
    view = ctx.services["canvas_view"]
    tip = view.tooltip_for(op.id)
    assert "DCX 閘" in tip
    assert ctx.document.model.spec("dcx").owner == PLUGIN
    code = gui.window.docking.docks["code.view"].widget()
    code.refresh()
    assert "dcx" in code.qiskit_edit.toPlainText()


def test_a_gate_without_translation_strings_falls_back_to_its_label(plug) -> None:
    gui, host = plug
    host.enable(PLUGIN)
    ctx = gui.ctx
    assert ctx.gate_full("dcx") == "DCX"
    assert ctx.gate_full("no-such-gate") == "no-such-gate"
    from qcs.core.gates import GateSpec

    GATES.register(GateSpec(id="zz", label="ZZ!", category="multi", num_qubits=2,
                            qiskit_class="DCXGate", owner=PLUGIN))  # fmt: skip
    assert ctx.gate_full("zz") == "ZZ!" and ctx.gate_name("zz") == "ZZ!"


def test_disabling_is_refused_while_the_circuit_uses_the_gate_and_nothing_changes(plug) -> None:
    gui, host = plug
    docking = gui.window.docking
    host.enable(PLUGIN)
    gui.ctx.document.execute(AddOperation("dcx", (0, 1)))
    with pytest.raises(PluginInUseError):
        host.disable(PLUGIN)
    assert PANEL in docking.docks and "dcx" in palette_gate_ids(gui)
    assert host.plugins[PLUGIN].status == "enabled"
    gui.ctx.document.undo()
    host.disable(PLUGIN)
    assert PANEL not in docking.docks


def test_disabling_updates_the_script_but_leaves_the_typed_qasm_alone(plug) -> None:
    """電路沒有變，使用者寫的 QASM 要留著；完整腳本會列出每個閘的名稱，少了外掛的就要重新產生。"""
    gui, host = plug
    gui.window._on_qiskit_ready("test", "test")
    host.enable(PLUGIN)
    code = gui.window.docking.docks["code.view"].widget()
    typed = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q;\nx q[1]; // 我的註解'
    code.qasm_edit.setPlainText(typed)
    code.apply_pending()
    assert "'dcx'" in code.qiskit_edit.toPlainText()
    host.disable(PLUGIN)
    assert "'dcx'" not in code.qiskit_edit.toPlainText()
    assert code.qasm_edit.toPlainText() == typed


# ── 版面：存、還原、重設 ─────────────────────────────────
def test_a_saved_layout_with_the_plugin_panel_restores_only_when_the_panel_exists(plug) -> None:
    gui, host = plug
    docking = gui.window.docking
    host.enable(PLUGIN)
    saved = docking.save_state()
    assert PANEL in saved["all_panels"]
    assert docking.restore_state(saved)  # 面板都在：還原成功
    host.disable(PLUGIN)
    settle()
    assert not docking.restore_state(saved)  # 面板少了：回傳 False，呼叫端改用預設版面
    host.enable(PLUGIN)
    assert docking.restore_state(saved)


def test_resetting_the_layout_keeps_the_plugin_panel_open(plug) -> None:
    gui, host = plug
    docking = gui.window.docking
    host.enable(PLUGIN)
    docking.reset_layout()
    settle()
    assert PANEL in docking.docks and docking.is_panel_open(PANEL)
    host.disable(PLUGIN)
    assert PANEL not in docking.docks


def test_builtin_workspaces_keep_an_open_plugin_panel_and_the_user_can_close_and_reopen_it(
    plug,
) -> None:
    """切換內建工作區不會把使用者開著的外掛面板關掉（報告截圖模式例外）；自己關掉的不會被打開。"""
    gui, host = plug
    docking = gui.window.docking
    host.enable(PLUGIN)
    workspaces = gui.ctx.services["workspaces"]
    assert workspaces.switch("builtin.analysis")
    assert PANEL in docking.docks and docking.is_panel_open(PANEL)
    docking.hide_panel(PANEL)
    assert workspaces.switch("builtin.edit")
    assert not docking.is_panel_open(PANEL)  # 自己關掉的，切換後不會被打開
    assert gui.ctx.run_command(SHOW)
    assert docking.is_panel_open(PANEL)
    assert workspaces.switch("builtin.report")  # 報告截圖模式：乾淨，不留外掛面板
    assert not docking.is_panel_open(PANEL)
    host.disable(PLUGIN)
    assert workspaces.switch("builtin.edit")


def test_the_plugin_panel_can_be_removed_while_it_is_hidden_or_floating(plug) -> None:
    gui, host = plug
    docking = gui.window.docking
    host.enable(PLUGIN)
    docking.hide_panel(PANEL)
    host.disable(PLUGIN)  # 關著的面板也要能乾淨地移除
    settle()
    assert PANEL not in docking.docks
    host.enable(PLUGIN)
    assert docking.is_panel_open(PANEL)  # 重新啟用：面板回來，而且是開著的
    host.disable(PLUGIN)


def test_the_outlines_and_grips_stay_consistent_after_many_cycles(plug) -> None:
    from qcs.gui.docking.host import FolderOutline

    gui, host = plug
    for _ in range(4):
        host.enable(PLUGIN)
        host.disable(PLUGIN)
        settle()
    window = gui.window
    live_areas = {
        _cpp_id(d.dockAreaWidget()) for d in window.docking.docks.values() if d.dockAreaWidget()
    }
    outlines = window.findChildren(FolderOutline)
    # 每個還在的面板區域一個外框，不多也不少（不會越積越多）
    assert {_cpp_id(o.area) for o in outlines if o.area is not None} == live_areas
    assert len(outlines) == len(live_areas)


def test_a_closed_gate_palette_leaves_nothing_listening_to_the_global_gate_registry(gui) -> None:
    """GATES 是整個程式共用的：面板被銷毀後，它不能還留在接收者名單裡（下次閘有變動就會去叫它）。"""
    from qcs.gui.panels.gate_palette import GatePalette

    baseline = len(GATES.changed._slots)
    palette = GatePalette(gui.ctx)
    assert len(GATES.changed._slots) == baseline + 1
    palette.deleteLater()
    settle()
    assert len(GATES.changed._slots) == baseline
