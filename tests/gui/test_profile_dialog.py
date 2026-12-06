"""匯出與匯入設定檔的視窗。檔案選擇與訊息方塊都換成假的，測試才不會卡在系統對話框。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QLabel, QMessageBox

from qcs.app.profile import Profile, build_profile, save_profile
from qcs.gui.dialogs.profile_dialog import (
    ProfileImportDialog,
    export_profile,
    import_profile,
)

pytestmark = pytest.mark.gui

THEME = {"id": "my-theme", "title": "我的主題", "base": "dark", "tokens": {}}


@pytest.fixture
def boxes(monkeypatch):
    """記下所有彈出的訊息方塊（靜態的 information／warning）。"""
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(
        QMessageBox, "information", lambda parent, title, text, *a, **k: shown.append((title, text))
    )
    monkeypatch.setattr(
        QMessageBox, "warning", lambda parent, title, text, *a, **k: shown.append((title, text))
    )
    return shown


def test_the_two_commands_exist_and_appear_among_the_settings_pages(gui) -> None:
    from qcs.app.settings_search import search

    ctx = gui.ctx
    assert ctx.commands.get("settings.profile_export") is not None
    assert ctx.commands.get("settings.profile_import") is not None
    found = {p.command.id for p in search(ctx, "設定檔").pages}
    assert {"settings.profile_export", "settings.profile_import"} <= found
    assert "settings.profile_export" in {p.command.id for p in search(ctx, "backup").pages}


def test_exporting_writes_the_file_and_says_what_is_and_is_not_inside(gui, tmp_path, boxes) -> None:
    ctx = gui.ctx
    ctx.settings.set("sim.shots", 1234)
    saved = export_profile(ctx, gui.window, tmp_path / "mine")
    assert saved == tmp_path / "mine.qcsprofile"
    assert json.loads(saved.read_text("utf-8"))["settings"]["sim.shots"] == 1234
    (_title, text) = boxes[-1]
    assert str(saved) in text and "設定 1 項" in text
    assert "不包含" in text and "IBM Quantum token" in text


def test_importing_shows_a_preview_with_what_will_be_replaced_and_what_is_added(
    gui, tmp_path
) -> None:
    profile = Profile(
        settings={"sim.shots": 100},
        keymap={"edit.undo": ["Ctrl+Alt+U"]},
        themes={"t.json": json.dumps(THEME)},
        enabled_plugins=["com.example.dangerous"],
    )
    file = save_profile(tmp_path / "p", profile)
    dialog = import_profile(gui.ctx, gui.window, file)
    assert isinstance(dialog, ProfileImportDialog)
    boxes_ = dialog.boxes
    assert boxes_["settings"].text() == "設定 1 項（取代目前的）"
    assert boxes_["themes"].text() == "主題 1 個（加進來，同名的覆蓋）"
    assert [c for c, b in boxes_.items() if b.isEnabled()] == ["settings", "keymap", "themes"]
    assert dialog.chosen() == {"settings", "keymap", "themes"}
    assert "t.json" in boxes_["themes"].toolTip()
    texts = [label.text() for label in dialog.findChildren(QLabel)]
    assert any("com.example.dangerous" in t and "不會啟用" in t for t in texts)
    dialog.reject()


def test_the_import_button_needs_at_least_one_checked_category(gui, tmp_path) -> None:
    file = save_profile(tmp_path / "p", Profile(settings={"sim.shots": 100}))
    dialog = import_profile(gui.ctx, gui.window, file)
    assert dialog.ok_button.isEnabled()
    dialog.boxes["settings"].setChecked(False)
    assert not dialog.ok_button.isEnabled()
    dialog.reject()


def test_importing_applies_only_the_checked_categories_and_shows_the_result(gui, tmp_path) -> None:
    ctx = gui.ctx
    ctx.settings.set("sim.seed", 7)
    profile = Profile(
        settings={"sim.shots": 100},
        keymap={"edit.undo": ["Ctrl+Alt+U"]},
        workspaces={"好": {"layout": {}, "overrides": {}}},
    )
    dialog = import_profile(ctx, gui.window, save_profile(tmp_path / "p", profile))
    dialog.boxes["settings"].setChecked(False)
    dialog.apply()
    assert ctx.settings.get("sim.seed") == 7  # 沒勾設定：沒被取代
    assert ctx.keymap.overrides == {"edit.undo": ["Ctrl+Alt+U"]}
    assert ctx.workspaces.get("好") is not None
    assert dialog.report.backup is not None and dialog.report.backup.exists()
    assert "已匯入：快捷鍵 1 項、工作區 1 個" in dialog.result_text
    assert str(dialog.report.backup) in dialog.result_text
    ctx.services["profile_result"].close()


def test_an_imported_theme_can_be_selected_by_the_imported_settings(gui, tmp_path) -> None:
    """匯入的順序：主題先於設定，設定裡的 appearance.theme 才不會指向一個還不存在的主題。"""
    ctx = gui.ctx
    profile = Profile(
        settings={"appearance.theme": "my-theme"}, themes={"anything.json": json.dumps(THEME)}
    )
    dialog = import_profile(ctx, gui.window, save_profile(tmp_path / "p", profile))
    dialog.apply()
    assert ctx.settings.get("appearance.theme") == "my-theme"
    assert "my-theme" in gui.theme.user_themes
    assert not gui.theme.warnings  # 沒有「找不到主題」的提醒
    ctx.services["profile_result"].close()


def test_warnings_are_listed_in_the_result_and_the_icon_warns(gui, tmp_path) -> None:
    profile = Profile(settings={"sim.shots": -1}, themes={"bad.json": "{nope"})
    dialog = import_profile(gui.ctx, gui.window, save_profile(tmp_path / "p", profile))
    dialog.apply()
    assert "有 2 項沒有匯入或需要注意" in dialog.result_text
    assert "bad.json" in dialog.result_text and "sim.shots" in dialog.result_text
    assert gui.ctx.services["profile_result"].icon() == QMessageBox.Icon.Warning
    gui.ctx.services["profile_result"].close()


def test_a_scale_change_says_a_restart_is_needed(gui, tmp_path) -> None:
    gui.ctx.services["ui_scale_at_launch"] = 100
    profile = Profile(settings={"appearance.scale": 150})
    dialog = import_profile(gui.ctx, gui.window, save_profile(tmp_path / "p", profile))
    dialog.apply()
    assert "重新啟動" in dialog.result_text
    gui.ctx.services["profile_result"].close()


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("{not json", "JSON"),
        ('{"format": "other"}', "不是 Qircuit Studio 的設定檔"),
        ('{"format": "qcsprofile", "format_version": 99}', "更新程式"),
    ],
)
def test_a_bad_file_gets_a_plain_message_and_no_window(
    gui, tmp_path, boxes, content, reason
) -> None:
    bad = tmp_path / "bad.qcsprofile"
    bad.write_text(content, "utf-8")
    before = dict(gui.ctx.settings.export_values())
    assert import_profile(gui.ctx, gui.window, bad) is None
    assert reason in boxes[-1][1] and "不能匯入" in boxes[-1][1]
    assert gui.ctx.settings.export_values() == before


def test_the_round_trip_from_the_running_program(gui, tmp_path, boxes) -> None:
    """從視窗匯出 → 改亂設定 → 匯入，設定回來。"""
    ctx = gui.ctx
    ctx.settings.set("sim.shots", 555)
    ctx.keymap.set_keys("edit.undo", ["Ctrl+Alt+U"])
    file = export_profile(ctx, gui.window, tmp_path / "rt")
    ctx.settings.set("sim.shots", 1)
    ctx.keymap.reset_all()
    dialog = import_profile(ctx, gui.window, file)
    dialog.apply()
    assert ctx.settings.get("sim.shots") == 555
    assert ctx.keymap.overrides == {"edit.undo": ["Ctrl+Alt+U"]}
    ctx.services["profile_result"].close()
    assert build_profile(ctx).settings["sim.shots"] == 555
