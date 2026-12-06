"""轉譯檢視：和 Qiskit 原生 transpile 比對，並檢查轉譯後的電路與原電路等價（考慮排線）。

驗收標準（階段 6）：轉譯後的電路和原電路的 Operator 等價（考慮 layout）。
"""

from __future__ import annotations

import pytest
from qiskit import QuantumCircuit, transpile
from qiskit.quantum_info import Operator
from qiskit.transpiler import CouplingMap

from qcs.core.convert.to_qiskit import to_qiskit
from qcs.core.model import CircuitModel
from qcs.core.sim.service import SimCancelled
from qcs.core.sim.transpile_view import (
    BASIS_PRESETS,
    DEFAULT_SEED,
    EQUIV_MAX_QUBITS,
    TOPOLOGIES,
    TranspileRequest,
    TranspileSetup,
    TranspileViewError,
    edges_for,
    run_transpile_view,
    setup_from_backend,
    summary_rows,
)
from qcs.core.templates import TEMPLATES

pytestmark = pytest.mark.reference

BELL = TEMPLATES.get("bell.phi_plus").build()
IBM = BASIS_PRESETS["ibm_cx"]


def model_of(n: int, ops: list[tuple]) -> CircuitModel:
    m = CircuitModel(num_qubits=n)
    for gate, qubits, *rest in ops:
        kwargs = rest[0] if rest else {}
        m.operations.append(m.new_operation(gate, tuple(qubits), **kwargs))
    return m


def ghz_ends() -> CircuitModel:
    """q0 和 q3 之間有 CX：在直線連線的裝置上一定要插 SWAP。"""
    return model_of(
        4,
        [("h", (0,)), ("cx", (0, 3)), ("t", (1,)), ("cx", (1, 2)), ("cx", (3, 1)), ("s", (2,))],
    )


def view(model, setup=None, **kwargs):
    setup = TranspileSetup() if setup is None else setup
    return run_transpile_view(TranspileRequest(model.snapshot(), setup, **kwargs))


# ── 和 Qiskit 原生比對（同種子：深度、閘數、各種閘的個數要完全相等）────────────
@pytest.mark.parametrize("model", [BELL, ghz_ends()], ids=["bell", "ghz_ends"])
@pytest.mark.parametrize("topology", ["full", "line", "ring", "star"])
def test_counts_match_native_qiskit_for_every_level(model, topology) -> None:
    n = model.num_qubits
    setup = TranspileSetup(IBM, topology, seed=7)
    result = view(model, setup)
    qc = to_qiskit(model)
    pairs = edges_for(setup, n)
    kwargs = {"basis_gates": list(IBM), "seed_transpiler": 7}
    if pairs is not None:
        kwargs["coupling_map"] = CouplingMap(pairs[1])
    for lv in result.levels:
        native = transpile(qc, optimization_level=lv.level, **kwargs)
        assert lv.stats.depth == native.depth()
        assert lv.stats.size == native.size()
        assert dict(lv.stats.ops) == {k: v for k, v in native.count_ops().items() if k != "barrier"}


def test_results_are_reproducible_with_a_fixed_seed() -> None:
    setup = TranspileSetup(IBM, "line", seed=DEFAULT_SEED)
    a, b = view(ghz_ends(), setup), view(ghz_ends(), setup)
    for x, y in zip(a.levels, b.levels, strict=True):
        assert (x.stats, x.initial_layout, x.final_layout) == (
            y.stats,
            y.initial_layout,
            y.final_layout,
        )


# ── 驗收：轉譯後和原電路 Operator 等價（考慮 layout）────────────────────────
@pytest.mark.parametrize("topology", TOPOLOGIES[:-1])
@pytest.mark.parametrize(
    "basis", list(BASIS_PRESETS)[:-1]
)  # clifford_t 只能轉 Clifford＋T 的電路，另外測
def test_transpiled_circuit_is_operator_equivalent(topology, basis) -> None:
    model = ghz_ends()
    result = view(model, TranspileSetup(BASIS_PRESETS[basis], topology))
    assert result.equivalence_note == ""
    assert [lv.equivalent for lv in result.levels] == [True] * 4


def test_equivalence_is_checked_against_the_circuit_not_just_asserted() -> None:
    """反向驗證：把轉譯後的電路故意改壞，比對函式一定要說「不等價」。"""
    from qcs.core.sim.transpile_view import equivalence

    model = ghz_ends()
    result = view(model, TranspileSetup(IBM, "line"))
    broken = result.levels[1].circuit.copy()
    broken.x(0)
    assert equivalence(model, broken)[0] is False


def test_line_topology_forces_swaps_and_is_still_equivalent() -> None:
    """q0–q3 的 CX 在直線上要插 SWAP：雙位元閘變多，而且排線不是恆等。"""
    model = ghz_ends()
    free = view(model, TranspileSetup(IBM, "full")).levels[0]
    line = view(model, TranspileSetup(IBM, "line")).levels[0]
    assert line.stats.two_qubit > free.stats.two_qubit
    assert line.equivalent is True
    # 輸出的每個 cx 都落在直線的相鄰位元上
    for inst in line.circuit.data:
        if inst.operation.name == "cx":
            a, b = (line.circuit.find_bit(q).index for q in inst.qubits)
            assert abs(a - b) == 1


def test_optimization_removes_redundant_gates() -> None:
    model = model_of(1, [("h", (0,)), ("h", (0,)), ("x", (0,)), ("x", (0,)), ("z", (0,))])
    result = view(model, TranspileSetup(IBM, "full"))
    sizes = [lv.stats.size for lv in result.levels]
    assert sizes[0] > sizes[3]
    assert all(lv.equivalent for lv in result.levels)


def test_terminal_measurements_are_kept_and_equivalence_still_checked() -> None:
    model = model_of(2, [("h", (0,)), ("cx", (0, 1)), ("measure", (0,)), ("measure", (1,))])
    result = view(model, TranspileSetup(IBM, "line"))
    assert all(lv.equivalent for lv in result.levels)
    assert "measure" in dict(result.levels[0].stats.ops)


def test_mid_circuit_measurement_skips_the_check_with_a_note() -> None:
    model = model_of(2, [("h", (0,)), ("measure", (0,)), ("x", (1,), {"condition": (0, 1)})])
    result = view(model, TranspileSetup(IBM, "full"))
    assert result.equivalence_note == "no_unitary"
    assert [lv.equivalent for lv in result.levels] == [None] * 4
    assert all(lv.stats.size > 0 for lv in result.levels)  # 轉譯本身還是做了


def test_too_wide_device_skips_the_check() -> None:
    setup = TranspileSetup(IBM, "line", num_device_qubits=EQUIV_MAX_QUBITS + 2)
    result = view(BELL, setup, levels=(1,))
    assert result.equivalence_note == "too_wide"
    assert result.device_qubits == EQUIV_MAX_QUBITS + 2
    assert result.levels[0].equivalent is None


def test_ancilla_qubits_are_handled_when_the_device_is_larger() -> None:
    result = view(BELL, TranspileSetup(IBM, "line", num_device_qubits=5))
    assert result.device_qubits == 5
    assert all(lv.equivalent for lv in result.levels)
    for lv in result.levels:
        assert lv.circuit.num_qubits == 5
        assert lv.initial_layout is not None and len(lv.initial_layout) == 2


# ── 假後端 ────────────────────────────────────────────────────────────────
def test_fake_backend_setup_uses_its_basis_and_coupling() -> None:
    setup = setup_from_backend("FakeManilaV2")
    assert setup.label == "FakeManilaV2" and setup.num_device_qubits == 5
    result = view(ghz_ends(), setup)
    allowed = set(setup.basis_gates) | {"measure", "barrier"}
    edges = set(setup.edges)
    for lv in result.levels:
        assert {name for name, _ in lv.stats.ops} <= allowed
        assert lv.equivalent is True
        for inst in lv.circuit.data:
            if inst.operation.num_qubits == 2 and inst.operation.name != "barrier":
                a, b = (lv.circuit.find_bit(q).index for q in inst.qubits)
                assert (a, b) in edges


# ── 錯誤要是白話的 ─────────────────────────────────────────────────────────
def test_device_smaller_than_circuit_is_a_plain_error() -> None:
    with pytest.raises(TranspileViewError, match="放不下"):
        view(ghz_ends(), TranspileSetup(IBM, "line", num_device_qubits=3))


def test_unknown_gate_in_basis_is_a_plain_error() -> None:
    with pytest.raises(TranspileViewError, match="不認得的閘"):
        view(BELL, TranspileSetup(("cx", "frobnicate")))


def test_basis_without_a_two_qubit_gate_fails_plainly() -> None:
    with pytest.raises(TranspileViewError, match="轉譯失敗"):
        view(BELL, TranspileSetup(("rz", "sx", "x")))


def test_clifford_t_basis_approximates_arbitrary_rotations() -> None:
    """Clifford＋T 不能精確寫出任意角度：Qiskit 用 Solovay–Kitaev 近似，閘數會暴增（實測 Rz(0.3)
    要幾百個閘），而且只在容許誤差內等價。Clifford＋T 本身的電路則是精確的。"""
    clifford_t = TranspileSetup(BASIS_PRESETS["clifford_t"])
    assert all(lv.equivalent for lv in view(ghz_ends(), clifford_t).levels)
    rotation = model_of(1, [("rz", (0,), {"params": ("0.3",)})])
    result = view(rotation, clifford_t)
    assert all(lv.stats.size > 100 for lv in result.levels)
    assert {name for name, _ in result.levels[0].stats.ops} <= set(BASIS_PRESETS["clifford_t"])


@pytest.mark.parametrize("topology", ["line", "ring", "grid", "star"])
@pytest.mark.parametrize("n", range(1, 10))
def test_topologies_are_symmetric_and_connected(topology, n) -> None:
    num, pairs = edges_for(TranspileSetup(topology=topology, num_device_qubits=n), 1)
    assert num == n and all(a != b and 0 <= a < n and 0 <= b < n for a, b in pairs)
    assert set(pairs) == {(b, a) for a, b in pairs}
    if n > 1:
        assert CouplingMap(pairs).is_connected()


def test_cancel_stops_before_transpiling() -> None:
    with pytest.raises(SimCancelled):
        run_transpile_view(
            TranspileRequest(BELL.snapshot(), TranspileSetup()), cancelled=lambda: True
        )


def test_summary_rows_are_csv_ready() -> None:
    result = view(BELL, TranspileSetup(IBM, "line"))
    rows = summary_rows(result)
    assert rows[0][0] == "level" and rows[1][0] == "original" and len(rows) == 2 + 4
    assert rows[1][1:4] == [result.original.depth, result.original.size, result.original.two_qubit]


def test_original_stats_match_the_unmodified_circuit() -> None:
    qc = to_qiskit(ghz_ends())
    result = view(ghz_ends())
    assert result.original.depth == qc.depth() and result.original.size == qc.size()
    assert result.original.two_qubit == 3
    assert Operator(QuantumCircuit(1)).equiv(Operator(QuantumCircuit(1)))  # 匯入健全性
