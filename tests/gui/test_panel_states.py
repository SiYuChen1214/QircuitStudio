"""所有面板與視窗的空白狀態、白話說明：沒有未翻譯的字串鍵、沒有露出例外文字、出錯時有替身說明頁。

第 3 階段的驗收項目「所有面板都有空白狀態與白話錯誤訊息」：這裡用一個通用的檢查，
在各種狀態下（空電路、有電路沒結果、有結果、中途測量、Qiskit 還沒載入）把每個面板與每個
對話框裡所有會顯示的文字掃一遍。
"""

from __future__ import annotations

import re

import pytest
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QTabBar,
    QWidget,
)

from qcs.app.edits import AddOperation
from qcs.app.panels import PanelSpec
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui

# 長得像字串鍵：小寫英文、數字、底線用點分開（例如 results.empty.hist.title）
KEY_LIKE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
LEAKS = ("Traceback", "Error:", "Exception", "NoneType", "object at 0x", "<built-in", "KeyError")


def collect_texts(root: QWidget) -> list[tuple[str, str]]:
    """（來源, 文字）：標籤、按鈕、群組標題、分頁、下拉選單的選項、輸入框的提示。"""
    found: list[tuple[str, str]] = []

    def add(source: str, text: str) -> None:
        text = (text or "").strip()
        if text:
            found.append((source, text))

    for widget in [root, *root.findChildren(QWidget)]:
        name = f"{type(widget).__name__}#{widget.objectName()}"
        if isinstance(widget, QLabel | QAbstractButton):
            add(name, widget.text())
        elif isinstance(widget, QGroupBox):
            add(name, widget.title())
        elif isinstance(widget, QTabBar):
            for i in range(widget.count()):
                add(name, widget.tabText(i))
        elif isinstance(widget, QComboBox):
            for i in range(widget.count()):
                add(name, widget.itemText(i))
        elif isinstance(widget, QLineEdit):
            add(name, widget.placeholderText())
    return found


def problems_in(root: QWidget) -> list[str]:
    bad = []
    for source, text in collect_texts(root):
        if KEY_LIKE.match(text):
            bad.append(f"{source}: 未翻譯的字串鍵 {text!r}")
        for leak in LEAKS:
            if leak in text:
                bad.append(f"{source}: 露出了技術文字 {text[:60]!r}")
    return bad


def raise_all_panels(gui) -> None:
    """結果面板看不到的時候不會重畫：像使用者一樣一個一個切到前面。"""
    for dock in gui.window.docking.docks.values():
        dock.toggleView(True)
        dock.raise_()
        QApplication.processEvents()


def audit_panels(gui) -> list[str]:
    raise_all_panels(gui)
    bad: list[str] = []
    for panel_id, dock in gui.window.docking.docks.items():
        widget = dock.widget()
        if widget is not None:
            bad += [f"[{panel_id}] {p}" for p in problems_in(widget)]
    return bad


# ── 各種狀態下，每個面板都沒有未翻譯的字串或技術文字 ──────────
def test_panels_in_the_fresh_empty_state(gui) -> None:
    assert audit_panels(gui) == []


def test_panels_with_a_circuit_but_no_result_yet(gui) -> None:
    ctx = gui.ctx
    for gate, qubits in (("h", (0,)), ("cx", (0, 1)), ("rx", (1,))):
        ctx.document.execute(AddOperation(gate, qubits))
    ctx.selection.set({ctx.document.model.operations[0].id})
    assert audit_panels(gui) == []


def test_panels_after_a_simulation_has_run(gui, qtbot) -> None:
    apply_bell_noise_preset(gui.ctx)
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.results.result is not None, timeout=120000)
    assert audit_panels(gui) == []


def test_panels_when_the_circuit_has_a_mid_circuit_measurement(gui) -> None:
    ctx = gui.ctx
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("measure", (0,), clbits=(0,)))
    ctx.document.execute(AddOperation("h", (0,)))  # 測量後還有閘：沒有單一的純態
    assert audit_panels(gui) == []


def test_panels_while_qiskit_is_still_loading(gui) -> None:
    gui.ctx.qiskit_ready = False
    gui.ctx.qiskit_ready_changed.emit()
    assert audit_panels(gui) == []


def test_panels_with_many_qubits_and_in_a_tiny_circuit(gui) -> None:
    from qcs.app.edits import AddQubit

    ctx = gui.ctx
    for _ in range(12):
        ctx.document.execute(AddQubit())
    assert audit_panels(gui) == []


# ── 每個對話框 ───────────────────────────────────────────
DIALOG_COMMANDS = [
    ("settings.open", "settings_dialog"),
    ("settings.appearance", "appearance_dialog"),
    ("settings.keymap", "keymap_dialog"),
    ("settings.snippets", "snippets_dialog"),
    ("settings.plugins", "plugins_dialog"),
    ("workspace.manage", "workspace_dialog"),
    ("template.browse", "template_dialog"),
    ("export.figures", "export_dialog"),
    ("gate.new_matrix", "matrix_dialog"),
]


@pytest.mark.parametrize(("command", "service"), DIALOG_COMMANDS)
def test_every_dialog_is_fully_translated(gui, command, service) -> None:
    assert gui.ctx.run_command(command)
    dialog = gui.ctx.services[service]
    try:
        assert problems_in(dialog) == []
        assert dialog.windowTitle() and not KEY_LIKE.match(dialog.windowTitle())
    finally:
        dialog.reject()


def test_the_assign_and_import_dialogs_are_fully_translated(gui, tmp_path) -> None:
    from qcs.app.profile import Profile, save_profile
    from qcs.gui.dialogs.assign_qubits_dialog import AssignQubitsDialog
    from qcs.gui.dialogs.profile_dialog import import_profile

    ctx = gui.ctx
    edit = AddOperation("cx", (0, 1))
    ctx.document.execute(edit)
    assign = AssignQubitsDialog(ctx, edit.created_id)
    assert problems_in(assign) == []
    profile = Profile(
        settings={"sim.shots": 100},
        keymap={"edit.undo": ["Ctrl+Alt+U"]},
        workspaces={"好": {"layout": {}, "overrides": {}}},
        enabled_plugins=["com.example.x"],
    )
    dialog = import_profile(ctx, gui.window, save_profile(tmp_path / "p", profile))
    assert problems_in(dialog) == []
    dialog.reject()


# ── 所有命令、設定、面板的名稱都有翻譯 ─────────────────────
def test_every_command_setting_and_panel_has_readable_text(gui) -> None:
    ctx = gui.ctx
    missing: list[str] = []
    for cmd in ctx.commands:
        if not ctx.catalog.has(cmd.title_key) and not cmd.title_literal:
            missing.append(f"命令 {cmd.id} 的標題 {cmd.title_key}")
        if not ctx.catalog.has(cmd.category):
            missing.append(f"命令 {cmd.id} 的分類 {cmd.category}")
    for spec in ctx.setting_specs:
        for key in (spec.title_key, spec.description_key, spec.section):
            if key and not ctx.catalog.has(key):
                missing.append(f"設定 {spec.id} 的 {key}")
    for panel in ctx.panels:
        if not ctx.catalog.has(panel.title_key) and not panel.title_literal:
            missing.append(f"面板 {panel.id} 的標題 {panel.title_key}")
    assert missing == []


# ── 空白狀態的內容 ───────────────────────────────────────
def test_the_result_panels_explain_how_to_get_a_result_when_there_is_none(gui) -> None:
    raise_all_panels(gui)
    docks = gui.window.docking.docks
    hist = " ".join(t for _s, t in collect_texts(docks["results.histogram"].widget()))
    numbers = " ".join(t for _s, t in collect_texts(docks["results.numbers"].widget()))
    assert "還沒有結果" in hist and "執行" in hist
    assert "執行" in numbers
    inspector = " ".join(t for _s, t in collect_texts(docks["gate.inspector"].widget()))
    assert "點一下電路上的閘" in inspector


def test_searching_the_gate_palette_for_nothing_says_so_and_clearing_hides_it(gui) -> None:
    palette = gui.window.docking.docks["gates.palette"].widget()
    assert palette.no_match.isHidden()
    palette.search.setText("zzzqqq")
    assert not palette.no_match.isHidden()
    assert "zzzqqq" in palette.no_match.text() and "沒有符合" in palette.no_match.text()
    palette.search.setText("h")
    assert palette.no_match.isHidden()  # 找得到：不顯示
    palette.search.setText("zzzqqq")
    palette.search.setText("")
    assert palette.no_match.isHidden()


# ── 面板建不起來：放說明頁，不讓整個視窗跟著失敗 ──────────────
def test_a_panel_whose_factory_raises_gets_a_plain_explanation_instead(gui) -> None:
    ctx, docking = gui.ctx, gui.window.docking

    def broken(_ctx):
        raise RuntimeError("boom: 內部錯誤")

    spec = PanelSpec(
        id="test.broken", title_key="test.broken", factory=broken, title_literal="壞掉的面板",
        default_area="center", relative_to="code.view",
    )  # fmt: skip
    before = set(docking.docks)
    ctx.panels.register(spec)  # 註冊表通知 → sync_panels 加上它
    assert "test.broken" in docking.docks
    widget = docking.docks["test.broken"].widget()
    assert widget.objectName() == "PanelFailed"
    texts = " ".join(t for _s, t in collect_texts(widget))
    assert "「壞掉的面板」面板載入失敗" in texts and "其他面板不受影響" in texts
    assert "RuntimeError: boom" in texts  # 技術細節收在最下面，還是看得到
    assert before <= set(docking.docks)  # 其他面板都還在
    ctx.panels.unregister("test.broken")
    assert "test.broken" not in docking.docks


# ── 錯誤對話框：具體訊息放最前面 ─────────────────────────────
def test_the_error_dialog_leads_with_the_specific_message(gui) -> None:
    window = gui.window
    gui.ctx.report_error("test", ValueError("電路裡還有用到「外掛」的閘（dcx）。請先刪除。"))
    box = window._error_boxes[-1]
    lines = box.informativeText().splitlines()
    assert lines[0] == "電路裡還有用到「外掛」的閘（dcx）。請先刪除。"
    assert "不符合條件" in lines[1]
    assert box.text() == "這個操作不能執行"
    box.close()


def test_a_missing_file_error_says_which_file_and_what_to_do(gui) -> None:
    gui.ctx.report_error("test", FileNotFoundError(2, "系統找不到指定的檔案。", "D:/x/demo.qcs"))
    box = gui.window._error_boxes[-1]
    assert box.text() == "找不到檔案"
    assert "demo.qcs" in box.informativeText() and "重新選擇" in box.informativeText()
    box.close()


def test_an_unexpected_error_still_gets_a_calm_message_and_hides_the_traceback(gui) -> None:
    gui.ctx.report_error("test", RuntimeError("boom"))
    box = gui.window._error_boxes[-1]
    assert "boom" not in box.informativeText() and "boom" not in box.text()
    assert "boom" in box.detailedText()  # 技術細節收在詳細資料
    box.close()


# ── 檢查本身有效：真的有掃到東西，也真的抓得到問題 ───────────────
def test_the_audit_really_looks_at_the_panels_and_catches_problems(gui) -> None:
    raise_all_panels(gui)
    docks = gui.window.docking.docks
    scanned = sum(len(collect_texts(d.widget())) for d in docks.values() if d.widget() is not None)
    assert scanned >= 40  # 空的掃描什麼都抓不到
    canvas_panel = docks["gate.inspector"].widget()
    planted = QLabel("results.empty.hist.title", canvas_panel)  # 漏翻譯的字串鍵
    planted2 = QLabel("Traceback (most recent call last):", canvas_panel)  # 露出的例外文字
    found = problems_in(canvas_panel)
    assert any("未翻譯的字串鍵" in p for p in found)
    assert any("露出了技術文字" in p for p in found)
    planted.deleteLater()
    planted2.deleteLater()


def test_the_numbers_panel_computes_each_exact_value_once(gui, qtbot, monkeypatch) -> None:
    """⟨ZZ⟩ 與奇同位機率來自同一個期望值。位元多時這一步要掃過幾百萬個振幅，又在介面執行緒上。"""
    from qcs.gui.panels import results

    asked = []
    real = results.analytic_parity
    monkeypatch.setattr(
        results, "analytic_parity", lambda state, basis: asked.append(basis) or real(state, basis)
    )
    gui.ctx.settings.set("sim.noise_enabled", False)
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(
        lambda: gui.ctx.results.result is not None and not gui.ctx.results.running, timeout=120000
    )
    raise_all_panels(gui)
    panel = gui.window.docking.docks["results.numbers"].widget()
    asked.clear()
    panel.refresh()
    assert sorted(asked) == ["X", "Z"]
    assert panel.values["zz"].text() == "+1.000" and panel.values["odd"].text() == "0.00%"
