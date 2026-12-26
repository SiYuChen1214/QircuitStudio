"""更新內容對話框、命令、升級後的狀態列提醒。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QDialogButtonBox, QLabel

from qcs import __version__
from qcs.gui.dialogs.whats_new_dialog import WhatsNewDialog

pytestmark = pytest.mark.gui


@pytest.mark.parametrize(("language", "caption"), [("zh_TW", "關閉"), ("en", "Close")])
def test_close_button_follows_the_app_language(themed, qtbot, language, caption):
    ctx = themed.ctx
    ctx.catalog.load(language)
    ctx.settings.set("appearance.motion", "off")
    dialog = WhatsNewDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.open()
    close = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Close)
    assert close.isVisible() and close.text() == caption
    with qtbot.waitSignal(dialog.rejected):
        close.click()
    assert not dialog.isVisible()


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


def test_the_app_startup_offers_the_notes_once_per_version(qapp, qtbot, paths, monkeypatch):
    from qcs.app.paths import resolve_paths
    from tests.gui.test_autosave import RESTORE, run_startup

    # 用已存在的資料夾重現升級，不讓首次使用的模式選擇遮住狀態列。
    paths.ensure_dirs()
    upgraded = resolve_paths(program=paths.program)
    assert not upgraded.first_run
    window, _ = run_startup(qapp, qtbot, upgraded, monkeypatch, RESTORE)
    assert window.whatsnew_button.isVisibleTo(window.statusBar())
    opened = []
    monkeypatch.setattr(WhatsNewDialog, "exec", lambda dialog: opened.append(dialog))
    window.whatsnew_button.click()
    assert len(opened) == 1 and not window.whatsnew_button.isVisibleTo(window.statusBar())
    assert window.close()
    again, _ = run_startup(qapp, qtbot, upgraded, monkeypatch, RESTORE)
    assert again.ctx.settings.get("whatsnew.seen") == __version__
    assert not again.whatsnew_button.isVisibleTo(again.statusBar())
