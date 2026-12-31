"""Issue #127 回歸測試：設定、外觀、快捷鍵、工作區、功能區與英文介面細節。"""

from __future__ import annotations

from datetime import datetime

import PySide6QtAds as ads  # noqa: N813
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QToolButton,
)

from qcs.app.keymap import keys_conflict
from qcs.app.profile import Profile, apply_profile
from qcs.gui.autosave import AutosaveController
from qcs.gui.dialogs.appearance_dialog import AppearanceDialog
from qcs.gui.dialogs.keymap_dialog import KeymapDialog
from qcs.gui.dialogs.profile_dialog import ProfileImportDialog, format_profile_time
from qcs.gui.dialogs.ribbon_visibility_dialog import PATH_ROLE, RibbonVisibilityDialog
from qcs.gui.dialogs.settings_dialog import SettingsDialog, constraint_text
from qcs.gui.qt_language import translate_qt
from qcs.gui.workspaces import WorkspaceDialog


def test_corrupted_autosave_reports_bad_backup_filename(gui) -> None:
    store = gui.window.autosave.store
    store.folder.mkdir(parents=True, exist_ok=True)
    store.path.write_text("{broken json", encoding="utf-8")
    auto = AutosaveController(gui.window, gui.ctx, store=store)
    errors = []
    gui.ctx.error_occurred.connect(errors.append)
    assert auto.offer_restore() is False
    assert (store.folder / "autosave.bad.json").exists()
    assert len(errors) == 1
    assert "autosave.bad.json" in errors[0].message


@pytest.mark.parametrize("mode", ("full", "compact"))
def test_my_tools_export_buttons_show_text_not_icon_only(gui, mode) -> None:
    gui.ctx.settings.set("ribbon.mode", mode)
    gui.ctx.settings.set(
        "ribbon.custom",
        ["file.export_latex", "file.export_qasm2", "file.export_qasm3", "file.export_script"],
    )
    QApplication.processEvents()
    ribbon = gui.window.toolbar.ribbon
    buttons = {
        b.property("commandId"): b
        for b in ribbon.findChildren(QToolButton, "RibbonButton")
        if b.property("commandId")
        in {"file.export_latex", "file.export_qasm2", "file.export_qasm3", "file.export_script"}
    }
    assert len(buttons) == 4
    for cid, btn in buttons.items():
        assert btn.toolButtonStyle() != Qt.ToolButtonStyle.ToolButtonIconOnly, cid
        assert btn.text().strip(), cid


def test_ribbon_visibility_includes_mine_and_grays_out_locked_run(gui, qtbot) -> None:
    gui.ctx.settings.set("ribbon.custom", ["file.export_latex"])
    dlg = RibbonVisibilityDialog(gui.ctx, gui.window)
    qtbot.addWidget(dlg)
    paths = {}
    for _tab_item, group_item, leaf in dlg._leaves():
        paths[group_item.data(0, PATH_ROLE)] = group_item
        paths[leaf.data(0, PATH_ROLE)] = leaf
    assert "home/mine" in paths
    assert "home/mine/file.export_latex" in paths
    run_leaf = paths["home/run/sim.run"]
    assert not (run_leaf.flags() & Qt.ItemFlag.ItemIsEnabled)
    assert run_leaf.checkState(0) == Qt.CheckState.Checked
    assert "無法隱藏" in run_leaf.text(0)
    assert run_leaf.toolTip(0)


def test_qtads_tab_context_menu_translated_in_zh_tw(qapp) -> None:
    translate_qt(qapp, "zh_TW")
    win = QMainWindow()
    mgr = ads.CDockManager(win)
    dw1 = ads.CDockWidget(mgr, "P1")
    dw2 = ads.CDockWidget(mgr, "P2")
    area = mgr.addDockWidget(ads.DockWidgetArea.CenterDockWidgetArea, dw1)
    mgr.addDockWidgetTabToArea(dw2, area)
    menu = dw1.tabWidget().buildContextMenu(None)
    labels = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert labels == ["分離視窗", "關閉", "關閉其他分頁"]
    # 未翻譯的字串維持原文，不變成空字串
    assert qapp.translate("ads::CDockManager", "Show View") == "Show View"
    win.close()


def test_profile_import_allows_checking_zero_keymap_to_clear_shortcuts(
    gui, qtbot, tmp_path
) -> None:
    gui.ctx.keymap.set_keys("edit.undo", ["Ctrl+Alt+U"])
    profile = Profile(app_version="1.0.5", created="2026-12-30T03:00:00+00:00", keymap={})
    dlg = ProfileImportDialog(gui.ctx, profile, tmp_path / "backup.qcsprofile", gui.window)
    qtbot.addWidget(dlg)
    km_box = dlg.boxes["keymap"]
    assert km_box.isEnabled()
    assert not km_box.isChecked()
    km_box.setChecked(True)
    assert dlg.ok_button.isEnabled()
    dlg.apply()
    assert gui.ctx.keymap.overrides == {}
    assert gui.ctx.tr("profile.empty") not in dlg.result_text
    if box := gui.ctx.services.get("profile_result"):
        box.close()


def test_appearance_clay_accent_matches_applied_and_orbit_copy_mentions_confirm(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.theme", "clay-light")
    dlg = AppearanceDialog(gui.ctx, gui.window)
    qtbot.addWidget(dlg)
    assert dlg.accent_hex.text().lower() == "#d97757"
    assert "確認" in dlg.orbit_note.text()
    assert "放開才套用" not in dlg.orbit_note.text()


def test_settings_numeric_out_of_range_shows_valid_range(gui, qtbot) -> None:
    dlg = SettingsDialog(gui.ctx, gui.window)
    qtbot.addWidget(dlg)
    dlg.show()
    row = dlg.rows["sim.shots"]
    edit = row.editor.lineEdit()
    edit.setText("0")
    assert row.error.isVisible()
    assert constraint_text(gui.ctx, row.spec) in row.error.text()
    edit.setText("1024")
    assert not row.error.isVisible()


def test_prefix_shortcut_conflict_and_reset_all_confirmation(gui, qtbot, monkeypatch) -> None:
    assert keys_conflict("Ctrl+K", "Ctrl+K, Ctrl+T")
    assert keys_conflict("Ctrl+K, Ctrl+T", "Ctrl+K")
    assert not keys_conflict("Ctrl+K, Ctrl+T", "Ctrl+K, Ctrl+U")

    gui.ctx.keymap.set_keys("view.zoom_in", ["Ctrl+K, Ctrl+T"])
    dlg = KeymapDialog(gui.ctx, gui.window)
    qtbot.addWidget(dlg)
    zoom_out = gui.ctx.commands.get("view.zoom_out")
    clash = dlg.conflicts_of(zoom_out, "Ctrl+K")
    assert [c.id for c in clash] == ["view.zoom_in"]

    gui.ctx.keymap.set_keys("view.zoom_out", ["Ctrl+K"])
    assert "view.zoom_in" in {cid for ids in gui.ctx.keymap.conflicts().values() for cid in ids}

    answers = iter((QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: next(answers))
    dlg.reset_all()
    assert gui.ctx.keymap.overrides  # 選 No 不應清空
    dlg.reset_all()
    assert gui.ctx.keymap.overrides == {}  # 選 Yes 才清空


def test_workspace_dialog_clears_stale_error_and_reports_slug_collision(
    gui, qtbot, monkeypatch
) -> None:
    gui.window.workspaces.save_current("MyWS")
    with pytest.raises(ValueError, match="清理檔名字元"):
        gui.ctx.workspaces.save("MyWS?", {}, {})

    dlg = WorkspaceDialog(gui.window.workspaces, gui.window)
    qtbot.addWidget(dlg)
    # 先製造改名衝突錯誤
    for i in range(dlg.list.count()):
        if dlg.list.item(i).data(Qt.ItemDataRole.UserRole) == "user.MyWS":
            dlg.list.setCurrentRow(i)
            break
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_kw: ("編輯模式", True))
    dlg.rename_selected()
    assert dlg.message.text()  # 顯示錯誤

    # 成功切換後應清除殘留錯誤文字
    dlg.list.setCurrentRow(0)
    dlg.switch_selected()
    assert dlg.message.text() == ""


def test_reload_settings_notifies_status(gui) -> None:
    seen = []
    gui.ctx.services["notify_status"] = lambda key, **kw: seen.append((key, kw))
    assert gui.ctx.run_command("settings.reload")
    assert any(key == "status.settings_reloaded" for key, _ in seen)


def test_profile_local_time_and_skipped_unrecognized_settings(gui, qtbot, tmp_path) -> None:
    iso = "2026-12-30T03:09:12+00:00"
    expected_local = datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    assert format_profile_time(iso) == expected_local

    profile = Profile(
        app_version="1.0.5",
        created=iso,
        settings={"sim.shots": 2048, "nonexistent.unknown.key": 42},
    )
    report = apply_profile(gui.ctx, profile, {"settings"}, backup=False)
    assert report.applied["settings"] == 1
    assert any("nonexistent.unknown.key" in s for s in report.skipped)

    dlg = ProfileImportDialog(gui.ctx, profile, tmp_path / "p.qcsprofile", gui.window)
    qtbot.addWidget(dlg)
    dlg.show_result(report)
    assert "nonexistent.unknown.key" in dlg.result_text
    if box := gui.ctx.services.get("profile_result"):
        box.close()


def test_full_home_model_group_and_distinct_analysis_csv_and_english_builtin_space(gui) -> None:
    gui.ctx.settings.set("ribbon.mode", "full")
    QApplication.processEvents()
    ribbon = gui.window.toolbar.ribbon

    # 完整模式常用分頁的模型群組標題應為「模型」，而非「檢視」
    home_page = ribbon._page_widgets["home"]
    group_labels = [
        lbl.text()
        for lbl in home_page.findChildren(QLabel)
        if lbl.property("qcsRole") == "ribbonGroupLabel"
    ]
    assert "模型" in group_labels
    assert "檢視" not in group_labels

    # 分析分頁的 CSV 匯出按鈕名稱應彼此區分
    analysis_page = ribbon._page_widgets["analysis"]
    csv_texts = [
        b.text()
        for b in analysis_page.findChildren(QToolButton, "RibbonButton")
        if "CSV" in b.text()
    ]
    assert len(csv_texts) == len(set(csv_texts)) == 3
    assert {"數值 CSV", "轉譯 CSV", "掃描 CSV"} == set(csv_texts)

    # 英文介面工作區內建標籤應有空格：Edit mode (built-in)
    gui.ctx.catalog.load("en")
    try:
        assert (
            f"{gui.ctx.tr('workspace.builtin.edit')}{gui.ctx.tr('workspace.manage.builtin')}"
            == "Edit mode (built-in)"
        )
    finally:
        gui.ctx.catalog.load("zh_TW")


@pytest.mark.parametrize("locale_name,decimal", [("de_DE", ","), ("fr_FR", ","), ("en_US", ".")])
def test_settings_float_accepts_qt_locale(gui, qtbot, locale_name, decimal) -> None:
    from PySide6.QtCore import QLocale

    dlg = SettingsDialog(gui.ctx, gui.window)
    qtbot.addWidget(dlg)
    dlg.show()
    row = dlg.rows["sim.p1"]
    row.editor.setLocale(QLocale(locale_name))
    row.editor.selectAll()
    qtbot.keyClicks(row.editor, "0" + decimal + "25")
    qtbot.keyClick(row.editor, Qt.Key.Key_Return)
    assert row.editor.value() == pytest.approx(0.25)
    assert gui.ctx.settings.get("sim.p1") == pytest.approx(0.25)
    # 不合法範圍仍能輸入以顯示錯誤，而非被 Qt 吞掉。
    row.editor.lineEdit().setText("1" + decimal + "5")
    assert row.error.isVisible()
    qtbot.keyClick(row.editor, Qt.Key.Key_Return)
    assert gui.ctx.settings.get("sim.p1") == pytest.approx(0.25)


def test_imported_shortcut_variations_match_qt_and_steal(gui, qtbot) -> None:
    from PySide6.QtGui import QKeySequence

    pairs = [
        ("Ctrl+K", "Ctrl+K,Ctrl+T"),
        ("Ctrl+,", "Ctrl+,,Ctrl+T"),
        ("Ctrl++", "Ctrl++,Ctrl+T"),
        ("Ctrl+K,Ctrl+T", "Ctrl+K, Ctrl+T"),
        ("Ctrl+K,Ctrl+T", "Ctrl+K, Ctrl+Y"),
    ]
    for a, b in pairs:
        lhs, rhs = QKeySequence(a), QKeySequence(b)
        conflict = lhs.matches(rhs) != QKeySequence.SequenceMatch.NoMatch or (
            rhs.matches(lhs) != QKeySequence.SequenceMatch.NoMatch
        )
        assert keys_conflict(a, b) == conflict
    gui.ctx.keymap.set_keys("view.zoom_in", ["Ctrl+K,Ctrl+T"])
    dlg = KeymapDialog(gui.ctx, gui.window)
    qtbot.addWidget(dlg)
    target = gui.ctx.commands.get("view.zoom_out")
    assert gui.ctx.commands.get("view.zoom_in") in dlg.conflicts_of(target, "Ctrl+K")


@pytest.mark.parametrize("filename", ["settings_file", "keymap_file"])
def test_reload_errors_do_not_report_success(gui, filename) -> None:
    errors, notices = [], []
    gui.ctx.error_occurred.connect(errors.append)
    gui.ctx.services["notify_status"] = lambda key, **kw: notices.append(key)
    file = getattr(gui.ctx.paths, filename)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("{broken", encoding="utf-8")
    assert gui.ctx.run_command("settings.reload")
    assert errors
    assert "status.settings_reloaded" not in notices


@pytest.mark.parametrize(
    "locale_name,typed", [("en_US", "2.5"), ("de_DE", "2,5"), ("en_US", "1e3")]
)
def test_settings_integer_rejects_whole_malformed_entry(gui, qtbot, locale_name, typed) -> None:
    from PySide6.QtCore import QLocale

    dlg = SettingsDialog(gui.ctx, gui.window)
    qtbot.addWidget(dlg)
    dlg.show()
    row = dlg.rows["sim.shots"]
    row.editor.setLocale(QLocale(locale_name))
    row.editor.selectAll()
    old_value = row.editor.value()
    qtbot.keyClicks(row.editor, typed)
    assert row.editor.text() == typed
    qtbot.keyClick(row.editor, Qt.Key.Key_Return)
    assert row.editor.value() == old_value
    assert gui.ctx.settings.get("sim.shots") == old_value
