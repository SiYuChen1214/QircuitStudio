"""工作行程的 OpenBLAS 只用 1 個執行緒。使用者自己設的數字照用，主程式的環境變數不變。

都開真的行程，但不必載入 Qiskit 的每個只要約 0.2 秒，所以沒有標成 slow，Windows 的 CI 才跑得到。
"""

from __future__ import annotations

import os
import runpy
import sys
import threading
import time
from collections.abc import Callable, Iterator
from multiprocessing.context import SpawnProcess
from pathlib import Path
from unittest import mock

import pytest

from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from qcs.core.sim import SimRequest
from qcs.core.sim.compare import CompareEntry, run_comparison
from qcs.core.sim.worker import WorkerProcess
from qcs.gui import restart

MAIN = Path(__file__).resolve().parents[2] / "main.py"
THREADS = "OPENBLAS_NUM_THREADS"


@pytest.fixture(autouse=True)
def nothing_set_yet() -> Iterator[None]:
    """從使用者什麼都沒設開始（測試行程自己設過，見 tests/conftest.py）。main.py 寫的，測完一起還原。"""
    with mock.patch.dict(os.environ):
        for name in (THREADS, "QCS_OPENBLAS_DEFAULT"):
            os.environ.pop(name, None)
        yield


def start_app() -> None:
    """main.py 在開視窗之前做的設定。"""
    runpy.run_path(str(MAIN), run_name="app")


def threads_in_worker() -> str | None:
    worker = WorkerProcess(warm=False)
    try:
        return worker.run_blocking("os:getenv", (THREADS,))
    finally:
        worker.stop()


# ── 用幾個 ──────────────────────────────────────────────────────────────
def test_the_default_of_the_app_becomes_one_in_a_worker() -> None:
    start_app()
    assert os.environ[THREADS] == "4"
    assert threads_in_worker() == "1"


def test_a_worker_uses_one_thread_when_nobody_set_a_number() -> None:
    assert threads_in_worker() == "1"


@pytest.mark.parametrize("threads", ["4", "3"])  # 4 剛好和主程式的預設值一樣，也要分得出來
def test_a_number_set_by_the_user_is_kept(threads) -> None:
    os.environ[THREADS] = threads
    start_app()
    assert threads_in_worker() == threads


def test_a_worker_can_keep_the_number_of_the_app() -> None:
    start_app()
    worker = WorkerProcess(warm=False, keep_blas_threads=True)
    try:
        assert worker.run_blocking("os:getenv", (THREADS,)) == "4"
    finally:
        worker.stop()


def test_a_restarted_app_still_knows_the_number_is_only_a_default(tmp_path, monkeypatch) -> None:
    """「重新啟動」開的新行程會繼承環境變數，一開始就看到 4，但那是上一個行程設的，不是使用者。"""
    start_app()
    seen = tmp_path / "seen.txt"
    code = (
        f"import {__name__} as t; t.start_app(); "
        f"t.Path({str(seen)!r}).write_text(t.threads_in_worker())"
    )
    monkeypatch.setattr(
        restart, "launch_command", lambda: ([sys.executable, "-c", code], MAIN.parent)
    )
    assert restart.spawn_new_instance()
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and not (seen.exists() and seen.read_text()):
        time.sleep(0.05)
    assert seen.read_text() == "1"


# ── 主程式的環境變數 ────────────────────────────────────────────────────
@pytest.mark.parametrize("by_user", [None, "3"])
@pytest.mark.parametrize("app", [True, False])
def test_the_environment_is_restored_after_starting_a_worker(by_user, app) -> None:
    if by_user is not None:
        os.environ[THREADS] = by_user
    if app:
        start_app()
    before = dict(os.environ)
    threads_in_worker()
    assert dict(os.environ) == before


def test_the_environment_is_restored_when_a_worker_cannot_start(monkeypatch) -> None:
    def broken(_process) -> None:
        raise OSError("no")

    monkeypatch.setattr(SpawnProcess, "start", broken)
    start_app()
    before = dict(os.environ)
    with pytest.raises(OSError, match="no"):
        WorkerProcess(warm=False).start()
    assert dict(os.environ) == before


@pytest.fixture
def two_starting(monkeypatch) -> Iterator[tuple[list[WorkerProcess], Callable[[], None]]]:
    """兩個執行緒同時各開一個行程：第一個停在開到一半，第二個正要開。呼叫 finish 才放行，並等兩個都開好。"""
    original = SpawnProcess.start
    go = threading.Event()
    delays = iter((0.0, 0.3))

    def held(process) -> None:
        delay = next(delays)
        go.wait()
        time.sleep(delay)  # 讓第一個先還原。沒有排隊的話，第二個就一定會看到還原後的值
        original(process)

    monkeypatch.setattr(SpawnProcess, "start", held)
    start_app()
    workers = [WorkerProcess(warm=False) for _ in range(2)]
    threads = [threading.Thread(target=worker.start) for worker in workers]
    for thread in threads:
        thread.start()
        time.sleep(0.1)

    def finish() -> None:
        go.set()
        for thread in threads:
            thread.join()

    yield workers, finish
    finish()
    for worker in workers:
        worker.stop()


def test_two_workers_starting_together_do_not_mix_up_the_environment(two_starting) -> None:
    """面板在介面執行緒開行程時，背景工作可能正好也在開。後開的如果把前一個暫時設的 1 當成原來的值
    還原，主程式就一直是 1；自己的行程則會拿到已經還原的 4。"""
    workers, finish = two_starting
    finish()
    assert [worker.run_blocking("os:getenv", (THREADS,)) for worker in workers] == ["1", "1"]
    assert os.environ[THREADS] == "4"


def test_a_worker_waiting_for_its_turn_can_be_stopped(two_starting) -> None:
    """關閉視窗會結束每個面板的行程，其中一個可能還在等別的行程開好。"""
    workers, _finish = two_starting
    workers[1].stop()
    assert not workers[1].alive


# ── 數字 ────────────────────────────────────────────────────────────────
def test_counts_are_the_same_as_in_a_process_with_more_threads() -> None:
    """比較（每一列都是一次完整的取樣）在工作行程算，和在這個行程算，計數一個都不能差。

    Windows 版的 Aer 帶多執行緒的 OpenBLAS，Linux 版是單執行緒的，所以兩個平台都要跑。"""
    model = CircuitModel(num_qubits=8)
    for q in range(8):
        model.operations.append(model.new_operation("ry", (q,), (repr(0.3 + 0.2 * q),)))
    for q in range(7):
        model.operations.append(model.new_operation("cx", (q, q + 1)))
        model.operations.append(model.new_operation("rx", (q + 1,), (repr(1.1 - 0.1 * q),)))
    request = SimRequest(model.snapshot(), Experiment(("Z", "X"), 4096, 42, NoiseProfile()))
    entries = [CompareEntry("noise", NoiseProfile())]
    # 這個行程用 2 個（tests/conftest.py）。這裡才第一次載入的 BLAS 也要是 2 個，不要跟著 main.py 用 4 個
    os.environ[THREADS] = os.environ["QCS_OPENBLAS_DEFAULT"] = "2"
    worker = WorkerProcess(warm=False)
    try:
        assert worker.run_blocking("os:getenv", (THREADS,)) == "1"
        there = worker.run_blocking("qcs.core.sim.compare:run_comparison", (request, entries))
    finally:
        worker.stop()
    here = run_comparison(request, entries)
    assert [row.counts for row in there.rows] == [row.counts for row in here.rows]
