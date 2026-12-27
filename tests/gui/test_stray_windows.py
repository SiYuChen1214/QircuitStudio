"""操作時不可以多開出獨立的視窗：它會閃一下，還可能搶走主視窗的焦點。

啟動時的檢查在 `test_startup_windows.py`。"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtTest import QTest

from qcs.core.gates import GATES
from tests.gui.test_plugins_dialog import write_plugin
from tests.gui.test_results_round10 import give_result
from tests.gui.test_startup_windows import _WindowShowSpy

pytestmark = pytest.mark.gui


@pytest.fixture
def shown(gui, qapp) -> Iterator[list[str]]:
    """主視窗開好之後，以獨立視窗顯示過的元件。它們很快就收掉，要在顯示的當下記錄。"""
    spy = _WindowShowSpy()
    qapp.installEventFilter(spy)
    yield spy.shown
    qapp.removeEventFilter(spy)


@pytest.mark.parametrize(
    ("command", "service", "name"),
    [
        ("settings.plugins", "plugins_dialog", "PluginsDialog"),
        ("settings.snippets", "snippets_dialog", "SnippetsDialog"),
    ],
)
def test_a_safe_mode_dialog_opens_only_itself(gui, shown, command, service, name) -> None:
    gui.ctx.services["safe_mode"] = gui.theme.safe_mode = True
    gui.ctx.run_command(command)
    dialog = gui.ctx.services[service]
    try:
        assert dialog.safe_banner.isVisible()
        assert shown == [f"{name}({name!r})"]
    finally:
        dialog.reject()


def test_switching_modes_with_a_result_keeps_the_main_window_active(gui, qapp, shown) -> None:
    """切換模式時，直方圖在同一輪事件迴圈裡換兩次圖：第一張還沒輪到顯示就被換掉。"""
    give_result(gui)
    gui.ctx.run_command("ui.mode.beginner")
    qapp.processEvents()
    gui.window.activateWindow()
    gui.ctx.run_command("ui.mode.research")
    qapp.processEvents()
    assert shown == []
    assert gui.window.isActiveWindow()


def test_typing_quickly_in_the_gate_search_opens_no_window(gui, qapp, shown) -> None:
    """兩個按鍵落在同一輪事件迴圈，分組標題還沒輪到顯示就被換掉。"""
    search = gui.window.docking.docks["gates.palette"].widget().search
    QTest.keyClicks(search, "rx")
    qapp.processEvents()
    assert search.text() == "rx"
    assert shown == []


def test_a_plugin_adding_two_gates_opens_no_window(gui, qapp, paths, shown) -> None:
    """每登記一個閘，閘清單就整個重建一次：第一次排好的方塊還沒輪到顯示就被換掉。"""
    write_plugin(
        paths.user_plugins_dir / "two",
        "two",
        "from dataclasses import replace\n"
        "from qcs.core.gates import GATES\n"
        "def register(api):\n"
        "    for name in ('two.a', 'two.b'):\n"
        "        api.gates.register(replace(GATES.get('h'), id=name))\n",
    )
    gui.ctx.plugins.discover()
    try:
        gui.ctx.plugins.enable("two")
        qapp.processEvents()
        assert GATES.get("two.a") and GATES.get("two.b")
        assert shown == []
    finally:
        GATES.unregister_owner("two")
