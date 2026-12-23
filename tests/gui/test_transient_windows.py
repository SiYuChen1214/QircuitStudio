"""對話框、訊息、右鍵選單關掉就要釋放。

它們的父物件是主視窗，不刪就會一直留著：設定視窗一份有四百多個元件，之後每次換主題、
換工作區都要替它們重新套樣式，程式會越用越慢。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox, QPushButton

from qcs.app.edits import AddOperation
from qcs.gui.panels import noise_panel

pytestmark = pytest.mark.gui

COMMANDS = (
    "settings.open",
    "settings.appearance",
    "settings.keymap",
    "settings.snippets",
    "settings.plugins",
    "workspace.manage",
    "template.browse",
    "export.figures",
    "gate.new_matrix",
    "view.command_palette",
    "help.about",
)


def _dialogs(window) -> list[QDialog]:
    """這個視窗開出來的對話框。同一個行程裡，別的測試建的可能還沒回收，不算。"""
    return [
        w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.parent() is window
    ]


def _close_and_flush(window) -> list[str]:
    """關掉所有對話框，回傳還留著的。"""
    for dialog in _dialogs(window):
        dialog.reject()
    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return [type(d).__name__ for d in _dialogs(window)]


def test_closed_dialogs_are_released(gui) -> None:
    ctx, window = gui.ctx, gui.window
    kept = {}
    for command in COMMANDS:
        assert ctx.run_command(command), command
        assert _dialogs(window), command
        if left := _close_and_flush(window):
            kept[command] = left
    openers = {
        "error": lambda: ctx.report_error("file.open", OSError("壞掉的檔案")),
        "rule": lambda: noise_panel.add_rule(ctx, window),
        "fake backend": lambda: noise_panel.pick_fake_backend(ctx, window),
        "simulation refused": lambda: window.runner._notify("memory.title", "記憶體不夠"),
    }
    for name, show in openers.items():
        show()
        assert _dialogs(window), name
        if left := _close_and_flush(window):
            kept[name] = left
    assert kept == {}


def test_the_memory_warning_stays_in_front_of_the_main_window(gui, monkeypatch) -> None:
    """沒有指定主視窗的訊息，在主視窗上點一下就被蓋到後面，看起來像按了執行卻沒有反應。"""
    parents = []

    def answer(parent, *_args):
        parents.append(parent)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", answer)
    assert gui.window.runner._confirm("memory.title", "很大的模擬")
    assert parents == [gui.window]


def test_closing_the_settings_leaves_no_stray_buttons(gui) -> None:
    """沒有父物件的元件不會跟著對話框一起刪，會變成看不見的獨立視窗，換主題時一直要替它套樣式。"""

    def strays() -> list[str]:
        return [
            w.objectName() for w in QApplication.topLevelWidgets() if isinstance(w, QPushButton)
        ]

    before = strays()
    for _ in range(2):
        assert gui.ctx.run_command("settings.open")
        _close_and_flush(gui.window)
    assert strays() == before


def test_a_closed_context_menu_is_released(gui, monkeypatch) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    view = gui.ctx.services["canvas_view"]
    build = view.build_context_menu

    def silent(op_id):
        menu = build(op_id)
        menu.exec = lambda *_a: None  # 不真的彈出來等人選
        return menu

    monkeypatch.setattr(view, "build_context_menu", silent)
    before = len(view.findChildren(QMenu))
    for _ in range(3):
        pos = QPoint(5, 5)
        view.contextMenuEvent(
            QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, view.mapToGlobal(pos))
        )
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert len(view.findChildren(QMenu)) == before
