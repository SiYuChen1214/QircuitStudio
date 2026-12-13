"""Qt 自建的視窗與按鈕即使失去 Python 區域變數，也要能繼續畫完動畫。"""

from __future__ import annotations

import gc
import weakref

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QInputDialog, QMainWindow, QMenu, QPushButton

from qcs.gui.widgets.interaction import _NATIVE_OWNERS
from qcs.gui.workspaces import WorkspaceManager

pytestmark = pytest.mark.gui


def _dialog_widgets(cls):
    return (
        w
        for w in QApplication.allWidgets()
        if isinstance(w, cls) and w.isVisible() and isinstance(w.window(), QInputDialog)
    )


def _open_choice():
    box = next(_dialog_widgets(QComboBox))
    for _ in range(3):
        box.showPopup()
        box.hidePopup()
    box.showPopup()
    popup = box.view().window()
    motion = popup._qcs_feedback
    assert motion.active
    return [weakref.ref(x) for x in (box, popup, motion, motion.ticker, motion.effect)]


def _ok():
    return next(b for b in _dialog_widgets(QPushButton) if b.isDefault())


@pytest.mark.parametrize("mode", ["on", "reduced"])
def test_workspace_dialog_native_owners_live_exactly_until_destroyed(
    themed, qtbot, monkeypatch, mode
):
    ctx, _theme = themed
    ctx.settings.set("appearance.motion", mode)
    host = QMainWindow()
    qtbot.addWidget(host)
    manager = WorkspaceManager(host, ctx, None)
    switched = []

    def switch(key):
        switched.append(key)
        return True

    monkeypatch.setattr(manager, "switch", switch)
    before = set(_NATIVE_OWNERS)

    def choose():
        try:
            # getItem 的視窗、選單、按鈕都是 C++ 建立的。測試只留下弱參照，
            # 不能自己幫忙保住連著整組動畫的 Python 父視窗。
            refs = _open_choice()
            gc.collect()
            assert all(ref() is not None for ref in refs)
            box, popup, motion = (ref() for ref in refs[:3])
            popup.grab()
            qtbot.keyClick(box.view(), Qt.Key.Key_End)
            qtbot.keyClick(box.view(), Qt.Key.Key_Return)
            assert not popup.isVisible() and not motion.active
            del box, popup, motion
            if mode == "on":
                qtbot.mousePress(_ok(), Qt.MouseButton.LeftButton)
                pressed = weakref.ref(_ok().graphicsEffect())
                gc.collect()
                assert pressed() is _ok().graphicsEffect() and pressed() is not None
                _ok().grab()
                qtbot.mouseRelease(_ok(), Qt.MouseButton.LeftButton)
            else:
                _ok().click()
        finally:
            for dialog in QApplication.topLevelWidgets():
                if (
                    isinstance(dialog, QInputDialog)
                    and dialog.parentWidget() is host
                    and dialog.isVisible()
                ):
                    dialog.reject()

    QTimer.singleShot(0, choose)
    assert manager.prompt_and_switch()
    assert switched == [manager.entries()[-1].id]
    assert set(_NATIVE_OWNERS) <= before


def test_menu_submenu_retention_does_not_keep_python_parent_alive(themed):
    ctx, _theme = themed
    ctx.settings.set("appearance.motion", "on")
    before = set(_NATIVE_OWNERS)
    parent = QMenu()
    submenu = parent.addMenu("Submenu")
    submenu.addAction("Choice")
    submenu.popup(QPoint(10, 10))
    child = weakref.ref(submenu)
    del submenu
    gc.collect()
    assert child() is not None
    child().grab()
    child().hide()
    assert not child()._qcs_feedback.active
    parent.popup(QPoint(10, 10))
    assert id(parent) not in _NATIVE_OWNERS
    parent.hide()
    owner = weakref.ref(parent)
    del parent
    gc.collect()
    assert owner() is None
    assert set(_NATIVE_OWNERS) <= before
