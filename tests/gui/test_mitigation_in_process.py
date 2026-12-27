"""緩解讀取錯誤時視窗要保持回應，也不能和下一次執行互相影響。

校正用的 Aer、還原分布用的 nnls，計算時都一直握著 Python 的全域鎖，算得久的要放到工作行程。
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import replace
from itertools import pairwise

import numpy as np
import pytest

from qcs.core.mitigation import MitigationError, MitigationOutcome, mitigate_result
from qcs.core.model.circuit import CircuitModel
from qcs.core.sim import SimCancelled
from qcs.core.sim.worker import WorkerError, WorkerProcess, _portable, _resolve
from qcs.gui.jobs import runner
from tests.gui.test_run_in_process import NOISY, finish, load, random_circuit

MITIGATE = "qcs.core.mitigation.service:mitigate_result"
# 不同的 OpenBLAS 核心程式實測最多差 5e-16，用錯種子或電路則差 1e-4 以上
TOLERANCE = 1e-12


def ghz(qubits: int) -> CircuitModel:
    model = CircuitModel(num_qubits=qubits)
    model.operations.append(model.new_operation("h", (0,)))
    for q in range(qubits - 1):
        model.operations.append(model.new_operation("cx", (q, q + 1)))
    return model


def mitigated(ctx) -> bool:
    return ctx.results.current_mitigation() is not None


def numbers(outcome: MitigationOutcome) -> dict[tuple[str, str, str], float]:
    """每個基底的所有數字，攤平成一層。計數是機率 × shots，除回去才能用同一個容許誤差。"""
    flat: dict[tuple[str, str, str], float] = {}
    for basis, values in outcome.bases.items():
        for name, value in vars(values).items():
            items = value if isinstance(value, dict) else {"": value}
            scale = outcome.shots if name == "counts" else 1
            flat |= {(basis, name, state): number / scale for state, number in items.items()}
    return flat


def same(a: MitigationOutcome, b: MitigationOutcome) -> bool:
    """校正矩陣由計數算出，要完全相同。其他數字最多差 TOLERANCE：每個行程載入 OpenBLAS 時
    各自挑選核心程式，挑得不同，最後幾位就不同。有些數字接近 0，所以看絕對誤差。"""
    matrices = zip(a.calibration.matrices, b.calibration.matrices, strict=True)
    exact = a.shots == b.shots and all(np.array_equal(x, y) for x, y in matrices)
    return exact and numbers(a) == pytest.approx(numbers(b), abs=TOLERANCE)


@pytest.fixture
def held(fake):
    """讓緩解停在算到一半，直到測試放行。"""
    release = threading.Event()

    def mitigate(cancelled, *args) -> MitigationOutcome:
        while not release.wait(0.01):
            if cancelled():
                raise SimCancelled
        return mitigate_result(*args)

    fake.mitigate = staticmethod(mitigate)
    yield release
    release.set()


# ── 用真的工作行程 ──────────────────────────────────────────────────────
def test_the_window_keeps_responding_while_readout_is_mitigated(ctx, jobs, qtbot) -> None:
    """10 個位元、20 萬次：4 核心實測，在執行緒裡算時介面停住 1.5～2.2 秒。"""
    changes: list[float] = []
    ticks: list[float] = []

    def done() -> bool:
        ticks.append(time.perf_counter())
        return mitigated(ctx)

    ctx.results.mitigation_changed.connect(lambda: changes.append(time.perf_counter()))
    request = load(ctx, ghz(10), replace(NOISY, shots=200_000))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    qtbot.waitUntil(done, timeout=120000)
    pause = max(later - earlier for earlier, later in pairwise(ticks))
    assert pause < (changes[-1] - changes[0]) / 4  # 用比例：機器慢的時候兩邊一起變慢
    here = mitigate_result(request.circuit, request.experiment, ctx.results.result)
    assert same(ctx.results.mitigation, here)


def test_running_again_during_mitigation_gives_both_their_results(ctx, jobs, qtbot) -> None:
    load(ctx, ghz(10), replace(NOISY, shots=60_000))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    first = ctx.results.result
    assert ctx.results.mitigation_running
    request = load(ctx, ghz(10), replace(NOISY, seed=7))
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    qtbot.waitUntil(lambda: mitigated(ctx), timeout=60000)
    second = ctx.results.result
    assert second is not first and second.seed == 7
    here = mitigate_result(request.circuit, request.experiment, second)
    assert same(ctx.results.mitigation, here)


def test_the_process_gives_exactly_the_numbers_of_the_main_program(ctx, jobs, qtbot) -> None:
    """OpenBLAS 的執行緒數不同，解方程組的最後一位就可能不同，所以和主程式用一樣多。

    這種差別在 `same` 的容許範圍內，所以另外直接檢查工作行程用幾個。"""
    request = load(ctx, random_circuit(10, 2), replace(NOISY, seed=5))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: mitigated(ctx), timeout=60000)
    here = mitigate_result(request.circuit, request.experiment, ctx.results.result)
    assert same(ctx.results.mitigation, here)
    name = "OPENBLAS_NUM_THREADS"
    assert jobs.mitigator.run_blocking("os:getenv", (name,)) == os.environ[name]


def test_the_process_may_pick_another_blas_kernel(ctx, jobs, qtbot, monkeypatch) -> None:
    """Windows 的 CI 遇過一次：同一台機器的兩個行程差了最後一位，和挑到不同核心程式時一樣。

    只在開行程時設定：主程式的 SciPy 另有一份 OpenBLAS，用到才載入。一直設著的話它也會換掉，
    同一個測試行程後面的測試都受影響。每顆 x86-64 處理器都能用 Prescott。"""
    name = "OPENBLAS_CORETYPE"
    jobs.mitigator = WorkerProcess(keep_blas_threads=True)
    with monkeypatch.context() as env:
        env.setenv(name, "Prescott")
        jobs.mitigator.start()
    request = load(ctx, ghz(10), replace(NOISY, seed=7))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: mitigated(ctx), timeout=60000)
    here = mitigate_result(request.circuit, request.experiment, ctx.results.result)
    assert same(ctx.results.mitigation, here)
    assert jobs.mitigator.run_blocking("os:getenv", (name,)) == "Prescott"  # 用的就是上面開的那一個


# ── 怎麼分 ──────────────────────────────────────────────────────────────
def test_long_mitigations_go_to_a_process_of_their_own(ctx, jobs, fake, qtbot) -> None:
    request = load(ctx, ghz(10))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: mitigated(ctx), timeout=60000)
    ((path, (circuit, experiment, result)),) = jobs.mitigator.calls
    assert (path, circuit, experiment) == (MITIGATE, request.circuit, request.experiment)
    assert result.bases == ctx.results.result.bases
    assert result.density_matrix is None  # 16 MB，緩解用不到，不必送過去
    assert jobs.mitigator is not jobs.worker


def test_homework_sized_mitigations_need_no_process(ctx, jobs, fake, qtbot) -> None:
    load(ctx, ghz(2))
    ctx.settings.set("sim.mitigate_readout", True)
    jobs._start_state_job()
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: mitigated(ctx), timeout=60000)
    assert jobs.mitigator is None


def test_the_process_is_ready_only_when_mitigation_is_on(ctx, jobs, fake, qtbot) -> None:
    """開行程要 1～3 秒，先開好才不必等。沒打開緩解就用不到，不要多佔記憶體。"""
    load(ctx, ghz(10))
    jobs._start_state_job()
    assert jobs.worker.alive
    assert jobs.mitigator is None or not jobs.mitigator.alive
    ctx.settings.set("sim.mitigate_readout", True)
    qtbot.waitUntil(lambda: jobs.mitigator is not None and jobs.mitigator.starts == 1)


def test_turning_mitigation_on_later_uses_the_process_too(ctx, jobs, fake, qtbot) -> None:
    load(ctx, ghz(10))
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    ctx.settings.set("sim.mitigate_readout", True)
    qtbot.waitUntil(lambda: mitigated(ctx), timeout=60000)
    assert [path for path, _args in jobs.mitigator.calls] == [MITIGATE]


def test_mitigation_falls_back_to_the_thread_when_no_process_can_start(
    ctx, jobs, fake, qtbot, monkeypatch
) -> None:
    def broken(_self) -> None:
        raise OSError("開不了行程")

    monkeypatch.setattr(fake, "start", broken)
    request = load(ctx, ghz(10))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: mitigated(ctx), timeout=60000)
    here = mitigate_result(request.circuit, request.experiment, ctx.results.result)
    assert same(ctx.results.mitigation, here)
    assert not jobs.mitigator.calls


# ── 緩解還在算的時候 ────────────────────────────────────────────────────
def test_a_new_run_does_not_wait_for_the_mitigation(ctx, jobs, held, qtbot) -> None:
    load(ctx, ghz(10))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    first = ctx.results.result
    ctx.settings.set("sim.seed", 7)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    second = ctx.results.result
    assert second.seed == 7 and jobs.mitigator.busy  # 第一次的緩解還沒算完，第二次的結果已經出來
    assert ctx.results.mitigation_running and not mitigated(ctx)
    held.set()
    qtbot.waitUntil(lambda: mitigated(ctx), timeout=60000)
    assert [args[2].finished_at for _path, args in jobs.mitigator.calls] == [
        first.finished_at,
        second.finished_at,
    ]


def test_editing_leaves_the_busy_process_alone(ctx, jobs, held, qtbot) -> None:
    """使用中的行程剛好自己結束時，從介面執行緒重開會換掉佇列，正在等的那一邊就永遠等不到。"""
    load(ctx, ghz(10))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    qtbot.waitUntil(lambda: jobs.mitigator.busy)
    starts, jobs.mitigator.alive = jobs.mitigator.starts, False
    jobs._start_state_job()
    ctx.settings.set("sim.seed", 7)
    qtbot.wait(20)
    assert jobs.mitigator.starts == starts


def test_switching_off_and_on_again_still_shows_the_work_in_progress(
    ctx, jobs, held, qtbot
) -> None:
    load(ctx, ghz(10))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    ctx.settings.set("sim.mitigate_readout", False)
    assert not ctx.results.mitigation_running
    ctx.settings.set("sim.mitigate_readout", True)
    assert ctx.results.mitigation_running
    held.set()
    qtbot.waitUntil(lambda: mitigated(ctx), timeout=60000)
    assert len(jobs.mitigator.calls) == 1  # 接著用算到一半的那一份，不必重算


def test_closing_the_window_stops_the_mitigation(ctx, jobs, held, qtbot) -> None:
    load(ctx, ghz(10))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    qtbot.waitUntil(lambda: jobs.mitigator.busy)
    job = jobs._mitigation_job
    jobs.shutdown()
    assert not job.isRunning() and not jobs.mitigator.alive


def test_closing_the_window_stops_an_idle_process_too(ctx, jobs, fake) -> None:
    load(ctx, ghz(10))
    ctx.settings.set("sim.mitigate_readout", True)
    jobs._start_state_job()
    assert jobs.mitigator.alive
    jobs.shutdown()
    assert not jobs.mitigator.alive


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        (MitigationError("不能反推", "singular"), ("singular", "不能反推")),
        (RuntimeError("沒有收斂"), ("other", "RuntimeError: 沒有收斂")),
        (None, ("other", "工作行程算到一半當掉了")),
    ],
    ids=["refused", "failed", "crashed"],
)
def test_errors_read_the_same_as_in_the_thread(ctx, jobs, fake, qtbot, error, shown) -> None:
    def fail(_cancelled, *_args):
        if error is None:
            raise WorkerError("工作行程算到一半當掉了")
        raise WorkerError(f"{type(error).__name__}: {error}", "", _portable(error))

    fake.mitigate = staticmethod(fail)
    load(ctx, ghz(10))
    ctx.settings.set("sim.mitigate_readout", True)
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: ctx.results.mitigation_error is not None, timeout=60000)
    assert ctx.results.mitigation_error == shown
    qtbot.wait(20)
    assert len(jobs.mitigator.calls) == 1  # 失敗了不要一直重試


def test_the_runner_hands_the_same_work_to_both_places() -> None:
    """工作行程依路徑找函式；路徑要指向執行緒裡用的同一個函式，兩邊的數字才會一樣。"""
    assert _resolve(MITIGATE) is runner.mitigate_result
