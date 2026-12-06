"""英文介面：用英文啟動，把每個面板、選單、對話框裡會顯示的文字掃一遍，不能有中文（階段 6 驗收）。

和 `test_panel_states.py` 同一套掃描，只是語言換成英文，並多掃選單、動作、表格標題與提示。
"""

from __future__ import annotations

import json
import re

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QPlainTextEdit,
    QTableWidget,
    QWidget,
)

from qcs.app.edits import AddOperation
from qcs.app.settings import SETTINGS_FORMAT_VERSION
from tests.gui.conftest import make_gui
from tests.gui.test_panel_states import DIALOG_COMMANDS, collect_texts, raise_all_panels
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui

CJK = re.compile(r"[　-〿一-鿿＀-￯]")
AUTONYMS = {"繁體中文（台灣）"}  # 語言的自稱


def extra_texts(root: QWidget) -> list[tuple[str, str]]:
    """collect_texts 沒掃的：提示、表格、動作（選單）、輸入框的提示、特殊值文字、視窗標題。"""
    found: list[tuple[str, str]] = []

    def add(source: str, text: str) -> None:
        text = (text or "").strip()
        if text:
            found.append((source, text))

    for widget in [root, *root.findChildren(QWidget)]:
        name = f"{type(widget).__name__}#{widget.objectName()}"
        add(name + ".toolTip", widget.toolTip())
        add(name + ".windowTitle", widget.windowTitle())
        if isinstance(widget, QTableWidget):
            for c in range(widget.columnCount()):
                item = widget.horizontalHeaderItem(c)
                add(name + ".hheader", item.text() if item else "")
            for r in range(widget.rowCount()):
                item = widget.verticalHeaderItem(r)
                add(name + ".vheader", item.text() if item else "")
        if isinstance(widget, QPlainTextEdit):
            add(name + ".placeholder", widget.placeholderText())
        if isinstance(widget, QAbstractSpinBox):
            add(name + ".special", getattr(widget, "specialValueText", lambda: "")())
    for action in root.findChildren(QAction):
        add(f"QAction#{action.objectName()}", action.text())
        add(f"QAction#{action.objectName()}.toolTip", action.toolTip())
    return found


def chinese_in(root: QWidget) -> list[str]:
    bad = []
    for source, text in [*collect_texts(root), *extra_texts(root)]:
        if CJK.search(text) and text not in AUTONYMS:
            bad.append(f"{source}: {text[:70]!r}")
    return bad


@pytest.fixture
def english(qapp, qtbot, paths):
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": SETTINGS_FORMAT_VERSION, "values": {"ui.language": "en"}}),
        encoding="utf-8",
    )
    return make_gui(qapp, qtbot, paths)


def test_the_window_starts_in_english(english) -> None:
    assert english.ctx.catalog.language == "en"
    assert english.ctx.tr("cmd.edit.undo") == "Undo"
    assert not CJK.search(english.window.windowTitle())


def test_the_main_window_and_menus_have_no_chinese(english) -> None:
    window = english.window
    assert chinese_in(window) == []
    titles = [a.text() for a in window.menuBar().actions()]
    assert "File" in "".join(titles) and not CJK.search("".join(titles))


def test_every_panel_has_no_chinese_in_each_state(english, qtbot) -> None:
    ctx = english.ctx
    raise_all_panels(english)
    bad = []
    for panel_id, dock in english.window.docking.docks.items():
        if dock.widget() is not None:
            bad += [f"[{panel_id}] {p}" for p in chinese_in(dock.widget())]
        assert not CJK.search(dock.windowTitle()), (panel_id, dock.windowTitle())
    assert bad == []  # 空電路
    for gate, qubits in (("h", (0,)), ("cx", (0, 1)), ("rx", (1,))):
        ctx.document.execute(AddOperation(gate, qubits))
    ctx.selection.set({ctx.document.model.operations[0].id})
    raise_all_panels(english)
    for panel_id, dock in english.window.docking.docks.items():
        if dock.widget() is not None:
            bad += [f"[{panel_id}] {p}" for p in chinese_in(dock.widget())]
    assert bad == []  # 有電路、有選取的閘
    apply_bell_noise_preset(ctx)
    assert ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: ctx.results.result is not None, timeout=120000)
    raise_all_panels(english)
    for panel_id, dock in english.window.docking.docks.items():
        if dock.widget() is not None:
            bad += [f"[{panel_id}] {p}" for p in chinese_in(dock.widget())]
    assert bad == []  # 有結果


@pytest.mark.parametrize(("command", "service"), DIALOG_COMMANDS)
def test_every_dialog_has_no_chinese(english, command, service) -> None:
    assert english.ctx.run_command(command)
    dialog = english.ctx.services[service]
    try:
        assert chinese_in(dialog) == []
        assert not CJK.search(dialog.windowTitle())
    finally:
        dialog.reject()
        QApplication.processEvents()


def test_every_command_and_setting_has_an_english_title(english) -> None:
    """命令面板與設定頁用的標題：每個內建命令、設定都有英文（沒有退回鍵本身）。"""
    ctx = english.ctx
    bad = []
    for cmd in ctx.commands:
        title = ctx.command_title(cmd)
        if CJK.search(title) or title == cmd.title_key:
            bad.append(f"命令 {cmd.id}: {title!r}")
        if CJK.search(ctx.tr(cmd.category)):
            bad.append(f"命令分類 {cmd.category}")
    for spec in ctx.setting_specs:
        title = ctx.tr(spec.title_key)
        if CJK.search(title) or title == spec.title_key:
            bad.append(f"設定 {spec.id}: {title!r}")
    assert bad == []
