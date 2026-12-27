"""同一個古典位元寫入多次時，讀取錯誤只能套用在最後那一次測量上。

Aer 0.18.4 走測量取樣時，先用最後一次寫入決定位元的值，再把**每一次**測量的讀取錯誤依序套上去。
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from qiskit import transpile
from qiskit_aer import AerSimulator

from qcs.core.convert import to_qiskit
from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.model import CircuitModel
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.noise import build_noise_model
from qcs.core.sim import SimRequest, run_simulation

SEED = 42
SHOTS = 20000
READOUT = 0.1  # 套兩次會變 0.18、三次 0.244，和正確值差得很開
TOLERANCE = 0.01  # 20000 次的標準差約 0.002
M0 = ("measure", 0, {})


def build(n: int, ops: list[tuple]) -> CircuitModel:
    model = CircuitModel(num_qubits=n)
    for gate, qubit, kwargs in ops:
        model.operations.append(model.new_operation(gate, (qubit,), None, **kwargs))
    return model


def experiment(*, noise=None, backend="aer", shots=SHOTS) -> Experiment:
    noise = noise or NoiseProfile(True, 0.0, 0.0, READOUT)
    return Experiment(bases=("Z",), shots=shots, seed=SEED, noise=noise, backend=backend)


def noisy_counts(model: CircuitModel, **kwargs) -> dict[str, int]:
    return (
        run_simulation(SimRequest(model.snapshot(), experiment(**kwargs))).bases["Z"].noisy_counts
    )


def probability_of_one(counts: dict[str, int], clbit: int) -> float:
    return sum(v for k, v in counts.items() if k[::-1][clbit] == "1") / sum(counts.values())


def native_counts(model: CircuitModel, noise: NoiseProfile, shots: int) -> dict[str, int]:
    sim = AerSimulator(noise_model=build_noise_model(noise))
    compiled = transpile(to_qiskit(model), sim, optimization_level=0)
    return sim.run(compiled, shots=shots, seed_simulator=SEED).result().get_counts()


# (名稱, 位元數, 操作, 要看的古典位元, 理想值)
CASES = [
    ("twice", 1, [M0, M0], 0, 0),
    ("three_times", 1, [M0, M0, M0], 0, 0),
    ("state_one", 1, [("x", 0, {}), M0, M0], 0, 1),
    ("barrier_between", 1, [M0, ("barrier", 0, {}), M0], 0, 0),
    ("two_qubits_one_clbit", 2, [("x", 1, {}), ("measure", 1, {"clbits": (0,)}), M0], 0, 0),
    # 中間那次寫入被 if 讀取，但那個閘影響不到結果，Aer 會把它截掉
    ("read_by_dropped_if", 2, [M0, ("x", 1, {"condition": (0, 1)}), M0], 0, 0),
]


@pytest.mark.parametrize("backend", ["aer", "aer_mps"])
@pytest.mark.parametrize(("name", "n", "ops", "clbit", "ideal"), CASES, ids=[c[0] for c in CASES])
def test_readout_error_is_applied_once(name, n, ops, clbit, ideal, backend) -> None:
    expected = 1 - READOUT if ideal else READOUT
    counts = noisy_counts(build(n, ops), backend=backend)
    assert probability_of_one(counts, clbit) == pytest.approx(expected, abs=TOLERANCE)


def test_a_condition_that_still_acts_is_kept() -> None:
    """走取樣路徑不代表 if 沒有作用：第一次測量之前、讀到還沒寫入的位元時，它照樣執行。"""
    model = build(2, [("h", 0, {}), ("h", 0, {}), ("x", 1, {"condition": (1, 0)})])
    model.operations.append(model.new_operation("cx", (1, 0)))
    for gate, qubit, kwargs in [("measure", 1, {}), M0, M0]:
        model.operations.append(model.new_operation(gate, (qubit,), None, **kwargs))
    # 很小的閘雜訊讓 Aer 走 density_matrix 的測量取樣
    counts = noisy_counts(model, noise=NoiseProfile(True, 0.001, 0.001, READOUT))
    assert probability_of_one(counts, 0) == pytest.approx(1 - READOUT, abs=TOLERANCE)
    assert probability_of_one(counts, 1) == pytest.approx(1 - READOUT, abs=TOLERANCE)


def test_a_rewritten_circuit_aer_cannot_load_is_retried() -> None:
    """改寫後的電路也可能踩到條件電路的截斷錯誤，要和原本的電路一樣重跑。"""
    model = build(4, [("z", 0, {"condition": (0, 1)}), ("measure", 3, {}), ("measure", 3, {})])
    counts = noisy_counts(model, noise=NoiseProfile(True, 0.01, 0.05, READOUT))
    assert probability_of_one(counts, 3) < 0.15  # 套兩次會約 0.2


def test_other_clbits_keep_their_positions() -> None:
    model = build(2, [("x", 1, {}), ("measure", 1, {}), M0, M0])
    counts = noisy_counts(model)
    assert all(len(key) == 2 for key in counts)
    assert probability_of_one(counts, 0) == pytest.approx(READOUT, abs=TOLERANCE)
    assert probability_of_one(counts, 1) == pytest.approx(1 - READOUT, abs=TOLERANCE)


UNAFFECTED = [
    ("written_once", [M0, ("measure", 1, {})], NoiseProfile(True, 0.05, 0.05, 0.1)),
    ("no_readout_error", [M0, M0], NoiseProfile(True, 0.05, 0.05, 0.0)),
    ("shot_by_shot", [M0, ("h", 0, {}), ("h", 0, {}), M0], NoiseProfile(True, 0.0, 0.0, 0.1)),
]


@pytest.mark.parametrize(("name", "ops", "noise"), UNAFFECTED, ids=[c[0] for c in UNAFFECTED])
def test_unaffected_circuits_keep_the_native_counts(name, ops, noise) -> None:
    model = build(2, ops)
    assert noisy_counts(model, noise=noise, shots=500) == native_counts(model, noise, 500)


SCRIPT_CASES = [
    ("plain", 2, [("h", 1, {}), ("measure", 1, {}), M0, M0], NoiseProfile(True, 0.0, 0.0, READOUT)),
    (  # 改寫後的電路要重跑才載得進去
        "rewrite_retried",
        4,
        [("z", 0, {"condition": (0, 1)}), ("measure", 3, {}), ("measure", 3, {})],
        NoiseProfile(True, 0.01, 0.05, READOUT),
    ),
]


@pytest.mark.parametrize("backend", ["aer", "aer_mps"])
@pytest.mark.parametrize(("name", "n", "ops", "noise"), SCRIPT_CASES, ids=["plain", "retried"])
def test_generated_script_matches_the_app(tmp_path, name, n, ops, noise, backend) -> None:
    model = build(n, ops)
    exp = experiment(noise=noise, backend=backend, shots=500)
    script = tmp_path / "rewrite.py"
    script.write_text(generate_qiskit_code(model, exp), encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True, text=True, encoding="utf-8", timeout=180,
    )  # fmt: skip
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    produced = json.loads(line.removeprefix("RESULT_JSON "))["bases"]["Z"]["noisy_counts"]
    app = run_simulation(SimRequest(model.snapshot(), exp)).bases["Z"].noisy_counts
    assert produced == app


def test_script_and_app_share_the_same_recount_code() -> None:
    """腳本要能單獨執行，所以抄了一份；兩邊的程式（不含說明）要一樣。"""
    import ast
    import inspect

    from qcs.core.io.codegen import _RECOUNT
    from qcs.core.sim import backends

    def body(source: str) -> str:
        function = ast.parse(source).body[0]
        statements = [
            node
            for node in function.body
            if not isinstance(node, ast.ImportFrom)
            and not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
        ]
        return ast.dump(ast.Module(statements, []))

    assert body(_RECOUNT.strip()) == body(inspect.getsource(backends.recount_rewrites))
