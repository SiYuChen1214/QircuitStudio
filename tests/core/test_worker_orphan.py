"""主程式被強制結束或當掉時，工作行程要跟著結束，不可以留在背景占記憶體。

另開一個「主程式」（_worker_host.py）與它的工作行程，強制結束主程式，再看其他行程有沒有在期限內消失。
不標 slow：每項只要一兩秒，而且 CI（Windows）只跑 not slow 的測試。
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from qcs.core.sim import orphan
from qcs.core.sim.worker import WorkerProcess

ROOT = Path(__file__).resolve().parents[2]
DEADLINE = 5.0  # 秒：主程式消失後，最晚要在這之內全部結束


def survivors(family: list[psutil.Process], timeout: float) -> list[psutil.Process]:
    """等 family 全部結束；傳回期限到了還在的行程。"""

    def running(proc: psutil.Process) -> bool:
        try:
            # 有些容器的 1 號行程不回收殭屍行程；那已經結束了，不算還在
            return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False

    give_up = time.monotonic() + timeout
    while (left := [p for p in family if running(p)]) and time.monotonic() < give_up:
        time.sleep(0.02)
    return left


@contextmanager
def main_program(state: str, folder: Path) -> Iterator[list[psutil.Process]]:
    """開一個主程式並等它停在 state。得到［主程式, 它開出來的所有行程…］，離開時全部清掉。"""
    marker, log = folder / "computing", folder / "stderr.txt"
    with log.open("w", encoding="utf-8") as stderr:
        popen = subprocess.Popen(
            [sys.executable, "-m", "tests.core._worker_host", state, str(marker)],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
        )
    family: list[psutil.Process] = []

    def started() -> list[Path]:
        return list(folder.glob("computing-*"))  # 每個工作行程開始計算時各留一個標記

    try:
        line = popen.stdout.readline()
        assert line, log.read_text(encoding="utf-8")
        pids = json.loads(line)
        main = psutil.Process(pids["main"])  # Windows 的 venv 會多包一層，不一定是 popen.pid
        # Linux 上除了工作行程，還有 multiprocessing 的資源追蹤行程，也不能留下
        family = [main, *main.children(recursive=True)]
        assert set(pids["workers"]) <= {p.pid for p in family}
        while state.startswith("computing") and len(started()) < len(pids["workers"]):
            assert popen.poll() is None, log.read_text(encoding="utf-8")
            time.sleep(0.02)
        time.sleep(0.1)  # 標記之後才進入原生程式碼
        yield family
    finally:
        popen.kill()
        for proc in survivors(family, 0):
            with suppress(psutil.NoSuchProcess):  # 剛好自己先結束了；其他的還是要清
                proc.kill()
        popen.wait(DEADLINE)
        popen.stdout.close()
        survivors(family, DEADLINE)


@pytest.mark.parametrize("state", ["starting", "idle"])
def test_worker_exits_when_the_main_program_is_killed(tmp_path: Path, state: str) -> None:
    with main_program(state, tmp_path) as family:
        family[0].kill()
        assert not survivors(family, DEADLINE)


def test_worker_exits_even_while_computing_with_the_gil_held(tmp_path: Path) -> None:
    """Aer 計算時握著 GIL，工作行程裡的 Python 執行緒都跑不動，只能靠作業系統結束它。

    主程式同時開了兩個，兩個都要結束：Windows 對「放第二個行程進同一個 Job Object」另有條件。
    """
    with main_program("computing", tmp_path) as family:
        family[0].kill()
        assert not survivors(family, DEADLINE)


def test_worker_exits_after_the_current_job_without_help_from_the_os(tmp_path: Path) -> None:
    """作業系統的機制失效時的底線：算完手上這件就結束，不能卡在「結果沒有人收」。"""
    with main_program("computing-alone", tmp_path) as family:
        family[0].kill()
        assert not survivors(family, 2 + DEADLINE)  # 這件工作要算 2 秒


def test_worker_outlives_the_thread_that_started_it() -> None:
    """面板在 QThread 裡開行程，算完執行緒就結束了，行程要留給下一次用。

    Linux 的 PR_SET_PDEATHSIG 看的是「開行程的執行緒」，直接用會在這時誤殺行程。
    """
    worker = WorkerProcess(warm=False)
    pids: list[int] = []

    def job() -> None:
        pids.append(worker.run_blocking("os:getpid", ()))

    try:
        for _ in range(2):
            thread = threading.Thread(target=job)
            thread.start()
            thread.join()
            time.sleep(0.2)
        assert pids[0] == pids[1]
    finally:
        worker.stop()


def test_a_failing_job_object_is_logged_and_does_not_stop_the_computation(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Windows 的 Job Object 建不起來時，只是少一層保護，不能讓使用者連計算都不能做。"""

    def denied() -> None:
        raise OSError("存取被拒")

    monkeypatch.setattr(orphan, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(orphan, "_job_object", denied)
    orphan.bind_to_this_process(SimpleNamespace(sentinel=0))
    assert "Job Object" in caplog.text
    assert "存取被拒" in caplog.text
