"""分頁溢出監看：Python 端物件被回收後，事件回呼拿到的是沒有屬性的空殼，
切換主題（觸發大量重新排版）就會丟 AttributeError。曾經按「淺色／深色」就當掉。"""

from __future__ import annotations

import gc

import pytest

from qcs.gui.docking.host import TabOverflowWatcher

pytestmark = pytest.mark.gui


def _watchers(gui) -> list[TabOverflowWatcher]:
    return gui.window.findChildren(TabOverflowWatcher)


def test_every_watcher_keeps_its_python_state_after_garbage_collection(gui) -> None:
    gc.collect()
    watchers = _watchers(gui)
    assert watchers
    for w in watchers:  # 被回收的物件再被找出來時，是沒有屬性的新包裝
        assert hasattr(w, "_bar"), "監看物件的 Python 端被回收了：主機必須保留參照"


def test_toggling_theme_keeps_watchers_alive_and_raises_nothing(gui, qtbot) -> None:
    for _ in range(3):
        assert gui.ctx.run_command("view.toggle_theme")
        qtbot.wait(150)
        gc.collect()
    assert all(hasattr(w, "_bar") for w in _watchers(gui))
