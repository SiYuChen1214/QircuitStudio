"""按下執行之前的記憶體檢查：依取樣後端估算，再決定直接執行、先詢問，或擋下來。"""

from __future__ import annotations

import os

import pytest

from qcs.core.sim.backends import (
    DEFAULT_BACKEND,
    MPS_BACKEND,
    SAMPLING_BACKENDS,
    SamplingBackend,
    mps_options,
)
from qcs.gui.jobs import runner
from tests.gui.test_mps_check import FakeWorker, finish, load

GB, MB = 1024**3, 1024**2


@pytest.fixture
def jobs(ctx, qapp, monkeypatch):
    monkeypatch.setattr(runner, "WorkerProcess", FakeWorker)
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    yield jobs
    jobs.shutdown()


@pytest.fixture
def press_run(ctx, jobs, monkeypatch):
    """按下執行，回傳 "run"（直接執行）、"warn"（先問要不要繼續）或 "block"（擋下來）。只看決定，不真的計算。"""
    monkeypatch.setattr(runner.SimJob, "start", lambda _job: None)

    def press(qubits: int, available: int, *, backend: str = DEFAULT_BACKEND, noise=False) -> str:
        load(ctx, qubits, [], backend=backend)
        ctx.settings.set("sim.noise_enabled", noise)
        dialogs: list[str] = []
        monkeypatch.setattr(runner, "available_memory", lambda: available)
        monkeypatch.setattr(jobs, "_notify", lambda *_args: dialogs.append("block"))
        monkeypatch.setattr(jobs, "_confirm", lambda *_args: dialogs.append("warn"))
        started = jobs.run_experiment()
        ctx.results.set_running(False)
        assert started == (not dialogs)
        return dialogs[0] if dialogs else "run"

    return press


@pytest.mark.parametrize("noise", [False, True])
def test_30_qubits_on_mps_are_not_blocked_with_8_gb(press_run, noise) -> None:
    assert press_run(30, 8 * GB, backend=MPS_BACKEND, noise=noise) == "run"


def test_30_qubit_ghz_really_runs_on_mps_with_8_gb(ctx, jobs, qtbot, monkeypatch) -> None:
    """同一個電路用狀態向量要 32 GB。"""
    monkeypatch.setattr(runner, "available_memory", lambda: 8 * GB)
    load(ctx, 30, [("h", (0,), ()), *(("cx", (q, q + 1), ()) for q in range(29))])
    assert jobs.run_experiment()
    finish(ctx, qtbot)
    counts = ctx.results.result.bases["Z"].ideal_counts
    assert set(counts) == {"0" * 30, "1" * 30} and sum(counts.values()) == 200


@pytest.mark.parametrize("noise", [False, True])
@pytest.mark.parametrize(
    ("available", "first_warned", "first_blocked"), [(8 * GB, 27, 29), (16 * GB, 28, 30)]
)
def test_default_aer_thresholds_are_unchanged(
    press_run, available, first_warned, first_blocked, noise
) -> None:
    decisions = {n: press_run(n, available, noise=noise) for n in range(25, 31)}
    assert decisions == {
        n: "block" if n >= first_blocked else "warn" if n >= first_warned else "run"
        for n in range(25, 31)
    }


@pytest.mark.parametrize("backend", [DEFAULT_BACKEND, MPS_BACKEND])
def test_fidelity_of_a_small_noisy_circuit_still_needs_the_density_matrix(
    press_run, backend
) -> None:
    """10 個位元以內開雜訊時，保真度另外用密度矩陣算，10 個位元要 32 MB。"""
    assert press_run(10, 30 * MB, backend=backend, noise=True) == "block"
    assert press_run(10, 60 * MB, backend=backend, noise=True) == "warn"
    assert press_run(10, 30 * MB, backend=backend, noise=False) == "run"
    assert press_run(11, 30 * MB, backend=backend, noise=True) == "run"


def test_mps_run_still_needs_the_exact_statevector_up_to_22_qubits(press_run, monkeypatch) -> None:
    """22 個位元以內不論用哪個後端取樣，都會另外算精確的狀態向量，22 個位元要 128 MB。"""
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    assert press_run(22, 100 * MB, backend=MPS_BACKEND) == "block"
    assert press_run(23, 100 * MB, backend=MPS_BACKEND) == "run"


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        (mps_options(max_bond_dimension=32), "run"),
        (mps_options(max_bond_dimension=None), "block"),  # 沒有上限，最壞情況和狀態向量一樣大
        ((("method", "statevector"),), "block"),
        (None, "block"),  # 沒有公布參數，維持保守的估算
    ],
)
def test_plugin_backend_is_judged_by_the_options_it_publishes(press_run, options, expected) -> None:
    run_counts = SAMPLING_BACKENDS.get(MPS_BACKEND).run_counts
    SAMPLING_BACKENDS.register(
        SamplingBackend("x", "x", run_counts, owner="plugin", aer_options=options)
    )
    try:
        assert press_run(30, 8 * GB, backend="x") == expected
    finally:
        SAMPLING_BACKENDS.unregister_owner("plugin")
