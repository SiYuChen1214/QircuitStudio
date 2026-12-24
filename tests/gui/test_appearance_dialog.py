"""外觀設定視窗與主題引擎：按下「確認」才一併套用、儲存各項設定及匯入主題。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from qcs.app.style.themes import BUILTIN_THEMES, DEFAULT_THEME
from qcs.gui.canvas.view import CircuitView
from qcs.gui.commands.palette import rank_commands
from qcs.gui.dialogs.appearance_dialog import ACCENT_SUGGESTIONS, AppearanceDialog
from qcs.gui.export import export_tokens

pytestmark = pytest.mark.gui


@pytest.fixture
def dialog(gui, qtbot) -> AppearanceDialog:
    d = AppearanceDialog(gui.ctx, gui.window)
    qtbot.addWidget(d)
    d.show()
    return d


def write_theme(gui, name: str, data) -> Path:
    folder = gui.ctx.paths.themes_dir
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def close_message_boxes(widget) -> list[str]:
    """匯入失敗會跳出訊息框（非阻塞）。收集內容並關掉，免得影響後面的測試。"""
    texts = []
    for box in widget.findChildren(QMessageBox):
        texts.append(box.informativeText())
        box.close()
    return texts


@pytest.mark.parametrize("font_size", [14, 20])
def test_the_whole_color_code_is_visible(gui, qtbot, font_size) -> None:
    gui.ctx.settings.set("appearance.font_size", font_size)
    dialog = AppearanceDialog(gui.ctx, gui.window)
    qtbot.addWidget(dialog)
    dialog.show()
    field = dialog.accent_hex
    field.setText("#DDDDDD")  # 最寬的字母
    ends = []
    for move in (field.home, field.end):
        move(False)
        field.grab()  # 畫的時候才決定要不要往左捲
        ends.append(field.cursorRect().left())
    assert ends[1] - ends[0] >= field.fontMetrics().horizontalAdvance(field.text()) - 1


# ── 命令 ────────────────────────────────────────────────
def test_appearance_command_opens_the_dialog(gui) -> None:
    assert gui.ctx.run_command("settings.appearance")
    opened = gui.ctx.services["appearance_dialog"]
    assert opened.isVisible() and opened.windowTitle() == "外觀設定"
    opened.close()


def test_palette_finds_appearance_and_every_theme_command(themed) -> None:
    ids = [c.id for c in rank_commands(themed.ctx, "外觀")]
    assert "settings.appearance" in ids
    assert "view.theme_paper" in [c.id for c in rank_commands(themed.ctx, "紙本")]
    assert "view.theme_high_contrast_dark" in [c.id for c in rank_commands(themed.ctx, "高對比")]
    for theme_id in BUILTIN_THEMES:
        assert f"view.theme_{theme_id.replace('-', '_')}" in themed.ctx.commands


@pytest.mark.parametrize("theme_id", list(BUILTIN_THEMES))
def test_each_theme_command_applies_that_theme(themed, theme_id: str) -> None:
    assert themed.ctx.run_command(f"view.theme_{theme_id.replace('-', '_')}")
    assert themed.ctx.settings.get("appearance.theme") == theme_id
    spec = BUILTIN_THEMES[theme_id]
    t = themed.theme.tokens
    assert (t["mode"], t["theme.contrast"], t["theme.surface"]) == (
        spec.mode,
        spec.contrast,
        spec.surface,
    )


def test_toggle_theme_stays_in_the_same_contrast_family(themed) -> None:
    themed.ctx.settings.set("appearance.theme", "high-contrast-light")
    themed.ctx.run_command("view.toggle_theme")
    assert themed.ctx.settings.get("appearance.theme") == "high-contrast-dark"
    themed.ctx.run_command("view.toggle_theme")
    assert themed.ctx.settings.get("appearance.theme") == "high-contrast-light"


# ── 主題卡片 ─────────────────────────────────────────────
def test_dialog_lists_all_builtin_themes_and_marks_the_current_one(dialog, gui) -> None:
    assert list(dialog.theme_cards) == list(BUILTIN_THEMES)
    current = gui.ctx.settings.get("appearance.theme")
    assert [tid for tid, card in dialog.theme_cards.items() if card.isChecked()] == [current]


def test_confirming_a_theme_card_changes_the_whole_ui(dialog, gui, qapp) -> None:
    gui.ctx.settings.set("appearance.motion", "off")
    seen = {qapp.styleSheet()}
    for theme_id in BUILTIN_THEMES:
        dialog.show()
        previous = gui.ctx.settings.get("appearance.theme")
        dialog.theme_cards[theme_id].click()
        assert gui.ctx.settings.get("appearance.theme") == previous
        dialog.confirm_button.click()
        assert gui.ctx.settings.get("appearance.theme") == theme_id
        sheet = qapp.styleSheet()
        assert sheet and not re.search(r"\{\{|\}\}", sheet)
        assert gui.theme.tokens["color.bg"] in sheet or gui.theme.tokens["color.bg-top"] in sheet
        assert [t for t, c in dialog.theme_cards.items() if c.isChecked()] == [theme_id]
        seen.add(sheet)
    assert len(seen) == len(BUILTIN_THEMES)  # 各個主題均有不同的樣式表


def test_switching_themes_does_not_leave_qtads_default_style_behind(gui) -> None:
    """換主題時 QtAds 會把自己的預設樣式表裝回來，面板的底就變成灰色（深色→淺色最明顯）。

    畫面上的結果：工具列、面板的底要等於新主題的 color.bg，不是舊主題殘留的顏色。
    """
    from PySide6.QtWidgets import QApplication

    manager = gui.window.docking.manager
    for theme_id in ("dark", "light", "paper", "high-contrast-dark", "high-contrast-light", "dark"):
        gui.ctx.settings.set("appearance.theme", theme_id)
        QApplication.processEvents()
        assert manager.styleSheet() == "", theme_id
        dock = gui.window.docking.docks["app.toolbar"]
        image = dock.grab().toImage()
        # 取樣在功能區上方的留白（卡片的內縮邊）：功能區的長方形自己有底色，取中間會量到它
        pixel = image.pixelColor(round(image.width() * 0.8), 3)
        assert pixel.name() == gui.theme.tokens["color.bg"], (theme_id, pixel.name())


def test_theme_cards_paint_without_errors(dialog) -> None:
    for card in dialog.theme_cards.values():
        pixmap = card.grab()
        assert not pixmap.isNull()
        assert pixmap.deviceIndependentSize().width() == pytest.approx(card.width(), abs=1)
    for tile in dialog.gallery.tiles:
        assert not tile.grab().isNull()


def test_report_mode_theme_is_paper_flat_white(themed) -> None:
    themed.ctx.settings.set("appearance.theme", "paper")
    t = themed.theme.tokens
    assert t["color.bg"] == "#ffffff" and t["theme.surface"] == "flat"


def test_export_paper_tokens_ignore_the_ui_theme(themed) -> None:
    themed.ctx.settings.set("appearance.theme", "dark")
    t = export_tokens(themed.ctx, "paper")
    assert t["color.bg"] == "#ffffff" and t["theme.surface"] == "flat" and t["mode"] == "light"
    assert export_tokens(themed.ctx, "follow")["mode"] == "dark"  # 「跟隨介面」才是深色


def test_missing_theme_falls_back_to_light_with_a_warning(themed) -> None:
    light_bg = themed.theme.tokens["color.bg"]
    themed.ctx.settings.set("appearance.theme", "gone")
    assert themed.theme.tokens["mode"] == "light" and themed.theme.tokens["color.bg"] == light_bg
    assert any("gone" in w for w in themed.theme.warnings)


def test_clicking_the_selected_card_or_swatch_keeps_it_selected(dialog, gui) -> None:
    """可勾選的按鈕被點第二次會自己取消勾選；畫面必須永遠和設定一致。"""
    current = gui.ctx.settings.get("appearance.theme")
    dialog.theme_cards[current].click()
    assert dialog.theme_cards[current].isChecked()
    swatch = dialog.accent_swatches["#5b8def"]
    swatch.click()
    swatch.click()
    assert swatch.isChecked() and gui.ctx.settings.get("appearance.accent") != "#5b8def"
    dialog.confirm_button.click()
    assert swatch.isChecked() and gui.ctx.settings.get("appearance.accent") == "#5b8def"


# ── 強調色 ───────────────────────────────────────────────
def test_accent_swatches_recolor_the_ui(dialog, gui, qapp) -> None:
    before = gui.theme.tokens["color.accent"]
    swatch = dialog.accent_swatches["#5b8def"]
    swatch.click()
    assert gui.theme.tokens["color.accent"] == before
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.accent") == "#5b8def"
    assert gui.theme.tokens["color.accent"] != before
    assert gui.theme.tokens["color.accent"] in qapp.styleSheet()
    assert swatch.isChecked()
    assert len(ACCENT_SUGGESTIONS) == 8 and len(dialog.accent_swatches) == 8


def test_accent_hex_field_accepts_valid_and_rejects_invalid(dialog, gui) -> None:
    dialog.accent_hex.setText("e05a47")  # 沒打 # 也可以
    dialog.accent_hex.editingFinished.emit()
    assert dialog.draft.get("appearance.accent") == "#e05a47"
    assert gui.ctx.settings.get("appearance.accent") != "#e05a47"
    assert dialog.accent_note.text() == ""

    dialog.accent_hex.setText("e05a")
    dialog.accent_hex.editingFinished.emit()
    assert dialog.draft.get("appearance.accent") == "#e05a47"  # 沒變
    assert "#rrggbb" in dialog.accent_note.text()
    dialog.confirm_button.click()
    assert dialog.isVisible() and gui.ctx.settings.get("appearance.accent") != "#e05a47"
    dialog.accent_hex.setText("e05a47")
    dialog.accent_hex.editingFinished.emit()
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.accent") == "#e05a47"


# ── 字型與大小 ───────────────────────────────────────────
FAKE_FAMILIES = ["Alpha Sans", "Beta Sans", "IBM Plex Sans TC", "Mono One", "Mono Two"]
FAKE_FIXED = ["Mono One", "Mono Two"]


@pytest.fixture
def font_dialog(gui, qtbot, monkeypatch) -> AppearanceDialog:
    """離屏環境沒有任何字型，所以提供一份假的字型清單（真實桌面是 480 個）。"""
    from PySide6.QtGui import QFontDatabase

    monkeypatch.setattr(QFontDatabase, "families", staticmethod(lambda *_a, **_k: FAKE_FAMILIES))
    monkeypatch.setattr(
        AppearanceDialog, "installed_families", staticmethod(lambda: (FAKE_FAMILIES, FAKE_FIXED))
    )
    d = AppearanceDialog(gui.ctx, gui.window)
    qtbot.addWidget(d)
    return d


def test_choosing_fonts_and_going_back_to_auto(font_dialog, gui) -> None:
    d = font_dialog
    assert d.font_ui.itemData(0) == "" and d.font_ui.count() == 1 + len(FAKE_FAMILIES)
    d.font_ui.setCurrentIndex(d.font_ui.findData("Beta Sans"))
    d.confirm_button.click()
    assert gui.ctx.settings.get("appearance.font_ui") == "Beta Sans"
    assert gui.theme.tokens["font.ui"] == "Beta Sans"
    d.font_ui.setCurrentIndex(0)  # 自動
    d.confirm_button.click()
    assert gui.ctx.settings.get("appearance.font_ui") == ""
    assert gui.theme.tokens["font.ui"] == "IBM Plex Sans TC"  # 自動＝依候選清單找第一個有的


def test_mono_font_list_only_has_fixed_pitch_families(font_dialog, gui) -> None:
    d = font_dialog
    assert [d.font_mono.itemData(i) for i in range(d.font_mono.count())] == ["", *FAKE_FIXED]
    d.font_mono.setCurrentIndex(d.font_mono.findData("Mono Two"))
    d.confirm_button.click()
    assert gui.theme.tokens["font.mono"] == "Mono Two"


def test_font_list_is_filled_on_a_real_font_database() -> None:
    """正式環境的清單來自 QFontDatabase；這裡只確認介面沒有壞（離屏環境的清單是空的）。"""
    families, fixed = AppearanceDialog.installed_families()
    assert set(fixed) <= set(families)


def test_font_size_spinbox(dialog, gui) -> None:
    dialog.font_size.setValue(17)
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.font_size") == 17
    assert gui.theme.tokens["font.size.base"] == 17


def test_font_missing_on_this_machine_shows_as_auto_without_losing_the_setting(
    font_dialog, gui
) -> None:
    gui.ctx.settings.set("appearance.font_ui", "Font That Does Not Exist 123")
    assert font_dialog.font_ui.currentIndex() == 0  # 顯示成自動，但設定檔裡的值保留
    assert gui.ctx.settings.get("appearance.font_ui") == "Font That Does Not Exist 123"
    assert gui.theme.tokens["font.ui"] == "IBM Plex Sans TC"  # 實際用的是這台電腦有的字型


# ── 形狀、密度、動態、縮放 ───────────────────────────────
def test_radius_slider(dialog, gui) -> None:
    dialog.radius_follow_theme.setChecked(False)
    dialog.radius.setValue(6)
    assert gui.ctx.settings.get("appearance.radius") != 6
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.radius") == 6
    assert gui.theme.tokens["radius.lg"] == 6
    assert dialog.radius_label.text() == "6 px"


def test_follow_theme_locks_radius_and_restores_the_manual_value(dialog, gui, qtbot) -> None:
    from PySide6.QtCore import Qt

    qtbot.mouseClick(dialog.pages._buttons["type"], Qt.MouseButton.LeftButton)
    assert dialog.radius_follow_theme.isVisible()
    settings = gui.ctx.settings
    settings.set("appearance.motion", "off")
    settings.set("appearance.radius", 13)  # 舊版已有自訂值，不會被新選項蓋掉
    assert dialog.radius.isEnabled() and not dialog.radius_follow_theme.isChecked()
    assert dialog.radius.value() == 13 and gui.theme.tokens["radius.tab"] == 8
    qtbot.mouseClick(dialog.radius_follow_theme, Qt.MouseButton.LeftButton)
    assert not dialog.radius.isEnabled()
    assert gui.theme.tokens["radius.tab"] == 8
    dialog.confirm_button.click()
    dialog.show()
    for theme, corner, tab in (("emerald-dark", 2, 2), ("studio-light", 18, 10)):
        settings.set("appearance.theme", theme)
        assert dialog.radius.value() == corner
        assert dialog.radius_label.text() == f"{corner} px"
        assert gui.theme.tokens["radius.tab"] == tab
        assert not dialog.radius.isEnabled()
    qtbot.mouseClick(dialog.radius, Qt.MouseButton.LeftButton)
    assert settings.get("appearance.radius") == 13
    assert dialog.radius_label.text() == "18 px"
    saved = json.loads(gui.ctx.paths.settings_file.read_text(encoding="utf-8"))["values"]
    assert saved["appearance.radius_mode"] == "theme" and saved["appearance.radius"] == 13
    qtbot.mouseClick(dialog.radius_follow_theme, Qt.MouseButton.LeftButton)
    assert dialog.radius.isEnabled() and dialog.radius.value() == 13
    assert gui.theme.tokens["radius.lg"] == 18
    dialog.confirm_button.click()
    dialog.show()
    assert gui.theme.tokens["radius.lg"] == 13
    # 16 也可以手動選，不能像舊版一樣偷偷改成跟隨。
    dialog.radius.setValue(16)
    dialog.confirm_button.click()
    settings.set("appearance.theme", "emerald-dark")
    assert gui.theme.tokens["radius.lg"] == 16 and gui.theme.tokens["radius.tab"] == 10
    assert not dialog.radius_follow_theme.isChecked()


def test_density_and_motion_controls(dialog, gui) -> None:
    dialog.density._buttons["compact"].click()
    dialog.motion._buttons["off"].click()
    assert gui.theme.tokens["density"] != "compact"
    dialog.confirm_button.click()
    dialog.show()
    assert gui.theme.tokens["density"] == "compact"
    assert gui.ctx.settings.get("appearance.motion") == "off"
    assert gui.theme.tokens["motion.fast"] == gui.theme.tokens["motion.normal"] == 0
    dialog.motion._buttons["reduced"].click()
    assert gui.ctx.settings.get("appearance.motion") == "off"
    dialog.confirm_button.click()
    assert 0 < gui.theme.tokens["motion.fast"] < 120


def test_scale_needs_restart_and_says_so(dialog, gui) -> None:
    gui.ctx.settings.set("appearance.motion", "off")
    assert "重新啟動" in dialog.scale_note.text()
    dialog.scale.setCurrentIndex(dialog.scale.findData(150))
    assert gui.ctx.settings.get("appearance.scale") != 150
    assert "150%" in dialog.scale_note.text() and "重新啟動" in dialog.scale_note.text()
    dialog.confirm_button.click()
    dialog.show()
    assert gui.ctx.settings.get("appearance.scale") == 150
    dialog.scale.setCurrentIndex(dialog.scale.findData(100))  # 改回目前實際的縮放
    assert "150%" not in dialog.scale_note.text()
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.scale") == 100


def test_hand_edited_scale_value_is_kept_in_the_list(dialog, gui) -> None:
    gui.ctx.settings.set("appearance.scale", 110)
    assert dialog.scale.currentData() == 110


# ── 閘的顏色 ─────────────────────────────────────────────
def test_gate_color_override_and_reset(dialog, gui) -> None:
    gui.ctx.settings.set("appearance.motion", "off")
    default = gui.theme.tokens["gate.pauli"]
    assert not dialog.gate_resets["pauli"].isEnabled()  # 還沒指定，沒有東西可以恢復
    dialog.set_gate_color("pauli", "#e05a47")
    assert gui.theme.tokens["gate.pauli"] == default
    dialog.confirm_button.click()
    dialog.show()
    assert gui.ctx.settings.get("appearance.gate.pauli") == "#e05a47"
    assert gui.theme.tokens["gate.pauli"] != default
    assert dialog.gate_swatches["pauli"].color == gui.theme.tokens["gate.pauli"]
    assert dialog.gate_resets["pauli"].isEnabled()
    dialog.gate_resets["pauli"].click()
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.gate.pauli") == ""
    assert gui.theme.tokens["gate.pauli"] == default


def test_gate_colors_reach_the_circuit_canvas_tokens(dialog, gui) -> None:
    dialog.set_gate_color("clifford", "#22aa66")
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.gate.clifford") == "#22aa66"
    view_tokens = gui.window.findChildren(CircuitView)[0].tokens
    assert view_tokens["gate.clifford"] == gui.theme.tokens["gate.clifford"]


# ── 設定 ↔ 視窗同步、存檔 ────────────────────────────────
def test_dialog_follows_changes_made_elsewhere(dialog, gui) -> None:
    gui.ctx.settings.set("appearance.radius", 4)
    gui.ctx.settings.set("appearance.theme", "paper")
    assert dialog.radius.value() == 4
    assert dialog.theme_cards["paper"].isChecked() and not dialog.theme_cards["light"].isChecked()


def test_every_change_is_saved_to_the_settings_file(dialog, gui) -> None:
    dialog.theme_cards["high-contrast-dark"].click()
    dialog.motion._buttons["reduced"].click()
    assert gui.ctx.settings.get("appearance.theme") != "high-contrast-dark"
    dialog.confirm_button.click()
    saved = json.loads(gui.ctx.paths.settings_file.read_text(encoding="utf-8"))["values"]
    assert saved["appearance.theme"] == "high-contrast-dark"
    assert saved["appearance.motion"] == "reduced"


def test_reset_all_restores_every_appearance_default(dialog, gui) -> None:
    s = gui.ctx.settings
    s.set("appearance.theme", "paper")
    dialog.radius.setValue(3)
    dialog.set_gate_color("phase", "#112233")
    dialog.scale.setCurrentIndex(dialog.scale.findData(175))
    dialog.reset_all(confirm=False)
    assert s.get("appearance.theme") == "paper"
    dialog.confirm_button.click()
    for spec in s.specs:
        if spec.id.startswith("appearance."):
            assert s.get(spec.id) == spec.default, spec.id
    assert gui.theme.tokens["theme.surface"] == BUILTIN_THEMES[DEFAULT_THEME].surface
    assert s.get("appearance.theme") == DEFAULT_THEME == "studio-light"


# ── 使用者主題 ───────────────────────────────────────────
def test_user_theme_appears_selectable_and_applies_its_token_overrides(gui, qtbot) -> None:
    write_theme(
        gui,
        "ocean.json",
        {"title": "海洋", "base": "dark", "tokens": {"gate.pauli": "#0099ff", "radius.gate": 11}},
    )
    gui.theme.reload_themes()
    d = AppearanceDialog(gui.ctx, gui.window)
    qtbot.addWidget(d)
    assert list(d.theme_cards)[-1] == "ocean" and d.theme_cards["ocean"].title == "海洋"
    d.theme_cards["ocean"].click()
    assert gui.ctx.settings.get("appearance.theme") != "ocean"
    d.confirm_button.click()
    assert gui.theme.tokens["gate.pauli"] == "#0099ff" and gui.theme.tokens["radius.gate"] == 11
    assert gui.theme.tokens["mode"] == "dark"  # 繼承 base 的明暗
    gui.ctx.run_command("view.toggle_theme")  # 深色的使用者主題 → 切回淺色
    assert gui.ctx.settings.get("appearance.theme") == "light"


def test_importing_a_theme_file_adds_selects_and_copies_it(dialog, gui, tmp_path) -> None:
    src = tmp_path / "Sunset Glow.json"
    src.write_text(json.dumps({"title": "日落", "base": "paper"}), encoding="utf-8")
    dialog.import_theme(str(src))
    assert "sunset-glow" in dialog.theme_cards
    assert gui.ctx.settings.get("appearance.theme") != "sunset-glow"
    assert dialog.theme_cards["sunset-glow"].isChecked()
    assert not (gui.ctx.paths.themes_dir / "sunset-glow.json").exists()
    assert "日落" in dialog.message.text()
    dialog.confirm_button.click()
    assert (gui.ctx.paths.themes_dir / "sunset-glow.json").is_file()
    assert gui.ctx.settings.get("appearance.theme") == "sunset-glow"
    assert gui.theme.tokens["theme.surface"] == "flat"  # base 是紙本


def test_importing_a_broken_theme_changes_nothing_and_explains_why(dialog, gui, tmp_path) -> None:
    before = gui.ctx.settings.get("appearance.theme")
    src = tmp_path / "broken.json"
    src.write_text(json.dumps({"base": "neon"}), encoding="utf-8")
    dialog.import_theme(str(src))
    assert gui.ctx.settings.get("appearance.theme") == before
    assert not (gui.ctx.paths.themes_dir / "broken.json").exists()
    assert "base" in dialog.message.text()
    assert any("base" in text for text in close_message_boxes(dialog))


def test_broken_theme_file_in_the_folder_is_reported_but_does_not_stop_startup(gui) -> None:
    (gui.ctx.paths.themes_dir).mkdir(parents=True, exist_ok=True)
    (gui.ctx.paths.themes_dir / "oops.json").write_text("{ not json", encoding="utf-8")
    write_theme(gui, "fine.json", {"title": "好"})
    gui.theme.reload_themes()
    assert "fine" in gui.theme.user_themes and "oops" not in gui.theme.user_themes
    assert any("oops.json" in w for w in gui.theme.warnings)


def test_deleting_the_current_user_theme_falls_back_instead_of_crashing(gui) -> None:
    path = write_theme(gui, "temp.json", {"title": "暫時", "base": "dark"})
    gui.theme.reload_themes()
    gui.ctx.settings.set("appearance.theme", "temp")
    assert gui.theme.tokens["mode"] == "dark"
    path.unlink()
    gui.theme.reload_themes()
    gui.theme.apply()
    assert gui.theme.tokens["mode"] == "light"
    assert any("temp" in w for w in gui.theme.warnings)
