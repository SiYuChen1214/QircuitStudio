"""外掛管理頁：清單、啟用與停用、錯誤說明、安全模式、重新掃描。"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from qcs.app.edits import AddOperation
from qcs.core.gates import GATES
from qcs.gui.dialogs import plugins_dialog
from qcs.gui.dialogs.plugins_dialog import PluginsDialog

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]
GATE_PLUGIN = "com.qcircuitstudio.example-gate-panel"
HELLO = "com.qcircuitstudio.example-hello"
QUIRK_PLUGIN = "com.qcircuitstudio.example-quirk-export"
SAMPLER_PLUGIN = "com.qcircuitstudio.example-basic-sampler"
PANEL = f"{GATE_PLUGIN}.stats"


def write_plugin(folder: Path, plugin_id: str, body: str, api_version: str = "1") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plugin.toml").write_text(
        f'id = "{plugin_id}"\nname = "{plugin_id}"\nversion = "1"\napi_version = "{api_version}"\n',
        encoding="utf-8",
    )
    (folder / "__init__.py").write_text(body, encoding="utf-8")


@pytest.fixture
def dialog(gui, paths, qtbot):
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")
    gui.ctx.plugins.discover()
    gui.ctx.run_command("settings.plugins")
    dlg = gui.ctx.services["plugins_dialog"]
    assert isinstance(dlg, PluginsDialog)
    qtbot.addWidget(dlg)  # 測試結束時由 qtbot 關閉（關掉就釋放，之後不能再碰它）
    dlg.confirm_enable = lambda info: True  # 預設同意；要測「不同意」的測試自己換掉
    yield dlg
    for pid in (GATE_PLUGIN, "broken", "late", "clash"):
        GATES.unregister_owner(pid)


def select(dialog: PluginsDialog, plugin_id: str) -> None:
    for row in range(dialog.list.count()):
        item = dialog.list.item(row)
        if item.data(0x0100) == plugin_id:  # Qt.UserRole
            dialog.list.setCurrentRow(row)
            return
    raise AssertionError(f"清單裡沒有 {plugin_id}")


def test_the_list_shows_every_plugin_disabled_by_default(dialog) -> None:
    ids = [dialog.list.item(i).data(0x0100) for i in range(dialog.list.count())]
    assert set(ids) == {HELLO, GATE_PLUGIN, QUIRK_PLUGIN, SAMPLER_PLUGIN}  # 四個範例外掛
    for i in range(dialog.list.count()):
        assert "已停用" in dialog.list.item(i).text()  # D7：新外掛預設停用
    assert not dialog.empty_label.isVisible()


def test_enabling_asks_first_and_a_no_changes_nothing(gui, dialog) -> None:
    select(dialog, GATE_PLUGIN)
    asked: list[str] = []
    dialog.confirm_enable = lambda info: (asked.append(info.name), False)[1]
    dialog.toggle_button.click()
    assert asked == [gui.ctx.plugins.plugins[GATE_PLUGIN].name]  # 名稱是中英並排的
    assert asked[0].startswith("範例外掛：閘與面板")
    assert gui.ctx.plugins.plugins[GATE_PLUGIN].status == "disabled"
    assert "dcx" not in GATES


def test_the_real_confirmation_mentions_the_risk_and_defaults_to_no(
    gui, dialog, monkeypatch
) -> None:
    seen: dict = {}

    def fake_question(parent, title, text, buttons, default):
        seen.update(title=title, text=text, default=default)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", fake_question)
    select(dialog, GATE_PLUGIN)
    assert dialog._ask_enable(gui.ctx.plugins.plugins[GATE_PLUGIN]) is False
    assert "會在你的電腦上執行" in seen["text"] and "範例外掛：閘與面板" in seen["text"]
    assert seen["default"] == QMessageBox.StandardButton.No


def test_enabling_from_the_page_makes_the_gate_and_panel_appear_at_once(gui, dialog) -> None:
    select(dialog, GATE_PLUGIN)
    assert dialog.toggle_button.text() == "啟用"
    dialog.toggle_button.click()
    docking = gui.window.docking
    assert PANEL in docking.docks and "dcx" in GATES
    assert "已啟用" in dialog.status_label.text() and dialog.toggle_button.text() == "停用"
    provides = dialog.provides_label.text()
    assert "閘：dcx" in provides and f"面板：{PANEL}" in provides
    assert dialog.reload_button.isVisible() or not dialog.reload_button.isHidden()


def test_disabling_from_the_page_removes_them_at_once(gui, dialog) -> None:
    select(dialog, GATE_PLUGIN)
    dialog.toggle_button.click()  # 啟用
    dialog.toggle_button.click()  # 停用
    assert PANEL not in gui.window.docking.docks and "dcx" not in GATES
    assert "已停用" in dialog.status_label.text()
    assert dialog.toggle_button.text() == "啟用"


def test_disabling_while_the_circuit_uses_the_gate_explains_and_keeps_it_enabled(
    gui, dialog, monkeypatch
) -> None:
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda p, t, text, *a, **k: shown.append((t, text)))
    select(dialog, GATE_PLUGIN)
    dialog.toggle_button.click()
    gui.ctx.document.execute(AddOperation("dcx", (0, 1)))
    dialog.toggle_button.click()  # 想停用
    assert shown and "dcx" in shown[0][1] and "請先" in shown[0][1]
    assert gui.ctx.plugins.plugins[GATE_PLUGIN].status == "enabled"
    assert PANEL in gui.window.docking.docks
    assert "已啟用" in dialog.status_label.text()


def test_a_broken_plugin_is_marked_failed_with_plain_words_and_technical_detail(
    gui, dialog, paths
) -> None:
    write_plugin(paths.user_plugins_dir / "broken", "broken", "def register(api):\n    1 / 0\n")
    dialog.rescan()
    select(dialog, "broken")
    dialog.toggle_button.click()
    assert "載入失敗" in dialog.status_label.text()
    assert "已經自動停用" in dialog.explain_label.text()
    assert "ZeroDivisionError" in dialog.technical_label.text()
    assert dialog.toggle_button.text() == "重新嘗試"
    assert "ZeroDivisionError" not in dialog.explain_label.text()  # 白話那段不放術語
    # 修好之後按「重新嘗試」
    write_plugin(paths.user_plugins_dir / "broken", "broken", "def register(api):\n    pass\n")
    dialog.toggle_button.click()
    assert gui.ctx.plugins.plugins["broken"].status == "enabled"
    assert not dialog.explain_label.isVisible()


def test_an_incompatible_plugin_cannot_be_enabled_and_says_which_versions(
    gui, dialog, paths
) -> None:
    write_plugin(paths.user_plugins_dir / "late", "late", "def register(api): pass\n", "9")
    dialog.rescan()
    select(dialog, "late")
    assert "版本不相容" in dialog.status_label.text()
    assert "9" in dialog.explain_label.text() and "1" in dialog.explain_label.text()
    assert not dialog.toggle_button.isEnabled()


def test_safe_mode_shows_a_banner_and_blocks_enabling(gui, dialog) -> None:
    gui.ctx.services["safe_mode"] = True
    select(dialog, GATE_PLUGIN)
    dialog.refresh()
    dialog.safe_banner.setVisible(True)
    assert not dialog.toggle_button.isEnabled()
    assert "安全模式" in dialog.safe_banner.text()


def test_an_empty_plugins_folder_shows_a_helpful_empty_state(gui, paths, qtbot) -> None:
    gui.ctx.plugins.discover()  # 這個測試沒有複製範例外掛：資料夾是空的
    dlg = PluginsDialog(gui.ctx)
    qtbot.addWidget(dlg)
    assert dlg.list.count() == 0
    assert not dlg.empty_label.isHidden()
    assert "plugins\\examples\\" in dlg.empty_label.text() and "重新掃描" in dlg.empty_label.text()
    assert not dlg.toggle_button.isVisible()


def test_rescan_finds_a_plugin_added_while_the_page_is_open_and_it_starts_disabled(
    gui, dialog, paths
) -> None:
    before = dialog.list.count()
    write_plugin(paths.user_plugins_dir / "late2", "late2", "def register(api): pass\n")
    assert dialog.list.count() == before  # 還沒掃描
    dialog.rescan()
    assert dialog.list.count() == before + 1
    select(dialog, "late2")
    assert "已停用" in dialog.status_label.text()
    assert gui.ctx.plugins.plugins["late2"].status == "disabled"


def test_reload_picks_up_changes_to_the_plugin_code(gui, dialog, paths) -> None:
    write_plugin(
        paths.user_plugins_dir / "dev",
        "dev",
        "def register(api):\n    api.add_strings({'dev.v': 'one'})\n",
    )
    dialog.rescan()
    select(dialog, "dev")
    dialog.toggle_button.click()
    assert gui.ctx.tr("dev.v") == "one"
    write_plugin(
        paths.user_plugins_dir / "dev",
        "dev",
        "def register(api):\n    api.add_strings({'dev.v': 'two'})\n",
    )
    dialog.reload_button.click()
    assert gui.ctx.tr("dev.v") == "two"
    assert gui.ctx.plugins.plugins["dev"].status == "enabled"


def test_the_folder_button_opens_the_user_plugins_folder(gui, dialog, monkeypatch) -> None:
    opened: list[Path] = []
    monkeypatch.setattr(plugins_dialog, "open_folder", lambda folder: opened.append(folder))
    dialog.folder_button.click()
    assert opened == [gui.ctx.paths.user_plugins_dir]


def test_the_settings_window_gains_and_loses_the_plugins_setting_live(gui, dialog) -> None:
    from qcs.gui.dialogs.settings_dialog import SettingsDialog

    settings_window = SettingsDialog(gui.ctx)
    setting = f"{HELLO}.name"
    assert setting not in settings_window.rows
    select(dialog, HELLO)
    dialog.toggle_button.click()
    assert setting in settings_window.rows
    assert any(
        "外掛：" in lbl.text()
        for lbl in settings_window.rows[setting].findChildren(type(dialog.name_label))
    )
    dialog.toggle_button.click()
    assert setting not in settings_window.rows
    settings_window.reject()


def test_the_settings_window_lists_the_plugin_page(gui) -> None:
    from qcs.app.settings_search import search

    assert "settings.plugins" in {p.command.id for p in search(gui.ctx, "外掛").pages}
    assert "settings.plugins" in {p.command.id for p in search(gui.ctx, "plugin").pages}
