"""更新內容對話框、命令、升級後的狀態列提醒。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QLabel

from qcs import __version__
from qcs.gui.dialogs.whats_new_dialog import WhatsNewDialog

pytestmark = pytest.mark.gui


def test_command_opens_the_dialog_and_records_the_version(gui, monkeypatch) -> None:
    opened = []
    monkeypatch.setattr(WhatsNewDialog, "exec", lambda self: opened.append(self))
    gui.window.offer_whats_new()
    assert gui.window.whatsnew_button.isVisibleTo(gui.window.statusBar())
    gui.ctx.run_command("help.whats_new")
    assert len(opened) == 1
    assert gui.ctx.settings.get("whatsnew.seen") == __version__
    assert not gui.window.whatsnew_button.isVisibleTo(gui.window.statusBar())


def test_dialog_lists_every_release_newest_first(gui) -> None:
    dialog = WhatsNewDialog(gui.ctx, gui.window)
    headings = [
        label.text()
        for label in dialog.findChildren(QLabel)
        if label.property("qcsRole") == "heading"
    ]
    assert len(headings) == len(dialog.notes)
    assert headings[0].startswith("v" + dialog.notes[0].version)
    assert "（" in headings[[n.version for n in dialog.notes].index(__version__)]  # 標出目前使用中
    items = [
        label.text()
        for label in dialog.findChildren(QLabel)
        if label.objectName() == "WhatsNewItem"
    ]
    assert len(items) == sum(len(n.new) + len(n.fixed) for n in dialog.notes)


def test_notes_are_shown_as_plain_text(gui) -> None:
    dialog = WhatsNewDialog(gui.ctx, gui.window)
    from PySide6.QtCore import Qt

    for label in dialog.findChildren(QLabel):
        if label.objectName() == "WhatsNewItem":
            assert label.textFormat() == Qt.TextFormat.PlainText


def test_no_reminder_once_the_version_was_seen(gui) -> None:
    gui.ctx.settings.set("whatsnew.seen", __version__)
    gui.window.whatsnew_button.hide()
    gui.window.offer_whats_new()
    assert not gui.window.whatsnew_button.isVisibleTo(gui.window.statusBar())


def test_reminder_comes_after_an_upgrade(gui) -> None:
    gui.ctx.settings.set("whatsnew.seen", "0.9.0")
    gui.window.offer_whats_new()
    assert gui.window.whatsnew_button.isVisibleTo(gui.window.statusBar())
    assert gui.window.statusBar().currentMessage() == gui.ctx.tr(
        "whatsnew.updated", version=__version__
    )


def test_the_app_startup_offers_the_notes() -> None:
    from pathlib import Path

    source = (Path(__file__).parents[2] / "qcs" / "gui" / "app.py").read_text(encoding="utf-8")
    assert "window.offer_whats_new()" in source
