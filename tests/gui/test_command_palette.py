"""命令面板的清單：只建看得到的列，捲動、搜尋、選取都要跟得上。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]
HELPER = Path(__file__).with_name("_palette_helper.py")


@pytest.fixture
def palette(gui):
    gui.ctx.run_command("view.command_palette")
    QApplication.processEvents()
    return gui.window._palette


def titles(palette) -> list[QLabel]:
    return palette.list.findChildren(QLabel, "PaletteTitle")


def test_opening_builds_only_the_rows_in_view(palette) -> None:
    """兩百多個命令各建三個元件，按下 Ctrl+P 要等 0.3 秒以上才出現；打字時每按一個鍵再等一次。"""
    assert len(palette.visible_command_ids()) > 100
    assert 5 <= len(titles(palette)) <= 30


def test_every_row_in_view_shows_its_command(gui, palette) -> None:
    view = palette.list
    bar = view.verticalScrollBar()
    for position in (0, bar.maximum() // 2, bar.maximum()):
        bar.setValue(position)
        QApplication.processEvents()
        shown = [
            view.item(row)
            for row in range(view.count())
            if view.visualItemRect(view.item(row)).intersects(view.viewport().rect())
        ]
        assert shown
        for item in shown:
            title = view.itemWidget(item).findChild(QLabel, "PaletteTitle")
            command = gui.ctx.commands.get(item.data(Qt.ItemDataRole.UserRole))
            assert title.text() == gui.ctx.command_title(command)


def test_only_the_current_row_is_marked_as_selected(palette, qtbot) -> None:
    view = palette.list

    def marked() -> list[int]:
        return [
            row
            for row in range(view.count())
            if (widget := view.itemWidget(view.item(row))) is not None
            and any(label.property("qcsSelected") for label in widget.findChildren(QLabel))
        ]

    assert marked() == [0]
    for _ in range(25):  # 一路按到畫面外，清單會自己往下捲
        qtbot.keyClick(palette.input, Qt.Key.Key_Down)
    assert view.currentRow() == 25 and marked() == [25]
    palette.input.setText("dark")
    assert view.currentRow() == 0 and marked() == [0]


def test_no_match_shows_one_message_and_survives_resizing(gui, palette, qtbot) -> None:
    palette.input.setText("zzzzqqqq")
    palette.resize(palette.width(), palette.height() + 80)
    QApplication.processEvents()
    assert palette.list.count() == 1
    assert palette.list.item(0).text() == gui.ctx.tr("palette.empty")
    qtbot.keyClick(palette.input, Qt.Key.Key_Return)  # 沒有命令可執行：面板留著
    assert palette.isVisible()
    palette.input.setText("")
    assert len(titles(palette)) >= 5


def test_a_taller_palette_fills_the_extra_rows(palette) -> None:
    before = len(titles(palette))
    palette.resize(palette.width(), palette.height() + 200)
    QApplication.processEvents()
    assert len(titles(palette)) > before


@pytest.mark.parametrize("answer", ["cancel", "save", "discard"])
@pytest.mark.parametrize("how", ["click", "double", "enter"])
def test_a_command_that_opens_a_dialog_runs_once_without_crashing(tmp_path, how, answer) -> None:
    """用滑鼠點「新增專案」，詢問視窗開著時面板就被刪掉，回到滑鼠事件後整個程式閃退。"""
    (tmp_path / "plugins").mkdir()
    done = subprocess.run(
        [sys.executable, "-B", str(HELPER), how, answer, str(tmp_path)],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT), "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert done.returncode == 0, (done.returncode, done.stderr[-2000:])
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["prompts"] == 1
    assert result["saves"] == (1 if answer == "save" else 0)
    assert result["before"] > 0
    assert result["after"] == (result["before"] if answer == "cancel" else 0)


def test_a_command_queued_before_the_window_closes_does_not_run(gui, palette, qtbot) -> None:
    palette.input.setText(gui.ctx.command_title(gui.ctx.commands.get("view.theme_dark")))
    qtbot.keyClick(palette.input, Qt.Key.Key_Return)
    gui.window.close()
    QApplication.processEvents()
    assert gui.ctx.settings.get("appearance.theme") != "dark"
    assert "view.theme_dark" not in gui.ctx.recent_commands.items
