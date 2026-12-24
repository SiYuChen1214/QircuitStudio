"""工作行程裡出錯或當掉：主程式不受影響，原因要說得和在主程式裡出錯時一樣清楚。"""

from __future__ import annotations

import threading
from collections.abc import Iterator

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
