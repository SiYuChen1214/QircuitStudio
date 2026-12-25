"""面板不能比停靠區寬：超出的部分在畫面外，那裡沒有看得見的捲軸。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QApplication, QComboBox, QScrollArea

from qcs.app.edits import AddOperation, AddQubit, SetVariable
from qcs.app.settings import SETTINGS_FORMAT_VERSION
from qcs.core.templates import TEMPLATES
from qcs.core.templates.user import refresh_user_templates, save_user_template
from qcs.gui.panels.noise_panel import current_noise
from tests.gui.conftest import combo_text_rect, make_gui

pytestmark = [pytest.mark.gui, pytest.mark.usefixtures("layout_font")]

LONG_NAME = "期末專題：含雜訊的量子傳態與糾錯碼比較，第二版修正稿（給組員看的）"
LONG_VARIABLE = "rotation_angle_of_the_first_variational_layer_alpha"
QUBITS = 7  # 128 個狀態：超過表格一次列出的數量，會多出說明文字
RIBBON = "app.toolbar"  # 功能區本來就能左右捲，兩端有箭頭


def _overflow(content) -> list[str]:
    """超出可見範圍的部分：面板本身，以及裡面不能橫向捲的捲動區。"""
    view = content.parentWidget()
    found = [f"面板 {content.width()} > {view.width()}"] if content.width() > view.width() else []
    for area in content.findChildren(QScrollArea):
        inner = area.widget()
        if (
            inner is not None
            and area.isVisibleTo(content)
            and area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            and inner.width() > area.viewport().width()
        ):
            found.append(f"{area.objectName()} {inner.width()} > {area.viewport().width()}")
    return found


def _cut_names(content) -> list[str]:
    """選單裡最長的名稱放不下，而且右緣還有筆畫：被切在字的中間，沒有縮略成「…」。"""
    found = []
    for box in content.findChildren(QComboBox):
        if not box.isVisibleTo(content) or box.count() == 0:
            continue
        metrics, field = box.fontMetrics(), combo_text_rect(box)
        longest = max(range(box.count()), key=lambda i: metrics.horizontalAdvance(box.itemText(i)))
        name = box.itemText(longest)
        if metrics.boundingRect(name).width() <= field.width():
            continue
        before = box.currentIndex()
        with QSignalBlocker(box):
            box.setCurrentIndex(longest)
            image = box.grab().toImage()
            box.setCurrentIndex(before)
        edge = range(field.top(), field.bottom() + 1)
        if len({image.pixel(field.right(), y) for y in edge}) > 1:
            found.append(f"{box.objectName()}：{name}")
    return found


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_every_panel_fits_the_smallest_window(qapp, qtbot, paths, language) -> None:
    """1280×720、狀態很多、使用者取的名稱很長。"""
    paths.data.mkdir(parents=True, exist_ok=True)
    values = {"ui.language": language}
    paths.settings_file.write_text(
        json.dumps({"format_version": SETTINGS_FORMAT_VERSION, "values": values}), encoding="utf-8"
    )
    gui = make_gui(qapp, qtbot, paths)
    window, ctx = gui.window, gui.ctx
    window.resize(1280, 720)
    while ctx.document.model.num_qubits < QUBITS:
        ctx.document.execute(AddQubit())
    ctx.noise_profiles.save(current_noise(ctx), LONG_NAME)
    save_user_template(paths.templates_dir, LONG_NAME, ctx.document.model)
    refresh_user_templates(paths.templates_dir)
    try:
        ctx.document.execute(SetVariable(LONG_VARIABLE, 0.5))
        ctx.document.execute(AddOperation("rx", (0,), params=(LONG_VARIABLE,)))
        for qubit in range(1, QUBITS):
            ctx.document.execute(AddOperation("h", (qubit,)))
        qtbot.waitUntil(
            lambda: ctx.results.statevector_revision == ctx.document.revision, timeout=30000
        )
        problems = {}
        for name, dock in window.docking.docks.items():
            if name == RIBBON:
                continue
            assert ctx.run_command(f"view.show_panel.{name}")
            QApplication.processEvents()
            if found := _overflow(dock.widget()) + _cut_names(dock.widget()):
                problems[name] = found
        assert problems == {}
    finally:
        TEMPLATES.unregister_owner("user")
