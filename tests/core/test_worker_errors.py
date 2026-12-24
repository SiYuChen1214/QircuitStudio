"""工作行程裡出錯或當掉：主程式不受影響，原因要說得和在主程式裡出錯時一樣清楚。
反過來，主程式當掉時，工作行程也不能留在背景。"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import psutil
import pytest

from qcs.app.errors import explain
from qcs.core.sim.worker import WorkerError, WorkerProcess


class NeedsTwoArguments(Exception):
    """拆開後裝不回去的例外：建構子要兩個參數，pickle 只記得一個。"""

    def __init__(self, first: str, second: str) -> None:
        super().__init__(f"{first} {second}")


def fail(kind: str) -> None:
    if kind == "two":
        raise NeedsTwoArguments("說明", "還在")
    raise ValueError("t2 不能超過 2 × t1")


@pytest.fixture
def worker() -> Iterator[WorkerProcess]:
    process = WorkerProcess(warm=False)
    yield process
    process.stop()


def test_errors_are_explained_as_if_they_happened_here(worker) -> None:
    with pytest.raises(WorkerError, match="ValueError: t2 不能超過 2 × t1") as caught:
        worker.run_blocking(f"{__name__}:fail", ("value",))
    assert isinstance(caught.value.original, ValueError)
    here, there = explain(ValueError("t2 不能超過 2 × t1")), explain(caught.value)
    assert (there.title_key, there.message) == (here.title_key, here.message)
    assert "in fail" in there.detail  # 技術細節仍有背景行程的呼叫堆疊


def test_errors_that_cannot_be_sent_back_are_still_reported(worker) -> None:
    """送不回來的例外如果直接放進佇列，主程式會永遠等不到答案。"""
    with pytest.raises(WorkerError, match="NeedsTwoArguments: 說明 還在") as caught:
        worker.run_blocking(f"{__name__}:fail", ("two",))
    assert caught.value.original is None
    assert worker.run_blocking("operator:add", (1, 1)) == 2


def test_a_crash_is_not_reported_as_running_out_of_memory(worker) -> None:
    """有些對稱的電路會讓 Aer 的 MPS 直接當掉。說成記憶體不足，使用者會往錯的方向找。"""
    with pytest.raises(WorkerError) as caught:
        worker.run_blocking("faulthandler:_read_null", ())  # 讀取位址 0，和 Aer 當掉時一樣
    assert explain(caught.value).title_key == "error.worker.title"
    assert worker.run_blocking("operator:add", (1, 1)) == 2  # 下一次會自動重新開


def test_stopping_the_process_from_another_thread_ends_the_wait_cleanly(worker) -> None:
    """關閉「比較」「掃描」面板時，會從介面執行緒結束正在算的行程。"""
    worker.start()  # 先開好，倒數才不會在行程開到一半時就結束它
    threading.Timer(0.5, worker.stop).start()
    with pytest.raises(WorkerError):
        worker.run_blocking("time:sleep", (60,))


# 代替主程式：開一個工作行程、交代一件事，然後等著被強制結束
APP = """
import sys, time
from qcs.core.sim.worker import WorkerProcess

WorkerProcess(warm=False).run_blocking(sys.argv[1], (sys.argv[2], int(sys.argv[3])))
time.sleep(60)
"""


def report_and_sleep(path: str, seconds: int) -> None:
    Path(path).write_text(str(os.getpid()), encoding="ascii")
    time.sleep(seconds)


def wait_for(condition: Callable[[], object], seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


def has_ended(process: psutil.Process) -> bool:
    try:
        return process.status() == psutil.STATUS_ZOMBIE  # Linux：已經結束，只是還沒有人收
    except psutil.NoSuchProcess:
        return True


@pytest.mark.parametrize("seconds", [0, 60], ids=["idle", "computing"])
def test_the_worker_does_not_outlive_a_killed_app(tmp_path, seconds) -> None:
    """正常關閉時會收掉工作行程，當掉或被工作管理員結束時沒有人收，每一個都一直佔著記憶體。"""
    note = tmp_path / "pid"
    app = subprocess.Popen(
        [sys.executable, "-c", APP, f"{__name__}:report_and_sleep", str(note), str(seconds)],
        cwd=Path(__file__).resolve().parents[2],
    )
    try:
        assert wait_for(lambda: note.exists() and note.read_text(encoding="ascii"), 60)
    finally:
        app.kill()
        app.wait()
    worker = psutil.Process(int(note.read_text(encoding="ascii")))
    try:
        assert wait_for(lambda: has_ended(worker), 10)
    finally:
        if not has_ended(worker):
            worker.kill()
