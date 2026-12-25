"""外觀設定：系列卡無歧義、所有變更只在確認時一起套用、取消不留下任何設定。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QToolTip

from qcs.app.style.themes import DEFAULT_THEME, theme_pair
from qcs.gui.dialogs.appearance_dialog import AppearanceDialog
from qcs.gui.dialogs.theme_gallery import PALETTE_DETAILS, SERIES
from qcs.gui.theme.system import effective_theme_id

pytestmark = pytest.mark.gui


@pytest.fixture
def dialog(themed, qtbot) -> AppearanceDialog:
    ctx, _theme = themed
    ctx.settings.set("appearance.motion", "off")
    d = AppearanceDialog(ctx)
    qtbot.addWidget(d)
    d.resize(640, 440)
    d.show()
    QApplication.processEvents()
    return d


def _visible(dialog, widget) -> bool:
    view = dialog.scroll.viewport()
    bounds = QRect(widget.mapTo(view, QPoint()), widget.size())
    return widget.isVisibleTo(view) and view.rect().contains(bounds)


@pytest.mark.parametrize("action", ["confirm", "escape", "close"])
def test_all_appearance_edits_commit_once_or_are_discarded(
    dialog, qtbot, monkeypatch, action
) -> None:
    d = dialog
    settings = d.ctx.settings
    saved = d.ctx.paths.settings_file
    original = saved.read_bytes()
    before = settings.export_values()
    sheet = QApplication.instance().styleSheet()
    events = []
    disconnect = settings.committed.connect(events.append)
    calls = []
    save, apply = settings.save, d.engine.apply

    def save_once():
        calls.append("save")
        save()

    def apply_once():
        calls.append("apply")
        return apply()

    monkeypatch.setattr(settings, "save", save_once)
    monkeypatch.setattr(d.engine, "apply", apply_once)
    for theme in ("paper", "clay-dark", "clay-dark"):
        d.theme_cards[theme].click()
        assert d.isVisible() and d.theme_cards[theme].isChecked()
        assert d.current_theme.text() == d.ctx.tr(
            "appearance.pending", name=d.theme_cards[theme].title
        )
        assert d.theme_description.text() == d.theme_cards[theme].description

    assert d.confirm_button.text() == "確認"
    assert d.confirm_button.property("qcsVariant") == "primary"
    d.pages._buttons["colors"].click()
    d.accent_swatches["#5b8def"].click()
    d.set_gate_color("phase", "#445566")
    d.pages._buttons["type"].click()
    d.font_size.setValue(17)
    d.radius_follow_theme.setChecked(False)
    d.radius.setValue(13)
    d.density._buttons["compact"].click()
    d.phase_colors._buttons["fixed"].click()
    d.motion._buttons["reduced"].click()
    d.scale.setCurrentIndex(d.scale.findData(150))
    assert d.theme_cards["clay-dark"].title in d.message.text()
    assert QApplication.instance().styleSheet() == sheet
    assert saved.read_bytes() == original and events == [] and calls == []
    assert settings.export_values() == before
    if action == "confirm":
        qtbot.mouseClick(d.confirm_button, Qt.MouseButton.LeftButton)
    elif action == "escape":
        qtbot.keyClick(d, Qt.Key.Key_Escape)
    else:
        d.close()
    qtbot.waitUntil(lambda: not d.isVisible(), timeout=2000)
    disconnect()
    assert d.result() == (
        QDialog.DialogCode.Accepted if action == "confirm" else QDialog.DialogCode.Rejected
    )
    if action != "confirm":
        assert saved.read_bytes() == original and settings.export_values() == before
        assert QApplication.instance().styleSheet() == sheet
        assert events == [] and calls == [] and d.theme_cards[DEFAULT_THEME].isChecked()
        assert not d.draft.edits and not d.draft.resets
        return
    assert len(events) == 1 and calls.count("save") == 1 and calls.count("apply") == 1
    values = json.loads(saved.read_text(encoding="utf-8"))["values"]
    expected = {
        "theme": "clay-dark",
        "font_size": 17,
        "accent": "#5b8def",
        "gate.phase": "#445566",
        "radius": 13,
        "radius_mode": "manual",
        "density": "compact",
        "motion": "reduced",
        "phase_colors": "fixed",
        "scale": 150,
    }
    for key, value in expected.items():
        assert values["appearance." + key] == value == settings.get("appearance." + key)
    assert QApplication.instance().styleSheet() != sheet


@pytest.mark.parametrize(("language", "import_file"), [("zh_TW", False), ("en", True)])
def test_failed_save_keeps_the_same_draft_for_retry(
    themed, qtbot, tmp_path, monkeypatch, language, import_file
) -> None:
    ctx, engine = themed
    ctx.catalog.load(language)
    settings = ctx.settings
    settings.set("appearance.motion", "off")
    d = AppearanceDialog(ctx)
    qtbot.addWidget(d)
    d.show()
    saved = ctx.paths.settings_file
    before = (settings.export_values(), saved.read_bytes(), QApplication.instance().styleSheet())
    registry = engine.user_themes.copy()
    tokens = engine.tokens.copy()
    target = ctx.paths.themes_dir / "retry-blue.json"
    tid = "retry-blue" if import_file else "clay-dark"
    if import_file:
        src = tmp_path / "Retry Blue.json"
        src.write_text(json.dumps({"title": "Retry Blue", "base": "dark"}), encoding="utf-8")
        d.import_theme(str(src))
    else:
        d.theme_cards[tid].click()
    d.pages._buttons["type"].click()
    d.font_size.setValue(17)
    events = []
    disconnect = settings.committed.connect(events.append)

    def fail_save():
        raise PermissionError("Test: settings file is read-only")

    with monkeypatch.context() as patch:
        patch.setattr(settings, "save", fail_save)
        qtbot.mouseClick(d.confirm_button, Qt.MouseButton.LeftButton)
    assert d.isVisible() and d.confirm_button.isEnabled()
    assert d.message.isVisible() and d.message.text() == ctx.tr("appearance.save.failed")
    box = d.findChild(QMessageBox)
    assert box and box.isVisible() and box.text() == ctx.tr("appearance.save.failed")
    assert ctx.tr("appearance.save.retry") in box.informativeText()
    assert "read-only" in box.informativeText()
    box.close()
    assert not events and engine.tokens == tokens and engine.user_themes == registry
    assert not target.exists()
    assert before == (
        settings.export_values(),
        saved.read_bytes(),
        QApplication.instance().styleSheet(),
    )
    assert d.font_size.value() == 17 and d.theme_cards[tid].isChecked()
    assert (tid in d.draft.imports) == import_file
    qtbot.mouseClick(d.confirm_button, Qt.MouseButton.LeftButton)
    disconnect()
    assert not d.isVisible() and len(events) == 1
    assert d.result() == QDialog.DialogCode.Accepted
    persisted = json.loads(saved.read_text(encoding="utf-8"))["values"]
    assert persisted["appearance.theme"] == tid == settings.get("appearance.theme")
    assert persisted["appearance.font_size"] == 17 == settings.get("appearance.font_size")
    assert engine.tokens["mode"] == "dark" and engine.tokens["font.size.base"] == 17
    if import_file:
        assert target.is_file() and tid in engine.user_themes


def test_returning_to_active_card_leaves_external_changes_alone(dialog) -> None:
    d = dialog
    d.theme_cards["paper"].click()
    d.theme_cards[DEFAULT_THEME].click()
    d.font_size.setValue(18)
    d.ctx.settings.set("appearance.theme", "clay-light")
    d.ctx.settings.set("appearance.density", "compact")
    assert d.theme_cards["clay-light"].isChecked()
    assert d.current_theme.text() == d.ctx.tr(
        "appearance.current", name=d.theme_cards["clay-light"].title
    )
    events = []
    disconnect = d.ctx.settings.changed.connect(events.append)
    d.confirm_button.click()
    disconnect()
    assert d.ctx.settings.get("appearance.theme") == "clay-light"
    assert d.ctx.settings.get("appearance.density") == "compact"
    assert events == ["appearance.font_size"]


def test_filter_and_layout_do_not_change_the_theme(dialog) -> None:
    d = dialog
    selected = d.ctx.settings.get("appearance.theme")
    d.resize(930, 500)
    QApplication.processEvents()
    wide = d.gallery.columns
    assert len(d.gallery.tiles) == 17 and len(d.theme_cards) == 25
    assert len([t for t in d.gallery.tiles if t.system]) == 8
    assert d.theme_cards["light"].tile.family == "Classic"
    assert d.theme_cards["tide-dark"].tile is d.theme_cards["tide-light"].tile
    assert d.theme_cards["mono-dark"].tile.system is None
    d.resize(490, 420)
    QApplication.processEvents()
    assert wide > d.gallery.columns >= 1
    assert not d.scroll.horizontalScrollBar().maximum()
    for mode in ("dark", "light", "all"):
        d.theme_filter.setCurrentIndex(d.theme_filter.findData(mode))
        QApplication.processEvents()
        expected = [
            card for card in d.theme_cards.values() if mode == "all" or card.spec.mode == mode
        ]
        shown = [tile for group in d.gallery.groups.values() for tile in group]
        assert str(len(shown)) in d.theme_filter.currentText()
        assert set(c for c in d.gallery.cards if not c.system) == set(expected)
        assert [t for row in d.gallery.rows for t in row] == shown
        assert tuple(d.gallery.groups) == ("paired", "single", "base")
        assert d.gallery.headings["imported"].isHidden()
        for group, tiles in d.gallery.groups.items():
            heading = d.gallery.headings[group]
            assert heading.isVisible() and heading.y() < tiles[0].y()
            for t in tiles:
                pair = theme_pair(t.variants[0].spec.id)
                assert bool(t.system) == bool(pair)
                assert t.segmented == (mode == "all" and bool(pair))
                if pair:
                    assert pair == tuple(b.spec.id for b in t.variants)
                assert d.gallery.grid.indexOf(t) >= 0 and t.width() > 0
        assert [card for card in d.theme_cards.values() if card.isVisible()] == expected
        assert d.ctx.settings.get("appearance.theme") == selected
        assert d.theme_cards[selected].isChecked()
        assert d.theme_cards[selected].title in d.current_theme.text()


def test_all_groups_share_columns_and_height_even_with_a_short_last_row(dialog, tmp_path) -> None:
    d = dialog
    src = tmp_path / "Imported.json"
    src.write_text(json.dumps({"title": "Name (Dark)", "base": "dark"}), encoding="utf-8")
    d.import_theme(str(src))
    assert d.theme_cards["imported"].tile.family == "Name (Dark)"
    assert d.theme_cards["mono-dark"].tile.family == "Mono"
    assert d.theme_cards["mono-dark"].text() == d.ctx.tr("theme.dark")
    for width in (930, 640, 490, 1200, 930):
        d.resize(width, 500)
        QApplication.processEvents()
        expected_columns = d.gallery.columns
        for mode in ("dark", "light", "all"):
            d.theme_filter.setCurrentIndex(d.theme_filter.findData(mode))
            QApplication.processEvents()
            assert d.gallery.columns == expected_columns
            rows = d.gallery.rows
            reference = [(t.x(), t.width()) for t in rows[0]]
            assert len(reference) == expected_columns
            first = rows[0][0]
            for row in rows:
                assert [(t.x(), t.width()) for t in row] == reference[: len(row)]
                for t in row:
                    assert t.height() == first.height()
                    assert t.preview_rect == first.preview_rect
                    assert t.title_rect.topLeft() == first.title_rect.topLeft()
                    assert t.mode_rect.topLeft() == first.mode_rect.topLeft()
                    if t.segmented:
                        assert all(t.rect().contains(b.geometry()) for b in t.visible_buttons)
        assert d.scroll.horizontalScrollBar().maximum() == 0


def test_white_accent_is_visible_inside_the_dark_sample_on_a_white_card(dialog) -> None:
    dialog.ctx.settings.set("appearance.theme", "high-contrast-light")
    QApplication.processEvents()
    card = dialog.theme_cards["mono-dark"]
    assert card.tokens["color.accent"] == dialog.engine.tokens["color.card"] == "#ffffff"
    image = card.tile.grab().toImage()
    dpr = image.devicePixelRatio()
    sample = card.tile.preview_rect
    x = round((sample.left() + sample.width() * 0.30) * dpr)
    y = round((sample.bottom() - 8) * dpr)
    assert image.pixelColor(x, y).name() == "#ffffff"
    for direction in (-1, 1):
        assert image.pixelColor(x, y + direction * round(5 * dpr)).name() != "#ffffff"


def test_tooltips_and_keyboard_expose_the_palette_without_repeating_swatches(
    dialog, qtbot, monkeypatch
) -> None:
    d = dialog
    card = d.theme_cards["studio-light"]
    assert PALETTE_DETAILS == ("color.accent", "color.error", "notice.info.icon", "color.success")
    assert SERIES == ("chart.ideal", "chart.noisy", "chart.mitigated")
    for key, label in zip(PALETTE_DETAILS, ("強調色", "錯誤", "資訊", "成功"), strict=True):
        detail = label + " " + card.tokens[key].upper()
        assert detail in card.toolTip() and detail in card.accessibleDescription()
    assert "理想、含雜訊、緩解後" in card.accessibleDescription()
    assert d.theme_description.font().families() == d.current_theme.font().families()
    tips = []
    monkeypatch.setattr(QToolTip, "showText", lambda _point, text, _widget: tips.append(text))
    pending = d.draft.selected()
    for button in (card.tile.system, d.theme_cards["mono-dark"]):
        button.setFocus(Qt.FocusReason.TabFocusReason)
        qtbot.keyClick(button, Qt.Key.Key_F1, Qt.KeyboardModifier.ShiftModifier)
        assert tips[-1] == button.toolTip() and "強調色" in tips[-1]
    assert d.draft.selected() == pending


def test_palette_details_accept_qt_color_names_and_short_hex(dialog, tmp_path) -> None:
    source = tmp_path / "named.json"
    colors = {"gate.pauli": "tomato", "gate.clifford": "#f50", "notice.info.icon": "tomato"}
    source.write_text(
        json.dumps({"title": "Custom", "base": "dark", "tokens": colors}), encoding="utf-8"
    )
    dialog.import_theme(str(source))
    card = dialog.theme_cards["named"]
    assert card.isChecked() and not card.tile.grab().isNull()
    assert all(card.tokens[key] == value for key, value in colors.items())
    assert "資訊 #FF6347" in card.toolTip()


def test_hover_and_keyboard_focus_preview_only_within_a_tile(dialog, qtbot):
    d = dialog
    light = d.theme_cards["studio-light"]
    dark = d.theme_cards["studio-dark"]
    tile = light.tile
    old = d.ctx.paths.settings_file.read_bytes()
    css = QApplication.instance().styleSheet()
    qtbot.mouseMove(dark, dark.rect().center())
    QApplication.processEvents()
    assert tile.displayed is dark
    qtbot.mouseMove(d.current_theme)
    light.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(light, Qt.Key.Key_Right)
    assert d.focusWidget() is dark and tile.displayed is dark
    assert light.isChecked() and not dark.isChecked()
    assert (
        d.ctx.paths.settings_file.read_bytes() == old
        and QApplication.instance().styleSheet() == css
    )
    qtbot.keyClick(dark, Qt.Key.Key_Right)
    assert d.focusWidget() is tile.system
    qtbot.keyClick(tile.system, Qt.Key.Key_Space)
    assert tile.system.isChecked() and not light.isChecked()
    assert d.ctx.paths.settings_file.read_bytes() == old


def test_follow_system_resolves_real_variants_only_and_is_deferred(dialog):
    d = dialog
    settings = d.ctx.settings
    tile = d.theme_cards["clay-light"].tile
    app = QApplication.instance()
    before = d.ctx.paths.settings_file.read_bytes()
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light)
    tile.system.click()
    assert d.theme_cards["clay-light"].title in d.current_theme.text()
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    assert d.theme_cards["clay-dark"].title in d.current_theme.text()
    assert settings.get("appearance.theme") == DEFAULT_THEME and not settings.get(
        "appearance.follow_system"
    )
    assert d.ctx.paths.settings_file.read_bytes() == before
    d.confirm_button.click()
    assert settings.get("appearance.follow_system") and effective_theme_id(d.ctx) == "clay-dark"
    app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light)
    assert effective_theme_id(d.ctx) == "clay-light"
    d.show()
    d.theme_cards["mono-dark"].click()
    assert settings.get("appearance.follow_system")
    d.confirm_button.click()
    assert not settings.get("appearance.follow_system") and effective_theme_id(d.ctx) == "mono-dark"


def test_arrow_keys_navigate_then_enter_and_space_only_stage_a_theme(dialog, qtbot) -> None:
    d = dialog
    d.theme_filter.setCurrentIndex(d.theme_filter.findData("dark"))
    QApplication.processEvents()
    cards = d.gallery.cards
    assert len([c for c in cards if c.focusPolicy() == Qt.FocusPolicy.StrongFocus]) == 1
    selected = d.ctx.settings.get("appearance.theme")
    cards[0].setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.keyClick(cards[0], Qt.Key.Key_Down)
    assert d.focusWidget() is cards[d.gallery.columns]
    qtbot.keyClick(d.focusWidget(), Qt.Key.Key_End)
    assert d.focusWidget() is cards[-1]
    assert _visible(d, cards[-1])
    assert d.ctx.settings.get("appearance.theme") == selected
    qtbot.keyClick(cards[-1], Qt.Key.Key_Return)
    assert d.isVisible() and d.ctx.settings.get("appearance.theme") == selected
    assert cards[-1].isChecked() and d.theme_description.text() == cards[-1].description
    qtbot.keyClick(cards[-1], Qt.Key.Key_Home)
    assert d.focusWidget() is cards[0] and _visible(d, cards[0])
    qtbot.keyClick(cards[0], Qt.Key.Key_Space)
    assert d.isVisible() and d.ctx.settings.get("appearance.theme") == selected
    assert cards[0].isChecked() and not cards[-1].isChecked()
    d.confirm_button.click()
    assert d.ctx.settings.get("appearance.theme") == cards[0].spec.id


def test_theme_menu_owns_both_actions(dialog, monkeypatch):
    d = dialog
    assert d.theme_menu.menu().actions() == [d.import_action, d.open_themes_action]
    assert d.theme_menu.accessibleName() == d.ctx.tr("appearance.manage")
    seen = []
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_a: (seen.append("import") or "", "")
    )
    monkeypatch.setattr(d, "open_themes_folder", lambda: seen.append("folder"))
    d.import_action.trigger()
    d.open_themes_action.trigger()
    assert seen == ["import", "folder"]


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_small_window_large_font_keeps_the_footer_and_all_controls(themed, qtbot, language) -> None:
    ctx, _theme = themed
    ctx.catalog.load(language)
    ctx.settings.set("appearance.font_size", 20)
    ctx.settings.set("appearance.density", "comfortable")
    ctx.settings.set("appearance.motion", "off")
    d = AppearanceDialog(ctx)
    qtbot.addWidget(d)
    d.resize(640, 440)
    d.show()
    QApplication.processEvents()
    assert d.confirm_button.text() == ("確認" if language == "zh_TW" else "Confirm")
    for key in ("clay-light", "studio-light", "tide-dark"):
        d.theme_cards[key].click()
        QApplication.processEvents()
        description = d.theme_description
        assert description.isVisible() and description.wordWrap()
        assert description.text() == ctx.tr(d.theme_cards[key].spec.title_key + ".desc")
        assert description.height() >= description.heightForWidth(description.width())
        assert d.theme_header.geometry().bottom() < d.scroll.geometry().top()
        assert d.confirm_button.isVisible() and d.rect().contains(d.confirm_button.geometry())
    d.theme_cards[DEFAULT_THEME].click()
    for key, controls in (
        (
            "theme",
            (d.theme_menu, d.theme_description, d.gallery.cards[-1]),
        ),
        ("colors", (d.accent_hex, d.gate_swatches["phase"])),
        ("type", (d.font_ui, d.radius_follow_theme, d.scale)),
    ):
        d.pages._buttons[key].click()
        QApplication.processEvents()
        assert d.theme_filter.isVisible() == d.theme_menu.isVisible() == (key == "theme")
        if key == "theme":
            for c in d.gallery.cards:
                if c.tile.segmented:
                    assert c.width() >= c.fontMetrics().horizontalAdvance(c.text()) + 2
        assert all(widget.isVisible() for widget in controls)
        assert d.scroll.horizontalScrollBar().maximum() == 0
        buttons = (d.reset_all_button, d.confirm_button)
        footer = [button.geometry() for button in buttons]
        assert all(d.rect().contains(r) and r.top() > d.scroll.geometry().bottom() for r in footer)
        assert not footer[0].intersects(footer[1])
        bar = d.scroll.verticalScrollBar()
        assert bar.value() == 0
        assert d.fade.more_below() == (bar.maximum() > 2)
        bar.setValue(bar.maximum())
        QApplication.processEvents()
        assert _visible(d, controls[-1])
        assert not d.fade.more_below()
        assert [button.geometry() for button in buttons] == footer


def test_import_reveals_new_theme_even_under_an_incompatible_filter(
    dialog, tmp_path: Path, qtbot
) -> None:
    d = dialog
    d.theme_filter.setCurrentIndex(d.theme_filter.findData("dark"))
    src = tmp_path / "Day.json"
    title = "Custom light " * 12
    src.write_text(json.dumps({"title": title, "base": "paper"}), encoding="utf-8")
    d.import_theme(str(src))
    new = d.theme_cards["day"]
    assert d.theme_filter.currentData() == "all"
    assert str(len(d.gallery.tiles)) in d.theme_filter.currentText()
    assert new.isChecked() and new.spec.mode == "light"
    assert d.ctx.settings.get("appearance.theme") == DEFAULT_THEME
    assert d.gallery.groups["imported"] == [new.tile] and d.gallery.headings["imported"].isVisible()
    assert new.title in d.current_theme.text() and new.title in new.toolTip()
    qtbot.waitUntil(lambda: _visible(d, new), timeout=1200)
    assert d.scroll.horizontalScrollBar().maximum() == 0
    d.confirm_button.click()
    assert d.ctx.settings.get("appearance.theme") == "day"
    assert (d.ctx.paths.themes_dir / "day.json").is_file()


def test_multiple_imports_do_not_write_until_confirm_and_close_discards(dialog, tmp_path):
    d = dialog
    for name in ("one", "two"):
        source = tmp_path / f"{name}.json"
        source.write_text(json.dumps({"title": name, "base": "paper"}), encoding="utf-8")
        d.import_theme(str(source))
        assert name in d.theme_cards
        assert not (d.ctx.paths.themes_dir / source.name).exists()
    d.close()
    for name in ("one", "two"):
        assert name not in d.theme_cards and not (d.ctx.paths.themes_dir / f"{name}.json").exists()


@pytest.mark.parametrize("accept", [False, True])
def test_import_of_active_theme_stages_a_snapshot_until_confirm(dialog, tmp_path, accept) -> None:
    d = dialog
    source = tmp_path / "user.json"
    source.write_text(json.dumps({"title": "Old", "base": "dark"}), encoding="utf-8")
    d.engine.import_theme(source)
    d.ctx.settings.set("appearance.theme", "user")
    installed = d.ctx.paths.themes_dir / "user.json"
    source.write_text(json.dumps({"title": "New", "base": "light"}), encoding="utf-8")
    d.import_theme(str(source))
    source.write_text("{}", encoding="utf-8")
    assert d.theme_cards["user"].title == "New"
    assert d.engine.tokens["mode"] == "dark"
    assert json.loads(installed.read_text(encoding="utf-8"))["title"] == "Old"
    d.ctx.settings.set("appearance.font_size", 16)
    assert d.engine.tokens["mode"] == "dark"
    if accept:
        d.confirm_button.click()
    else:
        d.close()
    expected = "New" if accept else "Old"
    assert json.loads(installed.read_text(encoding="utf-8"))["title"] == expected
    assert d.theme_cards["user"].title == expected
    assert d.engine.tokens["mode"] == ("light" if accept else "dark")


@pytest.mark.parametrize("accept", [False, True])
def test_reset_defers_every_setting(dialog, monkeypatch, accept) -> None:
    d = dialog
    d.theme_filter.setCurrentIndex(d.theme_filter.findData("dark"))
    d.ctx.settings.set("appearance.theme", "clay-dark")
    d.ctx.settings.set("appearance.font_size", 20)
    answers = iter((QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: next(answers))
    d.reset_all_button.click()
    assert d.ctx.settings.get("appearance.theme") == "clay-dark" and d.isVisible()
    d.reset_all_button.click()
    assert d.ctx.settings.get("appearance.theme") == "clay-dark" and d.isVisible()
    assert d.ctx.settings.get("appearance.font_size") == 20
    assert d.font_size.value() != 20
    assert d.theme_filter.currentData() == "all" and d.theme_cards[DEFAULT_THEME].isVisible()
    assert d.theme_cards[DEFAULT_THEME].isChecked()
    d.ctx.settings.set("appearance.motion", "off")
    if accept:
        d.confirm_button.click()
    else:
        d.close()
    assert d.ctx.settings.get("appearance.theme") == (DEFAULT_THEME if accept else "clay-dark")
    assert (d.ctx.settings.get("appearance.font_size") != 20) == accept


def test_accent_follows_selected_theme_and_keeps_manual_color(dialog, qtbot) -> None:
    d = dialog
    settings = d.ctx.settings
    settings.set("appearance.accent", "#13579b")
    d.pages._buttons["colors"].click()
    follow = d.accent_follow_theme
    controls = (d.accent_orbit, d.accent_hex, d.accent_pick, *d.accent_swatches.values())
    assert follow.isVisible() and not follow.isChecked()
    assert all(widget.isEnabled() for widget in controls)
    qtbot.mouseClick(follow, Qt.MouseButton.LeftButton)
    assert all(not widget.isEnabled() for widget in controls)
    qtbot.mouseClick(d.accent_orbit, Qt.MouseButton.LeftButton, pos=QPoint(20, 70))
    qtbot.keyClick(d.accent_orbit, Qt.Key.Key_Left)
    assert d.draft.get("appearance.accent") == "#13579b"
    d.pages._buttons["theme"].click()
    for theme in ("clay-dark", "emerald-light"):
        card = d.theme_cards[theme]
        card.click()
        assert d.accent_hex.text() == card.spec.overrides["color.accent"].lower()
    assert settings.get("appearance.accent_mode") == "legacy"
    d.confirm_button.click()
    assert d.engine.tokens["color.accent"] == card.spec.overrides["color.accent"]
    saved = json.loads(d.ctx.paths.settings_file.read_text(encoding="utf-8"))["values"]
    assert saved["appearance.accent_mode"] == "theme"
    assert saved["appearance.accent"] == "#13579b"

    reopened = AppearanceDialog(d.ctx)
    qtbot.addWidget(reopened)
    reopened.show()
    reopened.pages._buttons["colors"].click()
    assert reopened.accent_follow_theme.isChecked() and not reopened.accent_orbit.isEnabled()
    qtbot.keyClick(reopened.accent_follow_theme, Qt.Key.Key_Space)
    assert reopened.accent_orbit.isEnabled() and reopened.accent_hex.text() == "#13579b"
    assert reopened.accent_orbit.color() == "#13579b"
    reopened.confirm_button.click()
    assert settings.get("appearance.accent_mode") == "manual"
    assert d.engine.tokens["color.accent"] == "#13579b"


def test_accent_follow_discards_invalid_input_and_can_be_cancelled(dialog) -> None:
    d = dialog
    d.pages._buttons["colors"].click()
    d.accent_hex.setText("#abc")
    d.accent_hex.editingFinished.emit()
    assert d.accent_note.text()
    d.accent_follow_theme.click()
    assert not d.accent_note.text()
    d.reject()
    assert not d.accent_follow_theme.isChecked() and d.accent_orbit.isEnabled()
    assert d.ctx.settings.get("appearance.accent_mode") == "legacy"


def test_manual_default_blue_can_override_a_brand_theme(dialog) -> None:
    d = dialog
    d.theme_cards["clay-dark"].click()
    d.pages._buttons["colors"].click()
    d.accent_follow_theme.click()
    d.accent_follow_theme.click()
    d.confirm_button.click()
    assert d.engine.tokens["color.accent"] == "#0066cc"


def test_enter_on_an_editor_or_color_swatch_does_not_dismiss_the_dialog(dialog, qtbot) -> None:
    d = dialog
    d.pages._buttons["colors"].click()
    d.accent_hex.setFocus()
    d.accent_hex.setText("#13579b")
    qtbot.keyClick(d.accent_hex, Qt.Key.Key_Return)
    assert d.isVisible() and d.draft.get("appearance.accent") == "#13579b"
    swatch = d.accent_swatches["#5b8def"]
    swatch.setFocus()
    qtbot.keyClick(swatch, Qt.Key.Key_Enter)
    assert d.isVisible() and d.draft.get("appearance.accent") == "#5b8def"
    d.pages._buttons["type"].click()
    d.font_size.setFocus()
    d.font_size.setValue(17)
    qtbot.keyClick(d.font_size, Qt.Key.Key_Return)
    assert (
        d.isVisible()
        and d.ctx.settings.get("appearance.font_size") != 17
        and d.font_size.value() == 17
    )
    d.confirm_button.click()
    assert d.ctx.settings.get("appearance.accent") == "#5b8def"
    assert d.ctx.settings.get("appearance.font_size") == 17
