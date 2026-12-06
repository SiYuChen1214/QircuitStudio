"""假後端（qiskit_ibm_runtime.fake_provider）：和 Aer 官方用法逐項比對。

本程式的路徑：雜訊設定的來源是假後端 → `NoiseModel.from_backend` → 模擬服務。
參考路徑：自己拿同一個後端，直接用 Aer 官方的寫法算。兩邊要完全一樣。
"""

from __future__ import annotations

import json
import statistics
import subprocess
import sys

import numpy as np
import pytest

from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from qcs.core.noise import build_noise_model
from qcs.core.noise.fake import (
    backend_summary,
    backend_warnings,
    circuit_two_qubit_pairs,
    fake_backend_name,
    fake_backend_names,
    fake_noise_model,
    load_fake_backend,
    source_for,
)
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.templates import TEMPLATES

BELL = TEMPLATES.get("bell.phi_plus").build()


def with_backend(name: str, **kwargs) -> Experiment:
    return Experiment(
        bases=("Z",),
        shots=4096,
        seed=7,
        noise=NoiseProfile(True, source=source_for(name), **kwargs),
    )


def direct_reference(name: str) -> tuple[np.ndarray, dict[str, int]]:
    """Aer 官方的寫法：自己轉譯成後端的基底閘，密度矩陣與計數都不經過本程式。"""
    from qiskit import QuantumCircuit, transpile
    from qiskit.quantum_info import DensityMatrix
    from qiskit_aer import AerSimulator
    from qiskit_aer.noise import NoiseModel

    backend = load_fake_backend(name)
    noise = NoiseModel.from_backend(backend)
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    dm_circuit = transpile(qc, basis_gates=list(noise.basis_gates), optimization_level=0)
    dm_circuit.save_density_matrix()
    dm_sim = AerSimulator(method="density_matrix", noise_model=noise)
    rho = DensityMatrix(dm_sim.run(dm_circuit).result().data()["density_matrix"])

    measured = qc.copy()
    measured.measure_all()
    sim = AerSimulator.from_backend(backend)
    compiled = transpile(measured, sim, initial_layout=[0, 1], optimization_level=0)
    counts = sim.run(compiled, shots=4096, seed_simulator=7).result().get_counts()
    return np.asarray(rho.data), dict(counts)


# ── 名單與概況 ──────────────────────────────────────────────────────────
def test_the_list_has_real_backends_only() -> None:
    names = fake_backend_names()
    assert "FakeManilaV2" in names and "FakeSherbrooke" in names and len(names) >= 60
    assert "FakeProviderForBackendV2" not in names  # 那是提供者，不是後端
    assert names == sorted(names)
    with pytest.raises(ValueError, match="不認得的假後端"):
        load_fake_backend("FakeDoesNotExist")


def test_source_strings_round_trip() -> None:
    assert fake_backend_name(source_for("FakeManilaV2")) == "FakeManilaV2"
    assert fake_backend_name(None) is None and fake_backend_name("") is None
    assert fake_backend_name("something-else") is None


def test_summary_numbers_come_straight_from_the_calibration_data() -> None:
    summary = backend_summary("FakeManilaV2")
    target = load_fake_backend("FakeManilaV2").target
    assert summary.num_qubits == 5 and summary.two_qubit_gate == "cx"
    assert summary.num_couplings == 4  # 線性排列：0-1、1-2、2-3、3-4
    assert summary.median_1q_error == statistics.median(p.error for p in target["sx"].values())
    assert summary.median_2q_error == statistics.median(p.error for p in target["cx"].values())
    assert summary.median_t1 == statistics.median(target.qubit_properties[q].t1 for q in range(5))
    assert summary.native_gates == ("cx", "rz", "sx", "x")  # 依字母排序


def test_a_backend_without_two_qubit_gates_has_none_in_the_summary() -> None:
    summary = backend_summary("FakeArmonkV2")
    assert summary.num_qubits == 1 and summary.two_qubit_gate is None
    assert summary.median_2q_error is None


# ── 雜訊模型 ────────────────────────────────────────────────────────────
def test_the_noise_model_is_the_official_from_backend_one() -> None:
    from qiskit_aer.noise import NoiseModel

    model = build_noise_model(NoiseProfile(True, source=source_for("FakeManilaV2")))
    assert model == NoiseModel.from_backend(load_fake_backend("FakeManilaV2"))
    assert model is fake_noise_model("FakeManilaV2")  # 留著重複用，不重建


def test_quick_settings_and_rules_do_not_apply_with_a_backend() -> None:
    from qcs.core.model.experiment import NoiseRule

    plain = NoiseProfile(True, source=source_for("FakeManilaV2"))
    busy = NoiseProfile(
        True,
        0.3,
        0.3,
        0.3,
        (NoiseRule.make("bit_flip", gates="all_1q", p=0.4),),
        source=source_for("FakeManilaV2"),
    )
    assert build_noise_model(busy) == build_noise_model(plain)
    assert build_noise_model(NoiseProfile(False, source=source_for("FakeManilaV2"))) is None


def test_manila_bell_matches_aer_directly() -> None:
    rho, counts = direct_reference("FakeManilaV2")
    result = run_simulation(SimRequest(BELL.snapshot(), with_backend("FakeManilaV2")))
    assert np.abs(result.density_matrix - rho).max() < 1e-12
    assert result.bases["Z"].noisy_counts == counts
    assert 0.9 < result.fidelity < 1.0  # 有雜訊：不是 1，也不離譜


@pytest.mark.slow
def test_fez_bell_matches_aer_directly_with_a_cz_native_backend() -> None:
    rho, counts = direct_reference("FakeFez")  # 基底閘是 cz：cx 會被拆成 H、CZ、H
    result = run_simulation(SimRequest(BELL.snapshot(), with_backend("FakeFez")))
    assert np.abs(result.density_matrix - rho).max() < 1e-12
    assert result.bases["Z"].noisy_counts == counts


@pytest.mark.slow
def test_every_fake_backend_builds_a_noise_model() -> None:
    broken = []
    for name in fake_backend_names():
        try:
            assert fake_noise_model(name).basis_gates
        except Exception as exc:  # 逐一收集，一次看到全部有問題的
            broken.append(f"{name}: {type(exc).__name__}")
        fake_noise_model.cache_clear()
    assert broken == []


# ── 白話提醒 ────────────────────────────────────────────────────────────
def test_circuit_pairs_and_warnings() -> None:
    assert circuit_two_qubit_pairs(BELL) == {(0, 1)}
    assert backend_warnings("FakeManilaV2", 2, {(0, 1)}) == []
    too_big = backend_warnings("FakeManilaV2", 7, set())
    assert len(too_big) == 1 and "5 個量子位元" in too_big[0]
    loose = backend_warnings("FakeManilaV2", 4, {(0, 3), (0, 1)})
    assert len(loose) == 1 and "q0–q3" in loose[0] and "q0–q1" not in loose[0]
    assert any("沒有雙位元閘" in w for w in backend_warnings("FakeArmonkV2", 2, {(0, 1)}))
    assert backend_warnings("FakeArmonkV2", 1, set()) == []


def test_single_qubit_circuits_work_on_a_one_qubit_backend() -> None:
    model = CircuitModel(1)
    from qcs.app.edits import AddOperation

    AddOperation("h", (0,)).apply(model)
    result = run_simulation(SimRequest(model.snapshot(), with_backend("FakeArmonkV2")))
    assert 0.9 < result.fidelity <= 1.0


# ── 產生的 Qiskit 程式碼 ────────────────────────────────────────────────
def test_generated_code_with_a_backend_runs_standalone_and_matches_the_app(tmp_path) -> None:
    exp = Experiment(
        bases=("Z", "X"),
        shots=2048,
        seed=5,
        noise=NoiseProfile(True, source=source_for("FakeManilaV2")),
    )
    code = generate_qiskit_code(BELL, exp)
    assert "from qiskit_ibm_runtime.fake_provider import FakeManilaV2" in code
    assert "NoiseModel.from_backend(FakeManilaV2())" in code
    compile(code, "<generated>", "exec")
    script = tmp_path / "generated.py"
    script.write_text(code, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
    )
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    produced = json.loads(line.removeprefix("RESULT_JSON "))
    app = run_simulation(SimRequest(BELL.snapshot(), exp))
    for basis in ("Z", "X"):
        assert produced["bases"][basis]["noisy_counts"] == app.bases[basis].noisy_counts
    assert produced["fidelity"] == pytest.approx(app.fidelity, abs=1e-12)
