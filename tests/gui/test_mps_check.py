"""用 MPS 執行時，同時在獨立行程檢查有沒有失真。檢查不能改變計數，做不完也不能讓執行失敗。"""

from __future__ import annotations

import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest

from qcs.core.sim import SimCancelled, SimRequest, run_simulation
from qcs.core.sim.backends import (
    DEFAULT_BACKEND,
    MPS_BACKEND,
    SAMPLING_BACKENDS,
    SamplingBackend,
    mps_options,
)
from qcs.core.sim.truncation import MpsFidelity
from qcs.core.sim.worker import WorkerError
from qcs.gui.jobs import runner
from tests.reference.test_mps_truncation import random_gates, request_for

GHZ = [("h", (0,), ()), *(("cx", (q, q + 1), ()) for q in range(13))]


def load(ctx, qubits: int, gates: list = GHZ, *, backend: str = MPS_BACKEND) -> SimRequest:
    """把電路放進文件，並回傳按下執行時應該送出的請求。"""
    gates = [gate for gate in gates if max(gate[1]) < qubits]
    request = request_for(qubits, gates, noise=False, shots=200)
    ctx.document.load(request.circuit)
    ctx.settings.set("sim.backend", backend)
    ctx.settings.set("sim.shots", request.experiment.shots)
    ctx.settings.set("sim.seed", request.experiment.seed)
    ctx.settings.set("sim.run_both_bases", False)
    ctx.settings.set("sim.noise_enabled", False)
    return replace(request, experiment=replace(request.experiment, backend=backend))


class FakeWorker:
    """代替工作行程，不真的開行程：記下收到的工作，再依 `answer` 回答。"""

    @staticmethod
    def answer(_cancelled) -> MpsFidelity:
        return MpsFidelity(0.5, None)

    def __init__(self) -> None:
        self.starts = 0
        self.calls: list[tuple[str, tuple]] = []

    def start(self) -> None:
        self.starts += 1

    def stop(self) -> None: ...

    def run_blocking(self, path: str, args: tuple, *, cancelled, progress=None) -> MpsFidelity:
        self.calls.append((path, args))
        return self.answer(cancelled)


def until_cancelled(cancelled) -> MpsFidelity:
    """一直算不完的檢查，取消才會停。"""
    while not cancelled():
        threading.Event().wait(0.01)
    raise SimCancelled


@pytest.fixture
def jobs(ctx, qapp):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    yield jobs
    jobs.shutdown()


@pytest.fixture
def fake(monkeypatch) -> type[FakeWorker]:
    monkeypatch.setattr(runner, "WorkerProcess", FakeWorker)
    # 測試會換掉 answer，結束後要還原
    monkeypatch.setattr(FakeWorker, "answer", staticmethod(FakeWorker.answer))
    return FakeWorker


def finish(ctx, qtbot) -> None:
    qtbot.waitUntil(lambda: not ctx.results.running, timeout=30000)


def test_distorted_run_is_flagged_and_its_counts_are_untouched(ctx, jobs, qtbot) -> None:
    """用真的工作行程走一遍：隨機電路在 14 個位元、上限 64 時保真度約 0.91。"""
    request = load(ctx, 14, random_gates(14, 5, seed=1))
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    result = ctx.results.result
    assert result.mps_fidelity.distorted
    assert result.mps_fidelity.ideal == pytest.approx(0.91, abs=0.02)
    assert result.bases["Z"].ideal_counts == run_simulation(request).bases["Z"].ideal_counts


@pytest.mark.parametrize(("backend", "qubits"), [(DEFAULT_BACKEND, 14), (MPS_BACKEND, 13)])
def test_nothing_is_checked_when_nothing_can_be_truncated(
    ctx, jobs, fake, qtbot, backend, qubits
) -> None:
    load(ctx, qubits, backend=backend)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert ctx.results.result.mps_fidelity is None
    assert jobs.worker is None  # 也不要白白開一個行程


def test_default_backend_still_simulates_large_circuits_in_the_process(
    ctx, jobs, fake, qtbot
) -> None:
    """行程只有遇到 MPS 才拿來檢查。預設的 Aer 仍然整個在行程裡算，按取消才會立即停下來。"""
    load(ctx, 3, backend=DEFAULT_BACKEND)
    ctx.settings.set("sim.process_over_qubits", 2)
    sample = SimpleNamespace(revision=ctx.document.revision, elapsed=0.1)
    fake.answer = staticmethod(lambda _cancelled: sample)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert [path for path, _args in jobs.worker.calls] == ["qcs.core.sim.service:run_simulation"]
    assert ctx.results.result is sample


def test_plugin_backend_is_checked_with_its_own_options(ctx, jobs, fake, qtbot) -> None:
    options = mps_options(max_bond_dimension=4)
    run_counts = SAMPLING_BACKENDS.get(MPS_BACKEND).run_counts
    SAMPLING_BACKENDS.register(
        SamplingBackend("small_mps", "x", run_counts, owner="plugin", aer_options=options)
    )
    try:
        request = load(ctx, 6, backend="small_mps")
        assert jobs.run_experiment()
        finish(ctx, qtbot)
    finally:
        SAMPLING_BACKENDS.unregister_owner("plugin")
    ((_path, (checked, used)),) = jobs.worker.calls
    assert (checked.circuit, checked.experiment) == (request.circuit, request.experiment)
    assert used == options
    assert ctx.results.result.mps_fidelity == MpsFidelity(0.5, None)


@pytest.mark.parametrize("error", [WorkerError("行程當掉"), OSError("開不了行程")])
def test_failed_check_does_not_lose_the_counts(ctx, jobs, fake, qtbot, monkeypatch, error) -> None:
    def fail(_cancelled):
        raise error

    errors = []
    monkeypatch.setattr(ctx, "report_error", lambda *args: errors.append(args))
    fake.answer = staticmethod(fail)
    load(ctx, 14)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert sum(ctx.results.result.bases["Z"].ideal_counts.values()) == 200
    assert ctx.results.result.mps_fidelity is None and not errors


def test_check_runs_at_the_same_time_as_the_sampling(ctx, jobs, fake, qtbot, monkeypatch) -> None:
    """接在取樣後面才檢查，雜訊關閉時要多等一次演化。"""
    checking = threading.Event()

    def answer(_cancelled):
        checking.set()
        return MpsFidelity(1, None)

    def simulate(request, **kwargs):
        assert checking.wait(10)  # 取樣還沒結束，檢查就要已經開始
        return run_simulation(request, **kwargs)

    fake.answer = staticmethod(answer)
    monkeypatch.setattr(runner, "run_simulation", simulate)
    load(ctx, 14)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert ctx.results.result.mps_fidelity == MpsFidelity(1, None)


def test_cancelling_a_slow_check_keeps_the_finished_counts(ctx, jobs, fake, qtbot) -> None:
    fake.answer = staticmethod(until_cancelled)
    load(ctx, 14)
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: ctx.results.progress_stage == "truncation", timeout=30000)
    assert ctx.results.result is None  # 檢查完才交出結果，不會先顯示沒有警告的計數
    jobs.cancel()
    finish(ctx, qtbot)
    assert sum(ctx.results.result.bases["Z"].ideal_counts.values()) == 200
    assert ctx.results.result.mps_fidelity is None
    assert ctx.results.message_key is None


@pytest.mark.parametrize("error", [ValueError("取樣失敗"), SimCancelled()])
def test_check_stops_when_there_is_no_result_to_check(
    ctx, jobs, fake, qtbot, monkeypatch, error
) -> None:
    def simulate(_request, **_kwargs):
        raise error

    errors = []
    monkeypatch.setattr(ctx, "report_error", lambda _where, exc: errors.append(exc))
    monkeypatch.setattr(runner, "run_simulation", simulate)
    fake.answer = staticmethod(until_cancelled)
    load(ctx, 14)
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    assert ctx.results.result is None
    cancelled = isinstance(error, SimCancelled)
    assert errors == ([] if cancelled else [error])
    assert ctx.results.message_key == ("status.run_cancelled" if cancelled else None)


def test_closing_the_window_stops_the_check(ctx, jobs, fake, qtbot) -> None:
    fake.answer = staticmethod(until_cancelled)
    load(ctx, 14)
    assert jobs.run_experiment()
    qtbot.waitUntil(lambda: ctx.results.progress_stage == "truncation", timeout=30000)
    jobs.shutdown()
    assert not jobs.job.isRunning()


def test_process_is_started_before_the_first_run(ctx, jobs, fake) -> None:
    """開行程要 1～3 秒。等按下執行才開，很快就算完的電路會明顯變慢。"""
    load(ctx, 13)
    jobs._start_state_job()
    assert jobs.worker is None
    load(ctx, 14)
    jobs._state_job.wait(5000)
    jobs._start_state_job()  # 電路編輯停下來之後
    assert jobs.worker.starts == 1


def test_choosing_the_mps_backend_starts_the_process(ctx, jobs, fake) -> None:
    load(ctx, 14, backend=DEFAULT_BACKEND)
    assert jobs.worker is None
    ctx.settings.set("sim.backend", MPS_BACKEND)
    assert jobs.worker.starts == 1
