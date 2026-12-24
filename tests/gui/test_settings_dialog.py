"""設定視窗：搜尋、編輯、還原預設、空白狀態、其他設定頁面。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QStyle,
    QStyleOptionFrame,
)

from qcs.gui.dialogs.settings_dialog import SettingsDialog

pytestmark = pytest.mark.gui


@pytest.fixture
def dialog(gui, qtbot):
    gui.ctx.run_command("settings.open")
    dlg = gui.ctx.services["settings_dialog"]
    assert isinstance(dlg, SettingsDialog)
    qtbot.addWidget(dlg)  # 測試結束時由 qtbot 關閉（關掉就釋放，之後不能再碰它）
    return dlg


def test_the_command_opens_the_window_with_every_visible_basic_setting(gui, dialog) -> None:
    from qcs.app.settings_search import visible_specs

    basic = {s.id for s in visible_specs(gui.ctx) if not s.advanced}
    assert set(dialog.rows) == basic
    assert gui.ctx.commands.get("settings.open").default_keys == ("Ctrl+,",)


@pytest.mark.parametrize(
    ("query", "setting", "page"),
    [
        ("shots", "sim.shots", None),
        ("圓角", "appearance.radius", None),
        ("快捷鍵", None, "settings.keymap"),
    ],
)
def test_the_three_acceptance_searches_find_their_item(dialog, query, setting, page) -> None:
    dialog.search.setText(query)
    if setting:
        assert setting in dialog.rows
    if page:
        assert page in {r.property("commandId") for r in dialog.page_rows}


def test_searching_narrows_the_list_and_clearing_brings_everything_back(dialog) -> None:
    everything = set(dialog.rows)
    dialog.search.setText("shots")
    assert set(dialog.rows) == {"sim.shots"}
    dialog.search.setText("")
    assert set(dialog.rows) == everything


def test_gibberish_shows_the_empty_state_with_a_hint(dialog) -> None:
    dialog.search.setText("qqqzzzxxx")
    assert not dialog.rows and not dialog.page_rows
    assert "qqqzzzxxx" in dialog.empty.text()


def test_advanced_settings_appear_with_the_checkbox(dialog) -> None:
    assert "appearance.gate.pauli" not in dialog.rows
    assert dialog.body.findChild(QLabel, "SettingsAdvancedNote") is not None  # 說明還有幾個沒顯示
    dialog.advanced.setChecked(True)
    assert "appearance.gate.pauli" in dialog.rows
    assert dialog.body.findChild(QLabel, "SettingsAdvancedNote") is None  # 全顯示了，不用再說明
    dialog.advanced.setChecked(False)
    assert "appearance.gate.pauli" not in dialog.rows
    assert dialog.body.findChild(QLabel, "SettingsAdvancedNote") is not None


def test_editing_each_kind_of_setting_changes_it_immediately(gui, dialog) -> None:
    ctx = gui.ctx
    spin = dialog.rows["sim.shots"].editor
    assert isinstance(spin, QSpinBox)
    spin.setValue(2048)
    assert ctx.settings.get("sim.shots") == 2048
    box = dialog.rows["sim.noise_enabled"].editor
    assert isinstance(box, QCheckBox)
    box.setChecked(False)
    assert ctx.settings.get("sim.noise_enabled") is False
    combo = dialog.rows["sim.basis"].editor
    assert isinstance(combo, QComboBox)
    combo.setCurrentIndex(combo.findData("X"))
    assert ctx.settings.get("sim.basis") == "X"
    dspin = dialog.rows["sim.p2"].editor
    assert isinstance(dspin, QDoubleSpinBox)
    dspin.setValue(0.1)
    assert ctx.settings.get("sim.p2") == pytest.approx(0.1)
    density = dialog.rows["appearance.density"].editor
    assert [density.itemText(i) for i in range(density.count())] == ["緊湊", "標準", "寬鬆"]


def test_reset_puts_back_the_default_and_is_disabled_when_already_default(gui, dialog) -> None:
    row = dialog.rows["sim.shots"]
    assert not row.reset_button.isEnabled()
    row.editor.setValue(100)
    assert row.reset_button.isEnabled()
    row.reset_button.click()
    assert gui.ctx.settings.get("sim.shots") == 4096
    assert row.editor.value() == 4096
    assert not row.reset_button.isEnabled()


def test_a_change_made_elsewhere_updates_the_open_window(gui, dialog) -> None:
    gui.ctx.settings.set("sim.shots", 777)
    assert dialog.rows["sim.shots"].editor.value() == 777
    assert dialog.rows["sim.shots"].reset_button.isEnabled()


def test_an_invalid_text_value_is_refused_with_a_plain_explanation(gui, dialog) -> None:
    dialog.advanced.setChecked(True)
    row = dialog.rows["appearance.gate.pauli"]
    line = row.editor
    assert isinstance(line, QLineEdit)
    line.setText("red")
    line.editingFinished.emit()
    assert gui.ctx.settings.get("appearance.gate.pauli") == ""  # 沒有被改
    assert not row.error.isHidden()
    assert "#RRGGBB" in row.error.text()
    assert line.text() == ""  # 編輯器退回真正的值
    line.setText("#336699")
    line.editingFinished.emit()
    assert gui.ctx.settings.get("appearance.gate.pauli") == "#336699"
    assert row.error.isHidden()
    line.setText("")  # 清空＝回到自動
    line.editingFinished.emit()
    assert gui.ctx.settings.get("appearance.gate.pauli") == ""


def test_the_theme_has_a_button_to_its_own_page_not_an_inline_editor(gui, dialog) -> None:
    row = dialog.rows["appearance.theme"]
    assert isinstance(row.editor, QPushButton)
    row.editor.click()
    assert "appearance_dialog" in gui.ctx.services
    gui.ctx.services["appearance_dialog"].reject()


def test_restart_settings_say_so(dialog) -> None:
    labels = [w.text() for w in dialog.rows["appearance.scale"].findChildren(QLabel)]
    assert any("重新啟動" in t for t in labels)


def test_page_buttons_open_the_dedicated_windows(gui, dialog) -> None:
    dialog.search.setText("快捷鍵")
    (row,) = [r for r in dialog.page_rows if r.property("commandId") == "settings.keymap"]
    row.button.click()
    assert "keymap_dialog" in gui.ctx.services
    gui.ctx.services["keymap_dialog"].reject()


@pytest.mark.parametrize(("language", "font_size"), [("en", 14), ("zh_TW", 20)])
def test_the_automatic_color_hint_is_readable(themed, qtbot, language, font_size) -> None:
    themed.ctx.catalog.load(language)
    themed.ctx.settings.set("appearance.font_size", font_size)
    dialog = SettingsDialog(themed.ctx)
    qtbot.addWidget(dialog)
    dialog.advanced.setChecked(True)
    dialog.show()
    QApplication.processEvents()
    fields = [r.editor for r in dialog.rows.values() if r.spec.type == "color"]
    assert fields
    for field in fields:
        option = QStyleOptionFrame()
        field.initStyleOption(option)
        room = field.style().subElementRect(QStyle.SubElement.SE_LineEditContents, option, field)
        hint = field.fontMetrics().horizontalAdvance(field.placeholderText())
        assert room.width() >= hint, (field.placeholderText(), room.width(), hint)


def test_a_plugin_setting_shows_up_with_its_owner(gui, qtbot) -> None:
    from qcs.app.settings import SettingSpec

    ctx = gui.ctx
    ctx.catalog.add({"p.title": "外掛的設定", "p.desc": "說明"})
    ctx.setting_specs.register(
        SettingSpec(
            id="com.example.p.name",
            type="str",
            default="量子",
            title_key="p.title",
            description_key="p.desc",
            section="section.general",
            owner="com.example.p",
            tags=("hello",),
        )
    )
    dlg = SettingsDialog(ctx)
    qtbot.addWidget(dlg)
    row = dlg.rows["com.example.p.name"]
    texts = [lbl.text() for lbl in row.findChildren(QLabel)]
    assert "外掛：com.example.p" in texts
    row.editor.setText("糾纏")
    row.editor.editingFinished.emit()
    assert ctx.settings.get("com.example.p.name") == "糾纏"


def test_a_bad_text_value_turns_the_box_red_while_typing(gui, dialog) -> None:
    from qcs.gui.widgets.field_state import field_state

    dialog.advanced.setChecked(True)
    row = dialog.rows["appearance.gate.pauli"]
    line = row.editor
    line.setText("red")
    assert field_state(line) == "invalid" and not row.error.isHidden()
    assert row.error.property("qcsRole") == "error"  # 原因和紅框同色
    line.setText("#336699")
    assert field_state(line) is None and row.error.isHidden()
    line.setText("red")
    line.editingFinished.emit()  # 按 Enter：不能用，退回原本的值；退回的值不是紅的
    assert line.text() == "" and field_state(line) is None
    assert not row.error.isHidden()
