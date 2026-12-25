"""按下執行後，視窗要保持回應，按取消要立刻停。

Aer 計算時一直握著 Python 的全域鎖，在執行緒裡算一樣會讓介面停住，所以算得久的要放到工作行程。
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from itertools import pairwise

import pytest

from qcs.app.experiment import apply_experiment
from qcs.core.gates import GATES, GateSpec
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.sim import SimCancelled, SimRequest, run_simulation
from qcs.core.sim.backends import MPS_BACKEND
from qcs.gui.jobs import runner
from tests.reference.test_mps_truncation import random_gates, request_for

NOISY = Experiment(("Z",), 4096, 42, NoiseProfile(True, 0.01, 0.05, 0.03))
MPS = replace(NOISY, backend=MPS_BACKEND)
RUN = "qcs.core.sim.service:run_simulation"


def load(ctx, circuit: CircuitModel, experiment: Experiment = NOISY) -> SimRequest:
    """把電路與實驗設定放進程式，並回傳按下執行時應該送出的請求。"""
    ctx.document.load(circuit.snapshot())
    apply_experiment(ctx.settings, experiment)
    ctx.settings.set("sim.backend", experiment.backend)
    return SimRequest(circuit.snapshot(), experiment, ctx.document.revision)


def random_circuit(qubits: int, layers: int) -> CircuitModel:
    request = request_for(qubits, random_gates(qubits, layers, seed=1), noise=True)
    return CircuitModel.from_snapshot(request.circuit)


def finish(ctx, qtbot) -> float:
    """等執行結束，回傳這段期間介面執行緒最久有多久沒有反應（秒）。"""
    ticks = [time.perf_counter()]

    def finished() -> bool:
        ticks.append(time.perf_counter())
        return not ctx.results.running

    qtbot.waitUntil(finished, timeout=120000)
    return max(later - earlier for earlier, later in pairwise(ticks))


def test_the_window_keeps_responding_while_a_circuit_is_sampled(ctx, jobs, qtbot) -> None:
    """12 個位元、開雜訊：4 核心實測，在執行緒裡算時介面停住 2 秒。"""
    request = load(ctx, random_circuit(12, 5))
    assert jobs.run_experiment()
    pause = finish(ctx, qtbot)
    result = ctx.results.result
    assert pause < result.elapsed / 4  # 用比例：機器慢的時候兩邊一起變慢
    assert result.bases["Z"].noisy_counts == run_simulation(request).bases["Z"].noisy_counts


def test_cancel_stops_a_run_in_the_middle_of_sampling(ctx, jobs, qtbot) -> None:
    """14 個位元、開雜訊的取樣要算半分鐘，中途按取消不能等它算完。取消之後還要能再執行。"""
    load(ctx, random_circuit(14, 20))
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: ctx.results.progress_stage == "noisy.Z", timeout=60000)
    sampling = time.perf_counter()
    qtbot.wait(500)  # 確定已經進到 Aer 裡。介面停住的話，連這半秒都要等它算完
    jobs.cancel()
    finish(ctx, qtbot)
    assert time.perf_counter() - sampling < 5
    assert ctx.results.result is None and ctx.results.message_key == "status.run_cancelled"

    load(ctx, random_circuit(4, 1), MPS)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert sum(ctx.results.result.bases["Z"].noisy_counts.values()) == NOISY.shots


@pytest.mark.parametrize(
    ("circuit", "experiment"),
    [((10, 5), NOISY), ((4, 1), MPS), ((4, 1), replace(NOISY, shots=200_000))],
    ids=["large", "mps", "shots"],
)
def test_runs_that_would_freeze_the_window_go_to_the_process(
    ctx, jobs, fake, qtbot, circuit, experiment
) -> None:
    request = load(ctx, random_circuit(*circuit), experiment)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert jobs.worker.calls == [(RUN, (request,))]
    assert ctx.results.result.bases["Z"].noisy_counts
    assert jobs.checker is None  # 沒有截斷就不必檢查


def test_small_circuits_need_no_process(ctx, jobs, fake, qtbot) -> None:
    """開行程要 1～3 秒、多佔 0.1～0.3 GB 記憶體，作業大小的電路不需要。"""
    load(ctx, random_circuit(4, 2))
    jobs._start_state_job()
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert ctx.results.result.bases["Z"].noisy_counts
    assert jobs.worker is None and jobs.checker is None


def test_plugin_gates_are_sampled_where_the_plugin_is_loaded(ctx, jobs, fake, qtbot) -> None:
    """工作行程沒有載入外掛，不認得它的閘。再久也只能留在執行緒。"""
    GATES.register(GateSpec("dcx", "DCX", "two", 2, "DCXGate", owner="plugin"))
    try:
        model = random_circuit(10, 5)
        model.operations.append(model.new_operation("dcx", (0, 1)))
        load(ctx, model)
        assert jobs.run_experiment()
        finish(ctx, qtbot)
    finally:
        GATES.unregister_owner("plugin")
    assert ctx.results.result.bases["Z"].noisy_counts
    assert jobs.worker is None


def test_process_is_ready_before_the_first_run(ctx, jobs, fake) -> None:
    """等按下執行才開行程，第一次就要多等 1～3 秒。"""
    load(ctx, random_circuit(10, 5))
    jobs._start_state_job()  # 電路編輯停下來之後
    assert jobs.worker.starts == 1


def test_changing_the_experiment_gets_the_process_ready(ctx, jobs, fake, qtbot) -> None:
    load(ctx, random_circuit(4, 1))
    jobs._timer.stop()  # 只看設定，不要讓剛載入的電路觸發
    qtbot.wait(20)
    assert jobs.worker is None
    ctx.settings.set("sim.shots", 200_000)
    qtbot.waitUntil(lambda: jobs.worker is not None and jobs.worker.starts == 1)


def test_settings_applied_together_are_judged_together(ctx, jobs, fake, qtbot) -> None:
    """開檔案時設定一項一項套用。還沒關掉雜訊的那一刻很久，全部套用完其實很快，不該開行程。"""
    load(ctx, random_circuit(14, 1), replace(NOISY, noise=NoiseProfile(False)))
    qtbot.wait(20)
    assert jobs.worker is None


def test_a_process_in_use_is_left_alone(ctx, jobs, fake, qtbot, monkeypatch) -> None:
    """執行中改電路，不能從介面執行緒動那個行程：它可能正好因為取消而要結束。"""
    release = threading.Event()

    def simulate(request, **kwargs):
        jobs.worker.alive = False  # 取消到一半
        assert release.wait(30)
        return run_simulation(request, **kwargs)

    monkeypatch.setattr(runner, "run_simulation", simulate)
    load(ctx, random_circuit(4, 1), MPS)
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: bool(jobs.worker.calls))
    starts = jobs.worker.starts
    jobs._start_state_job()
    ctx.settings.set("sim.shots", 100)
    qtbot.wait(20)
    assert jobs.worker.starts == starts
    release.set()
    finish(ctx, qtbot)


def test_cancel_gets_a_fresh_process_ready(ctx, jobs, fake, qtbot, monkeypatch) -> None:
    """取消就是結束行程。馬上補開一個，下次執行不必再等。"""

    def until_cancelled(_request, *, progress, cancelled):
        while not cancelled():
            time.sleep(0.01)
        raise SimCancelled

    monkeypatch.setattr(runner, "run_simulation", until_cancelled)
    load(ctx, random_circuit(4, 1), MPS)
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: bool(jobs.worker.calls))
    jobs.cancel()
    finish(ctx, qtbot)
    assert ctx.results.message_key == "status.run_cancelled"
    # 補開在 finished 訊號的處理裡做，比 running 變 False 晚一步
    qtbot.waitUntil(lambda: jobs.worker.starts == 2)
    assert jobs.worker.alive


def test_running_again_right_after_a_run_is_never_ignored(ctx, jobs, fake, qtbot, monkeypatch):
    """結果先送到介面，執行緒過一下子才真的結束。這段時間按執行，不能沒有反應。"""
    original = runner.SimJob.run

    def slow_to_end(job) -> None:
        original(job)
        time.sleep(0.05)

    monkeypatch.setattr(runner.SimJob, "run", slow_to_end)
    load(ctx, random_circuit(2, 1), replace(NOISY, shots=10))
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    first = ctx.results.result
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert ctx.results.result is not first


def test_closing_the_window_stops_every_process(ctx, jobs, fake, qtbot) -> None:
    load(ctx, random_circuit(14, 1), replace(MPS, shots=10))
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert jobs.worker.alive and jobs.checker.alive
    jobs.shutdown()
    assert not jobs.worker.alive and not jobs.checker.alive


def test_run_falls_back_to_the_thread_when_no_process_can_start(
    ctx, jobs, fake, qtbot, monkeypatch
) -> None:
    def broken(_self) -> None:
        raise OSError("開不了行程")

    monkeypatch.setattr(fake, "start", broken)
    load(ctx, random_circuit(14, 1), replace(MPS, shots=10))
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert sum(ctx.results.result.bases["Z"].noisy_counts.values()) == 10
