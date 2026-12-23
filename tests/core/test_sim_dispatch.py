"""模擬與讀取錯誤緩解該留在執行緒，還是放到工作行程：算得久的不能留在主程式，用到外掛的不能送出去。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from qcs.core.gates import GATES, GateSpec
from qcs.core.gates.custom import custom_id
from qcs.core.mitigation import mitigate_result
from qcs.core.model import homework_experiment
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.sim.backends import MPS_BACKEND, SAMPLING_BACKENDS, SamplingBackend
from qcs.core.sim.dispatch import mitigation_takes_long, takes_long, worker_can_run

NOISY = homework_experiment()  # 兩種基底、4096 次、開雜訊
QUIET = replace(NOISY, noise=NoiseProfile(False))


def circuit(qubits: int, gates: int, *extra: tuple[str, tuple[int, ...]]) -> CircuitModel:
    """gates 個 H 與 CX 交錯的電路，後面接 extra。"""
    model = CircuitModel(num_qubits=qubits)
    for i in range(gates):
        q = i % (qubits - 1)
        model.operations.append(
            model.new_operation("cx", (q, q + 1)) if i % 2 else model.new_operation("h", (q,))
        )
    for gate, targets in extra:
        model.operations.append(model.new_operation(gate, targets))
    return model


def with_composite(model: CircuitModel, inner_gate: str, size: int) -> CircuitModel:
    """把最後一個閘換成自訂的複合閘，裡面有 size 個 inner_gate。"""
    qubits = list(range(GATES.get(inner_gate).num_qubits))
    model.definitions["block"] = {
        "kind": "composite",
        "num_qubits": len(qubits),
        "operations": [{"gate": inner_gate, "qubits": qubits, "params": []}] * size,
    }
    model.operations.append(model.new_operation(custom_id("block"), tuple(qubits)))
    return model


@pytest.mark.parametrize(
    ("model", "experiment"),
    [
        (circuit(2, 2), NOISY),
        (circuit(5, 60), NOISY),
        (circuit(8, 30), NOISY),
        (circuit(8, 10, ("ccx", (0, 1, 2)), *[("barrier", tuple(range(8)))] * 5), NOISY),
        (circuit(3, 10, ("reset", (0,)), ("h", (0,))), replace(NOISY, shots=1024)),
        (circuit(12, 200), QUIET),
        (circuit(16, 60), QUIET),
    ],
    ids=["bell", "5q", "8q", "toffoli", "few-shots-reset", "12q-ideal", "16q-ideal"],
)
def test_everyday_circuits_stay_in_the_thread(model, experiment) -> None:
    """留在執行緒的電路不必等行程開好，也不多佔記憶體。4 核心實測，介面最多停 0.08 秒。"""
    assert not takes_long(model, experiment)


@pytest.mark.parametrize(
    ("model", "experiment"),
    [
        (circuit(11, 60), NOISY),  # 密度矩陣：4 核心實測介面停 0.3～1.6 秒
        (circuit(12, 60), NOISY),  # 每次取樣重跑電路：2 秒
        (circuit(10, 60), replace(NOISY, shots=10)),  # 取樣很快，但保真度要算密度矩陣
        (circuit(2, 2), replace(NOISY, shots=1_000_000)),  # 光是抽樣就 0.6 秒
        (circuit(3, 10, ("reset", (0,)), ("h", (0,))), QUIET),  # 沒有雜訊也要每次重跑：0.07 秒起
        (with_composite(circuit(8, 2), "h", 500), NOISY),  # 畫面上只有 3 個閘
        (circuit(8, 2, *[("ccx", (0, 1, 2))] * 40), NOISY),  # 含雜訊時一個 CCX 拆成 15 個閘
        (circuit(2, 2), replace(QUIET, backend=MPS_BACKEND)),
        (circuit(2, 2), Experiment(noise=NoiseProfile(source="fake_backend:FakeManilaV2"))),
    ],
    ids=[
        "density",
        "trajectories",
        "fidelity",
        "shots",
        "reset",
        "composite",
        "toffoli",
        "mps",
        "fake",
    ],
)
def test_runs_that_would_freeze_the_window_leave_the_main_process(model, experiment) -> None:
    assert takes_long(model, experiment)


@pytest.fixture
def plugin():
    yield "plugin"
    GATES.unregister_owner("plugin")
    SAMPLING_BACKENDS.unregister_owner("plugin")


def test_builtin_and_custom_gates_can_run_in_the_worker() -> None:
    model = with_composite(circuit(3, 4, ("measure", (0,)), ("ccx", (0, 1, 2))), "cx", 2)
    assert worker_can_run(model, NOISY)
    assert worker_can_run(model, replace(NOISY, backend=MPS_BACKEND))


def test_plugin_gates_stay_in_the_process_that_loaded_them(plugin) -> None:
    """外掛只在主程式裡載入，工作行程不認得它的閘。包在複合閘裡面的也算。"""
    GATES.register(GateSpec("dcx", "DCX", "two", 2, "DCXGate", owner=plugin))
    assert not worker_can_run(circuit(2, 2, ("dcx", (0, 1))), NOISY)
    assert not worker_can_run(with_composite(circuit(2, 2), "dcx", 1), NOISY)


def test_plugin_backends_stay_in_the_process_that_loaded_them(plugin) -> None:
    SAMPLING_BACKENDS.register(SamplingBackend("theirs", "x", lambda *_: {}, owner=plugin))
    assert not worker_can_run(circuit(2, 2), replace(QUIET, backend="theirs"))


def test_a_circuit_with_a_missing_gate_is_not_sent_away() -> None:
    """外掛停用後留下來的閘：留在主程式，錯誤說明才和以前一樣。"""
    model = circuit(2, 2)
    model.operations.append(replace(model.operations[0], gate="gone"))
    assert not worker_can_run(model, NOISY)


# ── 讀取錯誤緩解 ────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("qubits", "shots"),
    [(2, 4096), (2, 30_000), (5, 16_384), (9, 4096)],
    ids=["bell", "2q", "5q", "9q"],
)
def test_quick_mitigations_stay_in_the_thread(qubits, shots) -> None:
    """4 核心實測，介面最多停 0.07 秒。"""
    assert not mitigation_takes_long(circuit(qubits, 4), replace(NOISY, shots=shots))


@pytest.mark.parametrize(
    ("qubits", "shots"),
    [
        (2, 100_000),  # 校正 0.17 秒
        (9, 30_000),  # 校正 0.2 秒
        (10, 1),  # 取樣再少，還原 1024 種結果的分布也要 0.15～0.5 秒
    ],
    ids=["2q-shots", "9q-shots", "10q-solve"],
)
def test_mitigations_that_would_freeze_the_window_leave_the_main_process(qubits, shots) -> None:
    assert mitigation_takes_long(circuit(qubits, 4), replace(NOISY, shots=shots))


@pytest.mark.parametrize(
    ("model", "experiment"),
    [
        (circuit(10, 4), QUIET),
        (circuit(11, 4), NOISY),
        (circuit(10, 4, ("measure", (0,))), NOISY),
    ],
    ids=["noise-off", "too-many-qubits", "measured"],
)
def test_refused_mitigations_need_no_process(model, experiment) -> None:
    """這些情況不做緩解，馬上就回答原因，不必為此開行程。"""
    assert not mitigation_takes_long(model, experiment)


def test_mitigation_works_where_the_plugin_is_not_loaded(plugin) -> None:
    """緩解只看位元數與計數。電路用到外掛的閘時，模擬要留在主程式，緩解仍然可以送出去。"""
    GATES.register(GateSpec("dcx", "DCX", "two", 2, "DCXGate", owner=plugin))
    snapshot = circuit(2, 2, ("dcx", (0, 1))).snapshot()
    result = run_simulation(SimRequest(snapshot, NOISY))
    here = mitigate_result(snapshot, NOISY, result)
    GATES.unregister_owner(plugin)  # 工作行程就是這樣：不認得這個閘
    assert mitigate_result(snapshot, NOISY, result).bases == here.bases
