"""套件新版提醒（狀態列按鈕、對話框、命令）。查詢函式一律換成假的，不連網。"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from threading import Event

import pytest
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMessageBox

from qcs.app.update_check import PackageUpdate
from qcs.gui.update_check import UpdateChecker

pytestmark = pytest.mark.gui

UPDATES = [PackageUpdate("qiskit", "2.6.2", "2.7.0"), PackageUpdate("PySide6", "6.12.0", "6.13.0")]


def use_finder(monkeypatch, gui, result, calls=None):
    def finder():
        if calls is not None:
            calls.append(1)
        return result

    monkeypatch.setattr(type(gui.window), "_update_finder", staticmethod(finder))


def test_nothing_is_checked_just_by_opening_the_window(gui) -> None:
    """測試與一般建立視窗不連網：只有 app.py 啟動時才會呼叫 start_update_check。"""
    assert getattr(gui.window, "_update_checker", None) is None
    assert not gui.window.update_button.isVisible()


def test_manual_check_shows_the_notice_and_remembers_the_day(gui, qtbot, monkeypatch) -> None:
    use_finder(monkeypatch, gui, (UPDATES, True))
    gui.ctx.run_command("help.check_updates")
    qtbot.waitUntil(lambda: gui.window.update_button.isVisible(), timeout=5000)
    assert "2" in gui.window.update_button.text()
    assert gui.ctx.settings.get("updates.last_check") == date.today().isoformat()
    assert gui.window.pending_updates == UPDATES


def test_dialog_lists_versions_and_copies_the_upgrade_command(gui, qtbot, monkeypatch) -> None:
    use_finder(monkeypatch, gui, (UPDATES, True))
    gui.window.start_update_check(force=True)
    qtbot.waitUntil(lambda: gui.window.update_button.isVisible(), timeout=5000)
    gui.window._error_boxes.clear()
    gui.window.show_updates()
    box = gui.window._error_boxes[-1]
    assert isinstance(box, QMessageBox)
    assert "2.6.2" in box.text() and "2.7.0" in box.text() and "PySide6" in box.text()
    assert "PySide6-Essentials" in box.informativeText()  # 指令用實際安裝的名稱
    copy = next(b for b in box.buttons() if b.text() == gui.ctx.tr("update.copy"))
    copy.click()
    assert "pip install --upgrade qiskit PySide6-Essentials" in QGuiApplication.clipboard().text()
    box.close()


def test_manual_check_says_so_when_everything_is_current(gui, qtbot, monkeypatch) -> None:
    use_finder(monkeypatch, gui, ([], True))
    gui.window.start_update_check(force=True)
    qtbot.waitUntil(
        lambda: gui.window.statusBar().currentMessage() == gui.ctx.tr("update.latest"), timeout=5000
    )
    assert not gui.window.update_button.isVisible()


def test_failed_check_does_not_count_as_checked_today(gui, qtbot, monkeypatch) -> None:
    use_finder(monkeypatch, gui, ([], False))
    gui.window.start_update_check(force=True)
    qtbot.waitUntil(
        lambda: gui.window.statusBar().currentMessage() == gui.ctx.tr("update.failed"), timeout=5000
    )
    assert gui.ctx.settings.get("updates.last_check") == ""  # 下次開程式再試


def test_automatic_check_runs_when_due_and_enabled(gui, qtbot, monkeypatch) -> None:
    calls: list[int] = []
    use_finder(monkeypatch, gui, (UPDATES, True), calls)
    gui.ctx.settings.set("updates.last_check", (date.today() - timedelta(days=1)).isoformat())
    gui.window.start_update_check()
    qtbot.waitUntil(lambda: gui.window.update_button.isVisible(), timeout=5000)
    assert calls == [1]


def test_automatic_check_is_skipped_after_a_check_today(gui, monkeypatch) -> None:
    calls: list[int] = []
    use_finder(monkeypatch, gui, (UPDATES, True), calls)
    gui.ctx.settings.set("updates.last_check", date.today().isoformat())
    gui.window.start_update_check()
    assert calls == [] and getattr(gui.window, "_update_checker", None) is None


def test_automatic_check_is_skipped_when_turned_off(gui, monkeypatch) -> None:
    calls: list[int] = []
    use_finder(monkeypatch, gui, (UPDATES, True), calls)
    gui.ctx.settings.set("updates.check", False)
    gui.window.start_update_check()
    assert calls == [] and getattr(gui.window, "_update_checker", None) is None


def test_packaged_app_never_checks_and_explains_when_asked(gui, monkeypatch) -> None:
    calls: list[int] = []
    use_finder(monkeypatch, gui, (UPDATES, True), calls)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    gui.window.start_update_check()
    gui.window.start_update_check(force=True)
    assert calls == []
    assert gui.window.statusBar().currentMessage() == gui.ctx.tr("update.packaged")


def test_the_setting_is_on_by_default_and_the_app_starts_the_check(
    qapp, qtbot, paths, monkeypatch
) -> None:
    from tests.gui.test_autosave import RESTORE, run_startup

    checks = []
    monkeypatch.setattr(UpdateChecker, "start", lambda self: checks.append(self))
    window, _ = run_startup(qapp, qtbot, paths, monkeypatch, RESTORE)
    assert window.ctx.settings.get("updates.check") is True
    assert checks == [window._update_checker]
    assert window.ctx.qiskit_ready
    assert not window.pending_updates


def test_completed_checks_release_their_qt_objects(gui, qtbot, monkeypatch) -> None:
    calls = []
    use_finder(monkeypatch, gui, ([], True), calls)
    for count in range(1, 4):
        gui.window.statusBar().clearMessage()
        gui.window.start_update_check(force=True)
        qtbot.waitUntil(
            lambda: gui.window.statusBar().currentMessage() == gui.ctx.tr("update.latest")
        )
        assert len(calls) == count
    assert len(gui.window.findChildren(UpdateChecker)) <= 1


@pytest.mark.parametrize("close", ["open", "cancel", "closed"])
def test_manual_request_joins_an_active_check_without_reopening_a_closed_window(
    gui, qtbot, monkeypatch, close
) -> None:
    started, release = Event(), Event()
    calls, shown = [], []

    def finder():
        calls.append(1)
        started.set()
        if not release.wait(30):
            raise TimeoutError
        return UPDATES, True

    window = gui.window
    monkeypatch.setattr(type(window), "_update_finder", staticmethod(finder))
    monkeypatch.setattr(window, "show_updates", lambda: shown.append(True))
    window.start_update_check()
    checker = window._update_checker
    try:
        qtbot.waitUntil(started.is_set)
        window.start_update_check(force=True)
        if close == "closed":
            assert window.close()
        elif close == "cancel":
            with monkeypatch.context() as patch:
                patch.setattr(window.files, "confirm_discard", lambda: False)
                assert not window.close()
    finally:
        with qtbot.waitSignal(checker.done, timeout=5000):
            release.set()
    assert calls == [1]
    if close == "closed":
        assert not shown and not window.pending_updates
        assert window.ctx.settings.get("updates.last_check") == ""
    else:
        assert shown == [True] and window.pending_updates == UPDATES
