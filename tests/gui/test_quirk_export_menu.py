"""#128：外掛的匯出格式放在「檔案 → 匯出」，Quirk 匯出命令有看得見的專屬圖示。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import QApplication, QFileDialog, QToolButton

from qcs.app.edits import AddOperation
from qcs.core.exporters import EXPORTERS
from qcs.gui.commands.palette import rank_commands
from qcs.gui.widgets.ribbon_icons import glyph_for_command, glyph_icon
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]
QUIRK = "com.qcircuitstudio.example-quirk-export"
HELLO = "com.qcircuitstudio.example-hello"
COMMAND = "export.format.quirk-json"
CUSTOM = "com.example.custom-exporter"
BUILTIN_EXPORTS = [
    "file.export_qasm3",
    "file.export_qasm2",
    "file.export_latex",
    "file.export_script",
    "export.figures",
    "export.csv",
    "transpile.export_csv",
    "scan.export_csv",
]


@pytest.fixture
def cleanup():
    hosts = []
    yield hosts
    for host in hosts:
        for plugin_id in list(host.plugins):
            if host.is_enabled(plugin_id):
                host.disable(plugin_id)


def copy_plugins(paths) -> None:
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")


@pytest.fixture
def wired(gui, paths, cleanup):
    copy_plugins(paths)
    gui.ctx.plugins.discover()
    cleanup.append(gui.ctx.plugins)
    return gui


def export_button(gui):
    page = gui.window.toolbar.ribbon._page_widgets["file"]
    label = gui.ctx.tr("ribbon.menu.export")
    matches = [
        b for b in page.findChildren(QToolButton) if b.menu() is not None and b.text() == label
    ]
    assert len(matches) == 1
    return matches[0]


def menu_ids(gui) -> list[str]:
    return [a.objectName().removeprefix("action:") for a in export_button(gui).menu().actions()]


def locations(gui, command: str = COMMAND) -> list[tuple[str, str]]:
    """實際畫面上這個命令出現的位置：（分頁，直接按鈕或下拉選單）。"""
    found = []
    for tab, page in gui.window.toolbar.ribbon._page_widgets.items():
        for b in page.findChildren(QToolButton):
            if b.property("commandId") == command:
                found.append((tab, ""))
            if b.menu() is not None:
                for action in b.menu().actions():
                    if action.objectName() == f"action:{command}":
                        found.append((tab, b.text()))
    return found


def entry(gui):
    actions = [
        a for a in export_button(gui).menu().actions() if a.objectName() == f"action:{COMMAND}"
    ]
    assert len(actions) == 1
    return actions[0]


def icon_image(icon: QIcon, size: int = 24, mode=QIcon.Mode.Normal):
    assert not icon.isNull()
    pixmap = icon.pixmap(QSize(size, size), mode)
    assert not pixmap.isNull()
    image = pixmap.toImage()
    painted = sum(
        1
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 0
    )
    assert painted > 20
    colors = {
        image.pixelColor(x, y).name()
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() == 255
    }
    return image, colors


def any_close(colors: set[str], expected: str) -> bool:
    want = QColor(expected)
    for name in colors:
        got = QColor(name)
        if (
            max(
                abs(got.red() - want.red()),
                abs(got.green() - want.green()),
                abs(got.blue() - want.blue()),
            )
            <= 3
        ):
            return True
    return False


def palette_has(gui) -> bool:
    return COMMAND in [c.id for c in rank_commands(gui.ctx, "quirk")]


@pytest.mark.parametrize("language", ["zh_TW", "en"])
@pytest.mark.parametrize("mode", ["research", "beginner"])
def test_quirk_export_is_in_file_export_and_writes_asymmetric_circuit(
    qapp, qtbot, paths, cleanup, tmp_path, monkeypatch, language, mode
):
    copy_plugins(paths)
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps(
            {
                "format_version": 1,
                "values": {"ui.language": language, "ui.mode": mode, "appearance.motion": "off"},
            }
        ),
        encoding="utf-8",
    )
    gui = make_gui(qapp, qtbot, paths)
    host = gui.ctx.plugins
    host.discover()
    cleanup.append(host)

    assert not host.is_enabled(QUIRK)
    assert locations(gui) == []
    assert menu_ids(gui) == BUILTIN_EXPORTS
    assert not palette_has(gui)

    assert host.enable(QUIRK).status == "enabled"
    QApplication.processEvents()
    file_label, export_label, title = (
        ("檔案", "匯出", "匯出：Quirk JSON…")
        if language == "zh_TW"
        else ("File", "Export", "Export: Quirk JSON…")
    )
    assert gui.window.toolbar.ribbon._tab_buttons["file"].text() == file_label
    assert locations(gui) == [("file", export_label)]
    assert menu_ids(gui) == [*BUILTIN_EXPORTS, COMMAND]
    action = entry(gui)
    assert action.text() == title and action.isEnabled()
    assert glyph_for_command(COMMAND) == "quirk"
    icon_image(action.icon())
    assert palette_has(gui)

    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (1, 0)))
    output = tmp_path / "輸出"
    output.mkdir()
    target = output / "circuit.json"
    asked = []

    def save(parent, dialog_title, start, filter_text):
        asked.append((dialog_title, start, filter_text))
        return str(target), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(save))
    action.trigger()
    assert json.loads(target.read_text(encoding="utf-8")) == {"cols": [["H", 1], ["X", "•"]]}
    assert len(asked) == 1
    assert asked[0][0] == ("匯出 Quirk JSON" if language == "zh_TW" else "Export Quirk JSON")
    assert "*.json" in asked[0][2]


@pytest.mark.parametrize("theme", ["tide-light", "tide-dark"])
def test_quirk_icon_is_visible_follows_theme_and_is_not_the_empty_square(wired, theme):
    gui = wired
    gui.ctx.plugins.enable(QUIRK)
    gui.ctx.settings.set("appearance.theme", theme)
    QApplication.processEvents()
    tokens = gui.ctx.services["theme"].tokens
    action = entry(gui)
    for size in (16, 20, 24, 36):
        for mode, token in (
            (QIcon.Mode.Normal, "color.text"),
            (QIcon.Mode.Disabled, "color.text-disabled"),
        ):
            image, colors = icon_image(action.icon(), size, mode)
            assert any_close(colors, tokens[token]), (colors, tokens[token])
            fallback = glyph_icon("dot", tokens["color.text"], tokens["color.text-disabled"])
            assert image != fallback.pixmap(QSize(size, size), mode).toImage()
            parent = export_button(gui).icon()
            assert image != parent.pixmap(QSize(size, size), mode).toImage()

    gui.ctx.settings.set("ribbon.mode", "compact")
    QApplication.processEvents()
    assert locations(gui) == [("file", gui.ctx.tr("ribbon.menu.export"))]
    icon_image(entry(gui).icon())


def test_disabling_and_reenabling_removes_and_restores_only_one_entry(wired, tmp_path, monkeypatch):
    gui = wired
    host = gui.ctx.plugins
    opened = []
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *args: opened.append(args) or ("", "")),
    )
    for _ in range(3):
        assert host.enable(QUIRK).status == "enabled"
        QApplication.processEvents()
        assert locations(gui) == [("file", "匯出")]
        icon_image(entry(gui).icon())
        entry(gui).trigger()  # 取消存檔
        host.disable(QUIRK)
        QApplication.processEvents()
        assert locations(gui) == []
        assert menu_ids(gui) == BUILTIN_EXPORTS
        assert COMMAND not in gui.ctx.commands and "quirk-json" not in EXPORTERS
        assert not palette_has(gui)
        assert not gui.ctx.run_command(COMMAND)
    assert len(opened) == 3
    assert not [
        p
        for p in tmp_path.rglob("*.json")
        if '"cols"' in p.read_text(encoding="utf-8", errors="ignore")
    ]


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_unsupported_circuit_reports_translated_error_from_the_menu(
    qapp, qtbot, paths, cleanup, monkeypatch, language
):
    copy_plugins(paths)
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"ui.language": language}}), encoding="utf-8"
    )
    gui = make_gui(qapp, qtbot, paths)
    host = gui.ctx.plugins
    host.discover()
    cleanup.append(host)
    host.enable(QUIRK)
    gui.ctx.document.execute(AddOperation("rx", (1,), params=("0.3",)))
    opened, errors = [], []
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *a: opened.append(a) or ("", ""))
    )
    monkeypatch.setattr(gui.ctx, "report_error", lambda where, exc: errors.append(str(exc)))
    entry(gui).trigger()
    assert opened == []
    expected = {
        "zh_TW": "這些閘這個範例還不會轉成 Quirk：rx。",
        "en": "This example cannot convert these gates to Quirk yet: rx.",
    }
    assert len(errors) == 1 and errors[0].startswith(expected[language])


def test_previously_enabled_plugin_appears_in_file_export_at_startup(
    qapp, qtbot, paths, cleanup, monkeypatch
):
    from qcs.gui import app as gui_app

    copy_plugins(paths)
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.plugin_state_file.write_text(json.dumps({"enabled": {QUIRK: True}}), encoding="utf-8")
    original = gui_app.build_context

    def build_with_plugins(*args, **kwargs):
        ctx, host = original(*args, **kwargs)
        cleanup.append(host)
        host.discover()
        host.load_all()  # 正式程式在建立主視窗之前載入已啟用的外掛
        return ctx, host

    monkeypatch.setattr(gui_app, "build_context", build_with_plugins)
    gui = make_gui(qapp, qtbot, paths)
    assert gui.ctx.plugins.plugins[QUIRK].status == "enabled"
    assert locations(gui) == [("file", "匯出")]
    icon_image(entry(gui).icon())


def test_other_plugin_exporters_share_the_menu_and_other_commands_stay_in_home(wired, paths):
    gui = wired
    folder = paths.builtin_plugins_dir / "custom_exporter"
    folder.mkdir(parents=True)
    manifest = [
        f'id = "{CUSTOM}"',
        'name = "Custom"',
        'version = "0.1.0"',
        'api_version = "1"',
        'description = "Custom exporter"',
        "gui = false",
    ]
    (folder / "plugin.toml").write_text("\n".join(manifest), encoding="utf-8")
    source = [
        "from qcs.core.exporters import ExportFormat",
        "",
        "def register(api):",
        "    api.exporters.register(",
        "        ExportFormat(",
        "            id='custom-format',",
        "            title_key='missing.custom',",
        "            extension='.txt',",
        "            build=lambda model: 'custom',",
        "            title_literal='Custom',",
        "        )",
        "    )",
    ]
    (folder / "__init__.py").write_text("\n".join(source), encoding="utf-8")
    host = gui.ctx.plugins
    host.discover()
    assert host.enable(HELLO).status == "enabled"
    info = host.enable(CUSTOM)
    assert info.status == "enabled", info.error
    host.enable(QUIRK)
    QApplication.processEvents()

    custom = "export.format.custom-format"
    assert set(menu_ids(gui)) == {*BUILTIN_EXPORTS, COMMAND, custom}
    assert menu_ids(gui)[: len(BUILTIN_EXPORTS)] == BUILTIN_EXPORTS
    assert locations(gui, custom) == [("file", "匯出")]
    assert locations(gui, "example.hello") == [("home", "")]
    custom_action = next(
        a for a in export_button(gui).menu().actions() if a.objectName() == f"action:{custom}"
    )
    assert glyph_for_command(custom) == "plugin_export"
    icon_image(custom_action.icon())

    host.disable(CUSTOM)
    QApplication.processEvents()
    assert locations(gui, custom) == []
    assert menu_ids(gui) == [*BUILTIN_EXPORTS, COMMAND]


def test_hidden_export_menu_and_custom_ribbon_keep_usual_behavior(wired):
    gui = wired
    gui.ctx.plugins.enable(QUIRK)
    gui.ctx.settings.set("ribbon.custom", [COMMAND])
    QApplication.processEvents()
    assert sorted(locations(gui)) == [("file", "匯出"), ("home", "")]
    custom_button = next(
        b
        for b in gui.window.toolbar.ribbon._page_widgets["home"].findChildren(QToolButton)
        if b.property("commandId") == COMMAND
    )
    icon_image(custom_button.icon())

    gui.ctx.settings.set("ribbon.custom", [])
    gui.ctx.settings.set("ribbon.hidden", ["file/exchange/ribbon.menu.export"])
    QApplication.processEvents()
    assert locations(gui) == []
    assert palette_has(gui)

    gui.ctx.settings.set("ribbon.hidden", [])
    QApplication.processEvents()
    assert locations(gui) == [("file", "匯出")]
    icon_image(entry(gui).icon())


@pytest.mark.parametrize("theme", ["tide-light", "tide-dark"])
def test_highlighted_export_entry_uses_highlighted_text_color(wired, theme):
    gui = wired
    gui.ctx.plugins.enable(QUIRK)
    gui.ctx.settings.set("appearance.theme", theme)
    QApplication.processEvents()
    menu = export_button(gui).menu()
    action = entry(gui)
    menu.popup(gui.window.mapToGlobal(gui.window.rect().center()))
    try:
        menu.setActiveAction(action)
        QApplication.processEvents()
        image = menu.grab().toImage()
        rect = menu.actionGeometry(action)
        ratio = image.devicePixelRatio()
        # 只看圖示所在的左側區域，排除文字。
        colors = set()
        for x in range(rect.left(), min(rect.left() + 34, rect.right())):
            for y in range(rect.top(), rect.bottom() + 1):
                colors.add(image.pixelColor(int(x * ratio), int(y * ratio)).name())
        expected = menu.palette().highlightedText().color().name()
        assert any_close(colors, expected), (colors, expected)
    finally:
        menu.hide()
