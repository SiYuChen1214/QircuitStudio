"""常駐工作行程：結果和執行緒一致；取消立即生效。需要啟動子行程，所以標成 slow。"""

from __future__ import annotations

import sys
import threading
import time

import pytest

from qcs.core.model import homework_experiment
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.sim.service import SimCancelled
from qcs.core.sim.worker import WorkerError, WorkerProcess
from qcs.core.templates import TEMPLATES

pytestmark = pytest.mark.slow


def test_cancel_kills_the_process_immediately_and_worker_restarts() -> None:
    worker = WorkerProcess(warm=False)
    flag = threading.Event()
    threading.Timer(1.0, flag.set).start()
    started = time.perf_counter()
    with pytest.raises(SimCancelled):
        worker.run_blocking("time:sleep", (60,), cancelled=flag.is_set)
    assert time.perf_counter() - started < 10  # 睡 60 秒的工作，取消後立刻結束
    assert not worker.alive
    # 取消後可以再提交工作（行程會自動重新開）
    assert worker.run_blocking("operator:add", (2, 3)) == 5
    worker.stop()


def test_errors_in_worker_are_reported_not_fatal() -> None:
    worker = WorkerProcess(warm=False)
    with pytest.raises(WorkerError, match="ZeroDivisionError"):
        worker.run_blocking("operator:truediv", (1, 0))
    assert worker.run_blocking("operator:add", (1, 1)) == 2  # 行程還活著
    worker.stop()


def test_simulation_in_process_matches_in_thread_exactly() -> None:
    snapshot = TEMPLATES.get("bell.phi_plus").build().snapshot()
    request = SimRequest(snapshot, homework_experiment(), revision=7)
    worker = WorkerProcess(warm=True)
    seen: list[float] = []
    remote = worker.run_blocking(
        "qcs.core.sim.service:run_simulation", (request,), progress=lambda f, _m: seen.append(f)
    )
    worker.stop()
    local = run_simulation(request)
    assert remote.revision == 7
    for basis in ("Z", "X"):
        assert remote.bases[basis].ideal_counts == local.bases[basis].ideal_counts
        assert remote.bases[basis].noisy_counts == local.bases[basis].noisy_counts
    assert remote.fidelity == pytest.approx(local.fidelity, abs=1e-12)
    # 執行紀錄的內容也要跟著結果回來；掉了的話，畫面上的紀錄會無聲無息地消失
    assert remote.experiment == request.experiment and remote.versions == local.versions != {}
    assert seen


def modules_loaded_by_a_run() -> set[str]:
    before = set(sys.modules)
    snapshot = TEMPLATES.get("teleport").build().snapshot()
    run_simulation(SimRequest(snapshot, homework_experiment()))
    return set(sys.modules) - before


def test_a_ready_process_has_nothing_left_to_load() -> None:
    """Qiskit 有一千多個模組到第一次轉譯時才載入，約 1 秒。沒有先載完，第一次執行會比在主程式裡慢。"""
    worker = WorkerProcess(warm=True)
    try:
        assert worker.run_blocking(f"{__name__}:modules_loaded_by_a_run", ()) == set()
    finally:
        worker.stop()
