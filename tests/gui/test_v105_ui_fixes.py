"""v1.0.5 乾淨環境測試抓到的介面問題（issue #110）。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QPushButton, QToolButton

from qcs.app.edits import AddQubit
from qcs.core.io.migrations import FormatError
from qcs.core.io.project import from_dict
from qcs.gui.qt_language import translate_qt
from qcs.gui.widgets import ribbon
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui


def test_physics_commands_follow_the_panel_buttons(gui) -> None:
    """面板上的按鈕停用了，功能區的命令卻還能點、點了沒反應。"""
    panel = gui.ctx.services["phase8_model_panel"]
    actions = gui.window.actions.actions

    def check() -> None:
        for name in ("ground", "scan", "entropy", "circuit", "export", "cancel"):
            enabled = panel.buttons[name].isEnabled()
            command = f"physics.{name}"
            assert actions[command].isEnabled() is enabled, name
            assert gui.ctx.commands.is_enabled(command, gui.ctx.command_context) is enabled

    check()
    assert not actions["physics.export"].isEnabled()  # 還沒計算
    panel.method.setCurrentIndex(panel.method.findData("mps"))
    check()
    assert not actions["physics.ground"].isEnabled()


def test_reset_layout_in_beginner_mode_keeps_the_beginner_layout(gui) -> None:
    gui.ctx.run_command("ui.mode.beginner")
    beginner = set(gui.window.docking.open_panel_ids())
    gui.window.docking.show_panel("code.view")
    assert gui.ctx.run_command("view.reset_layout")
    assert set(gui.window.docking.open_panel_ids()) == beginner
    assert gui.window.workspaces.current == "builtin.beginner"


@pytest.mark.parametrize("mode", ["beginner", "research"])
def test_large_text_is_not_cut_off_in_the_top_rows(qapp, qtbot, paths, mode) -> None:
    gui = make_gui(qapp, qtbot, paths)
    gui.ctx.settings.set("ui.mode", mode)
    gui.ctx.settings.set("appearance.font_size", 20)
    gui.window.resize(1280, 720)
    QApplication.processEvents()
    toolbar = gui.window.toolbar
    buttons = [
        *toolbar.findChildren(QPushButton),
        *toolbar.findChildren(QToolButton, "RibbonButton"),
    ]
    shown = [b for b in buttons if b.isVisible() and b.text()]
    assert shown
    for button in shown:
        assert button.height() >= button.fontMetrics().height(), (button.text(), button.height())


def test_top_rows_follow_the_line_height_of_the_font(gui, monkeypatch) -> None:
    """Windows 上 Noto Sans TC 20 px 的行高是 29，比「22＋字級差」多 1 px（issue #140）。"""
    monkeypatch.setattr(ribbon, "line_height", lambda size: size + 12)

    def segment_heights() -> set[int]:
        QApplication.processEvents()
        toolbar = gui.window.toolbar
        controls = (toolbar.ui_mode_control, toolbar.mode_control)
        return {b.height() for c in controls for b in c.findChildren(QPushButton)}

    for size, expected in ((20, 32), (14, ribbon.ITEM_HEIGHT), (20, 32)):
        gui.ctx.settings.set("appearance.font_size", size)
        assert segment_heights() == {expected}, size


@pytest.mark.parametrize(
    "circuit",
    [
        None,
        {"num_qubits": 1, "next_id": 1, "operations": None},
        {"num_qubits": 1, "next_id": 1, "operations": [None]},
    ],
)
def test_a_damaged_project_is_explained_without_python_messages(circuit) -> None:
    with pytest.raises(FormatError) as caught:
        from_dict({"format_version": 8, "circuit": circuit, "experiment": {}})
    assert "object" not in str(caught.value) and "損毀" in str(caught.value)


def test_a_qasm_file_that_is_not_utf8_is_explained(gui, tmp_path, monkeypatch) -> None:
    path = tmp_path / "big5.qasm"
    path.write_bytes("// 量子".encode("big5"))
    monkeypatch.setattr(gui.window.files, "pick_open_path", lambda *_a: path)
    errors = []
    gui.ctx.error_occurred.connect(errors.append)
    gui.window.files.import_qasm()
    assert "UTF-8" in errors[0].message and "codec" not in errors[0].message


def test_dock_tooltips_are_chinese(qapp) -> None:
    translate_qt(qapp, "zh_TW")
    try:
        assert qapp.translate("QObject", "List All Tabs") == "列出所有分頁"
    finally:
        translate_qt(qapp, "en")


def test_loading_backends_selects_one_that_fits(gui, paths, monkeypatch, qtbot) -> None:
    import shutil
    import sys

    from tests.app.test_ibm_plugin import FakeKeyring
    from tests.gui.test_ibm_panel import PANEL_ID, PLUGIN, ROOT, panel_of, wait_idle

    monkeypatch.setitem(sys.modules, "keyring", FakeKeyring())
    shutil.copytree(ROOT / "plugins" / "ibm_quantum", paths.builtin_plugins_dir / "ibm_quantum")
    gui.ctx.plugins.discover()
    gui.ctx.plugins.enable(PLUGIN)
    try:
        for _ in range(3):
            gui.ctx.document.execute(AddQubit())
        assert PANEL_ID in gui.window.docking.docks
        panel = panel_of(gui)
        panel.demo.setChecked(True)
        assert panel.load_backends()
        wait_idle(panel, qtbot)
        name = panel.backend.currentData()
        assert name and panel._backend_qubits[name] >= 5
    finally:
        gui.ctx.plugins.disable(PLUGIN)
