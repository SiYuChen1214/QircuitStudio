"""對話框的大小：說明文字要完整、欄位不能疊在一起，1280×720 的螢幕也要看得到最下面的按鈕。"""

from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QDialog,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
)

from qcs.app.edits import AddOperation
from qcs.app.settings import SETTINGS_FORMAT_VERSION
from qcs.gui.dialogs.assign_qubits_dialog import AssignQubitsDialog
from qcs.gui.dialogs.export_dialog import ExportDialog
from qcs.gui.dialogs.first_run import FirstRunDialog
from qcs.gui.dialogs.keymap_dialog import KeymapDialog
from qcs.gui.dialogs.matrix_gate_dialog import MatrixGateDialog
from qcs.gui.dialogs.plugins_dialog import PluginsDialog
from qcs.gui.dialogs.ribbon_custom_dialog import RibbonCustomDialog
from qcs.gui.dialogs.ribbon_visibility_dialog import RibbonVisibilityDialog
from qcs.gui.dialogs.snippets_dialog import SnippetsDialog
from qcs.gui.dialogs.template_dialog import TemplateDialog
from qcs.gui.motion import MotionDialog
from qcs.gui.panels.noise_panel import FakeBackendDialog, RuleDialog
from qcs.gui.workspaces import WorkspaceDialog
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui
ROOM = 720 - 48 - 32  # 1280×720 扣掉工作列與標題列


def settle() -> None:
    for _ in range(3):  # 換行後的高度、視窗加高、重新排版
        QApplication.processEvents()


def name_of(widget) -> str:
    return widget.objectName() or getattr(widget, "text", type(widget).__name__.format)()[:30]


def squeezed(dialog: QDialog) -> list[str]:
    """高度不夠而被切掉的說明文字，以及疊在一起的欄位。可以捲動的內容不算。"""
    problems, boxes = [], []
    scrolled = [area.widget() for area in dialog.findChildren(QScrollArea) if area.widget()]
    for kind in (QLabel, QAbstractButton, QLineEdit, QComboBox):
        for widget in dialog.findChildren(kind):
            inner = isinstance(widget.parent(), QComboBox | QLineEdit)
            if not widget.isVisible() or inner or any(s.isAncestorOf(widget) for s in scrolled):
                continue
            boxes.append((widget, QRect(widget.mapTo(dialog, QPoint(0, 0)), widget.size())))
            if isinstance(widget, QLabel) and widget.wordWrap():
                missing = widget.heightForWidth(widget.width()) - widget.height()
                if missing > 1:
                    problems.append(f"{missing} px cut: {widget.text()[:40]}")
    for (a, first), (b, second) in combinations(boxes, 2):
        if first.intersects(second) and not (a.isAncestorOf(b) or b.isAncestorOf(a)):
            problems.append(f"overlap: {name_of(a)} / {name_of(b)}")
    return problems


@pytest.mark.parametrize("font_size", [14, 20])
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_dialogs_show_all_their_text_and_fit_a_small_screen(
    qapp, qtbot, paths, language, font_size
) -> None:
    values = {"ui.language": language, "appearance.font_size": font_size}
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": SETTINGS_FORMAT_VERSION, "values": values}), encoding="utf-8"
    )
    gui = make_gui(qapp, qtbot, paths)
    ctx, window = gui.ctx, gui.window
    gate = AddOperation("cx", (0, 1))
    ctx.document.execute(gate)
    dialogs = [
        AssignQubitsDialog(ctx, gate.created_id, window),
        WorkspaceDialog(window.workspaces, window),
        RuleDialog(ctx, None, window),
    ]
    for kind in (
        ExportDialog,
        FakeBackendDialog,
        FirstRunDialog,
        KeymapDialog,
        MatrixGateDialog,
        PluginsDialog,
        RibbonCustomDialog,
        RibbonVisibilityDialog,
        SnippetsDialog,
        TemplateDialog,
    ):
        dialogs.append(kind(ctx, window))
    problems, too_tall = {}, {}
    for dialog in dialogs:
        qtbot.addWidget(dialog)
        if isinstance(dialog, ExportDialog):  # 測試的暫存路徑特別長，會多占一兩行
            dialog.folder.setText(str(Path.home()))
        dialog.show()
        settle()
        name = type(dialog).__name__
        problems[name] = squeezed(dialog)
        if isinstance(dialog, TemplateDialog | PluginsDialog):  # 每一項的說明長短不同
            for row in range(dialog.list.count()):
                dialog.list.setCurrentRow(row)
                settle()
                problems[f"{name} {row}"] = squeezed(dialog)
        if dialog.minimumHeight() > ROOM:  # 縮不到這麼矮：最下面的按鈕會在螢幕外
            too_tall[name] = dialog.minimumHeight()
        dialog.hide()
    assert not {name: found for name, found in problems.items() if found}
    assert not too_tall


def test_a_minimum_height_chosen_by_the_author_is_kept(gui, qtbot) -> None:
    dialog = MotionDialog(gui.window)
    qtbot.addWidget(dialog)
    QVBoxLayout(dialog).addWidget(QLabel("短短一行"))
    dialog.setMinimumHeight(300)
    dialog.show()
    settle()
    assert dialog.minimumHeight() == 300


def test_a_dialog_opens_inside_the_screen(gui, qtbot) -> None:
    dialog = MotionDialog(gui.window)
    qtbot.addWidget(dialog)
    dialog.resize(400, 5000)
    dialog.show()
    assert dialog.height() < dialog.screen().availableGeometry().height()
