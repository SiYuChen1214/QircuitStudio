"""只允許開一個：同一個 data\\ 第二次啟動時，叫醒已經開著的視窗，自己不開新視窗。"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMainWindow

from qcs.gui.single_instance import LOCK_NAME, SingleInstance, bring_to_front, server_name

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def first(tmp_path, qapp):
    instance = SingleInstance(tmp_path / "data")
    yield instance
    instance.release()


def _notify_from_another_process(data: Path) -> subprocess.Popen:
    """另一個行程：拿不到鎖就通知開著的那個；拿到鎖（保護失效）結束代碼 2、送不到 1、送到 0。"""
    script = textwrap.dedent(
        f"""
        import sys
        sys.path.insert(0, {str(ROOT)!r})
        from pathlib import Path
        from PySide6.QtCore import QCoreApplication
        from qcs.gui.single_instance import SingleInstance
        app = QCoreApplication([])
        second = SingleInstance(Path({str(data)!r}))
        if second.acquire():
            sys.exit(2)
        sys.exit(0 if second.notify_running() else 1)
        """
    )
    return subprocess.Popen([sys.executable, "-c", script])


def _finish(proc: subprocess.Popen, qtbot) -> int:
    try:
        qtbot.waitUntil(lambda: proc.poll() is not None, timeout=60000)
    finally:
        if proc.poll() is None:
            proc.kill()
    return proc.returncode


def test_a_second_instance_cannot_take_the_lock_and_wakes_the_first(first, qtbot) -> None:
    woken: list[int] = []
    assert first.acquire()
    assert first.listen(lambda: woken.append(1))
    assert not SingleInstance(first.data_dir).acquire()  # 同一個行程裡也拿不到
    assert _finish(_notify_from_another_process(first.data_dir), qtbot) == 0
    qtbot.waitUntil(lambda: woken == [1], timeout=3000)


def test_the_message_arrives_even_if_the_first_is_still_busy_starting(first, qtbot) -> None:
    """先開的那個還在載入、暫時沒處理事件（這裡用 sleep 模擬）：通知要等到它有空，不能丟掉。"""
    import time

    woken: list[int] = []
    assert first.acquire()
    assert first.listen(lambda: woken.append(1))
    proc = _notify_from_another_process(first.data_dir)
    time.sleep(4)  # 卡住事件迴圈：這段時間另一個行程已經連上、在等對方讀
    assert _finish(proc, qtbot) == 0
    qtbot.waitUntil(lambda: woken == [1], timeout=3000)


def test_the_lock_is_free_again_after_the_first_closes(first) -> None:
    assert first.acquire()
    first.release()
    again = SingleInstance(first.data_dir)
    assert again.acquire()
    again.release()


def test_a_lock_left_by_a_crash_does_not_block_the_next_start(tmp_path, qapp) -> None:
    """當掉（沒解鎖就結束）留下的鎖：依行程編號判斷已失效，下次照樣拿得到。"""
    data = tmp_path / "data"
    crash = textwrap.dedent(
        f"""
        import os, sys
        sys.path.insert(0, {str(ROOT)!r})
        from pathlib import Path
        from PySide6.QtCore import QCoreApplication
        from qcs.gui.single_instance import SingleInstance
        app = QCoreApplication([])
        held = SingleInstance(Path({str(data)!r}))  # 要留著參照，否則物件被回收時會自動解鎖
        assert held.acquire()
        os._exit(3)
        """
    )
    done = subprocess.run([sys.executable, "-c", crash], timeout=60)
    assert done.returncode == 3
    assert (data / LOCK_NAME).exists()  # 鎖檔還在
    instance = SingleInstance(data)
    assert instance.acquire()
    instance.release()


def test_each_data_folder_has_its_own_name(tmp_path) -> None:
    a, b = tmp_path / "a" / "data", tmp_path / "b" / "data"
    assert server_name(a) != server_name(b)
    assert server_name(a) == server_name(Path(str(a).upper()))  # Windows 路徑不分大小寫


def test_bring_to_front_restores_a_minimized_window_but_keeps_it_maximized(qtbot) -> None:
    window = QMainWindow()
    qtbot.addWidget(window)
    window.setWindowState(Qt.WindowState.WindowMaximized | Qt.WindowState.WindowMinimized)
    bring_to_front(window)
    state = window.windowState()
    assert not state & Qt.WindowState.WindowMinimized
    assert state & Qt.WindowState.WindowMaximized
    assert window.isVisible()


def test_starting_the_program_again_exits_without_opening_a_window(tmp_path, first, qtbot) -> None:
    """真的跑一次 run()（另一個行程）：已經開著一個時，它要很快結束（代碼 0），並叫醒開著的那個。
    保護失效的話，第二個會開出完整的視窗、一直不結束，這個測試就會逾時失敗。"""
    program = tmp_path
    woken: list[int] = []
    assert first.acquire()
    assert first.listen(lambda: woken.append(1))
    script = textwrap.dedent(
        f"""
        import sys
        sys.path.insert(0, {str(ROOT)!r})
        from pathlib import Path
        import qcs.app.paths as paths
        import qcs.gui.app as app
        import qcs.gui.early as early
        # resolve_paths 現在由啟動的前半段（early.py）呼叫
        early.resolve_paths = lambda: paths.resolve_paths(program=Path({str(program)!r}))
        sys.exit(app.run(["qcs"]))
        """
    )
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    proc = subprocess.Popen([sys.executable, "-c", script], env=env)
    try:
        qtbot.waitUntil(lambda: proc.poll() is not None, timeout=60000)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 0
    qtbot.waitUntil(lambda: woken == [1], timeout=3000)
