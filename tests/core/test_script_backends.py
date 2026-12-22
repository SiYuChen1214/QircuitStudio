"""完整腳本跟著取樣後端走：每個內建後端的腳本在乾淨的子行程裡，跑出和程式完全相同的計數。"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import Experiment, NoiseProfile, NoiseRule
from qcs.core.sim.backends import DEFAULT_BACKEND, SAMPLING_BACKENDS, SamplingBackend
from qcs.core.sim.service import SimRequest, run_simulation

BUILTIN = [backend.id for backend in SAMPLING_BACKENDS if backend.owner == "builtin"]
NOISE = NoiseProfile(True, 0.02, 0.1, 0.03)
# 三種雜訊來源走的路不同：假後端會把閘拆成它自己的基底閘，規則可以只套用在特定的閘與位元
RULES = (
    NoiseRule.make("amplitude_damping", gates=("x", "h", "ry"), qubits=(0,), gamma=0.05),
    NoiseRule.make("phase_damping", gates=("cry",), qubits=(0, 1), gamma=0.1),
    NoiseRule.make("bit_flip", gates="all_2q", p=0.04),
    NoiseRule.make("depolarizing", gates="all_1q", enabled=False, p=0.3),
)
NOISE_SOURCES = {
    "quick": NOISE,
    "rules": NoiseProfile(True, 0.01, 0.05, 0.03, RULES),
    "fake-backend": NoiseProfile(True, source="fake_backend:FakeManilaV2"),
}


def run_script(code: str, folder: Path) -> tuple[dict, str]:
    """在獨立的子行程執行腳本（-I：看不到這個專案），回傳（RESULT_JSON 的內容, 全部輸出）。"""
    script = folder / "generated.py"
    script.write_text(code, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert run.returncode == 0, run.stderr
    last = run.stdout.splitlines()[-1]
    assert last.startswith("RESULT_JSON ")
    return json.loads(last.removeprefix("RESULT_JSON ")), run.stdout


def asymmetric_circuit() -> CircuitModel:
    """三個位元的角色都不同（反過來讀就會不一樣），而且含各模擬方法沒有內建的閘。"""
    model = CircuitModel(num_qubits=3)
    for gate, qubits, params in (
        ("ry", (0,), ("0.6",)),
        ("h", (1,), ()),
        ("cry", (0, 1), ("1.1",)),
        ("ch", (1, 2), ()),
        ("crx", (2, 0), ("0.5",)),
        ("ccx", (0, 1, 2), ()),
        ("x", (2,), ()),
    ):
        model.operations.append(model.new_operation(gate, qubits, params))
    return model


def assert_same_counts(produced: dict, app) -> None:
    assert set(produced["bases"]) == set(app.bases)
    for basis, expected in app.bases.items():
        got = produced["bases"][basis]
        assert got["ideal_counts"] == expected.ideal_counts
        assert got.get("noisy_counts") == expected.noisy_counts


@pytest.mark.parametrize("backend", BUILTIN)
@pytest.mark.parametrize("source", NOISE_SOURCES)
def test_script_matches_app_with_noise(source: str, backend: str, tmp_path: Path) -> None:
    model = asymmetric_circuit()
    exp = Experiment(("Z", "X"), 2048, 11, NOISE_SOURCES[source], backend)
    app = run_simulation(SimRequest(model.snapshot(), exp))
    counts = app.bases["Z"].ideal_counts
    assert counts != {key[::-1]: n for key, n in counts.items()}  # 位元順序弄反一定看得出來
    produced, _ = run_script(generate_qiskit_code(model, exp), tmp_path)
    assert_same_counts(produced, app)
    assert produced["fidelity"] == pytest.approx(app.fidelity, abs=1e-12)


@pytest.mark.parametrize("backend", BUILTIN)
def test_script_matches_app_without_noise(backend: str, tmp_path: Path) -> None:
    model = asymmetric_circuit()
    exp = Experiment(("Z", "X"), 2048, 5, NoiseProfile(False), backend)
    produced, _ = run_script(generate_qiskit_code(model, exp), tmp_path)
    assert_same_counts(produced, run_simulation(SimRequest(model.snapshot(), exp)))


@pytest.mark.parametrize("backend", BUILTIN)
def test_script_matches_app_with_measurement_and_condition(backend: str, tmp_path: Path) -> None:
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("ry", (0,), ("0.9",)))
    model.operations.append(model.new_operation("measure", (0,)))
    model.operations.append(model.new_operation("x", (1,), condition=(0, 1)))
    model.operations.append(model.new_operation("cry", (0, 1), ("0.8",)))
    model.operations.append(model.new_operation("measure", (1,)))
    exp = Experiment(("Z",), 2048, 3, NOISE, backend)
    produced, _ = run_script(generate_qiskit_code(model, exp), tmp_path)
    assert_same_counts(produced, run_simulation(SimRequest(model.snapshot(), exp)))


@pytest.fixture
def plugin_backend():
    """外掛的後端：不是 AerSimulator，腳本沒有辦法重現它的計數。名稱故意帶引號、大括號與換行。"""
    owner = "test.script-backend"
    SAMPLING_BACKENDS.register(
        SamplingBackend(
            "test.sampler",
            "test.sampler.title",
            lambda qc, shots, seed, noise: {"0" * qc.num_clbits: shots},
            owner=owner,
            title_literal='我的 "後端" {x}\nraise SystemExit("不該執行")',
        )
    )
    yield "test.sampler"
    SAMPLING_BACKENDS.unregister_owner(owner)


def test_plugin_backend_script_runs_on_aer_and_says_why(plugin_backend, tmp_path: Path) -> None:
    model = asymmetric_circuit()
    code = generate_qiskit_code(model, Experiment(("Z",), 512, 5, NOISE, plugin_backend))
    notice = code.splitlines()[1]
    assert notice.startswith("# ") and "外掛" in notice and '我的 "後端" {x}' in notice
    produced, output = run_script(code, tmp_path)
    aer = run_simulation(
        SimRequest(model.snapshot(), Experiment(("Z",), 512, 5, NOISE, DEFAULT_BACKEND))
    )
    assert_same_counts(produced, aer)
    assert "外掛" in output.splitlines()[-2]  # 執行時也看得到，不是只有打開檔案的人才知道


def test_plugin_built_on_aer_can_publish_its_options(tmp_path: Path) -> None:
    """《外掛開發指南》的用法：後端其實是 AerSimulator 時公布參數，腳本就用同一組、計數相同。"""
    options = (("method", "density_matrix"),)

    def run_counts(qc, shots, seed, noise_model):
        from qiskit import transpile
        from qiskit_aer import AerSimulator

        sim = AerSimulator(noise_model=noise_model, **dict(options))
        compiled = transpile(qc, sim, optimization_level=0)
        return sim.run(compiled, shots=shots, seed_simulator=seed).result().get_counts()

    owner, backend = "test.aer-plugin", "test.aer-density"
    SAMPLING_BACKENDS.register(
        SamplingBackend(
            backend, "x.title", run_counts, supports_noise=True, owner=owner, aer_options=options
        )
    )
    try:
        model = asymmetric_circuit()
        exp = Experiment(("Z", "X"), 2048, 11, NOISE, backend)
        app = run_simulation(SimRequest(model.snapshot(), exp))
        default = run_simulation(SimRequest(model.snapshot(), replace(exp, backend="aer")))
        assert app.bases["Z"].noisy_counts != default.bases["Z"].noisy_counts  # 參數真的有差別
        code = generate_qiskit_code(model, exp)
    finally:
        SAMPLING_BACKENDS.unregister_owner(owner)
    assert "外掛" not in code
    produced, _ = run_script(code, tmp_path)
    assert_same_counts(produced, app)


def test_script_explains_a_backend_that_is_no_longer_installed(tmp_path: Path) -> None:
    """結果還在、外掛已經停用：產生腳本不能當掉，也不能默默換成 Aer。"""
    code = generate_qiskit_code(asymmetric_circuit(), Experiment(backend="gone.sampler"))
    assert "gone.sampler" in code.splitlines()[1]
    compile(code, "<generated>", "exec")
