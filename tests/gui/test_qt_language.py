"""Qt 自己的文字（對話框按鈕、輸入框的右鍵選單）跟著介面語言。

程式的字都在 i18n 裡，Qt 內建的不在。沒有載入 Qt 附的翻譯時，中文介面裡的「是／否」「確定／取消」
與「複製／貼上」一律是英文，而且不會有任何錯誤訊息，只能靠看畫面才發現。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit, QMessageBox

from qcs.app.i18n import available_languages
from qcs.app.paths import resolve_paths
from qcs.gui.qt_language import translate_qt

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def translate(qapp: QApplication) -> Iterator[Callable[[str], bool]]:
    """翻譯掛在整個 QApplication 上，測完換回英文，才不會影響後面的測試。"""
    yield partial(translate_qt, qapp)
    translate_qt(qapp, "en")


def message_box_buttons(qtbot) -> list[str]:
    box = QMessageBox(
        QMessageBox.Icon.Question,
        "",
        "",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
    )
    qtbot.addWidget(box)
    return [button.text() for button in box.buttons()]


def test_dialog_buttons_are_chinese_in_the_chinese_interface(qtbot, translate) -> None:
    translate("zh_TW")

    assert message_box_buttons(qtbot) == ["是(&Y)", "否(&N)"]
    ok = QDialogButtonBox.StandardButton.Ok
    row = QDialogButtonBox(ok | QDialogButtonBox.StandardButton.Cancel)
    qtbot.addWidget(row)
    assert {button.text() for button in row.buttons()} == {"確定", "取消"}


def test_the_text_field_menu_is_chinese_in_the_chinese_interface(qtbot, translate) -> None:
    translate("zh_TW")
    field = QLineEdit("abc")
    qtbot.addWidget(field)

    menu = field.createStandardContextMenu()
    qtbot.addWidget(menu)
    texts = [action.text().split("\t")[0] for action in menu.actions() if action.text()]

    assert "複製(&C)" in texts and "貼上(&P)" in texts
    assert not [text for text in texts if text.isascii()]


def test_the_english_interface_keeps_qt_in_english(qtbot, translate) -> None:
    translate("zh_TW")
    translate("en")

    assert message_box_buttons(qtbot) == ["&Yes", "&No"]


@pytest.mark.parametrize("language", [code for code in available_languages() if code != "en"])
def test_every_interface_language_has_a_qt_translation(translate, language) -> None:
    """新增介面語言時，Qt 也要有對應的翻譯檔，否則按鈕會是英文。"""
    assert translate(language)


@pytest.mark.parametrize(("values", "text"), [({}, "是(&Y)"), ({"ui.language": "en"}, "&Yes")])
def test_startup_translates_qt_before_the_heavy_imports(tmp_path, values, text) -> None:
    """匯入套件失敗時跳出來的對話框也要是介面的語言，所以啟動的前半段就要載入。"""
    paths = resolve_paths(program=tmp_path)
    paths.settings_file.write_text(json.dumps({"values": values}), encoding="utf-8")
    code = (
        "import sys\n"
        "from pathlib import Path\n"
        "from PySide6.QtWidgets import QMessageBox\n"
        "from qcs.app.paths import resolve_paths\n"
        "from qcs.gui import early\n"
        "early.resolve_paths = lambda: resolve_paths(program=Path(sys.argv[1]))\n"
        "started = early.begin(['qcs'])\n"
        "box = QMessageBox(QMessageBox.Icon.Question, '', '', QMessageBox.StandardButton.Yes)\n"
        "print('BUTTON:' + ascii(box.buttons()[0].text()))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        cwd=ROOT,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert f"BUTTON:{text!a}" in out.stdout, out.stdout + out.stderr
