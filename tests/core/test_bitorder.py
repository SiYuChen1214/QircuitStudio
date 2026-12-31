"""介面上的位元順序：最左邊是 q0（qcs.core.bitorder），內部仍是 Qiskit 慣例。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from qiskit import QuantumCircuit
from qiskit.quantum_info import Operator, SparsePauliOp, Statevector

from qcs.app.style.tokens import build_tokens
from qcs.core import bitorder
from qcs.core.analysis.pauli_expr import parse_terms
from qcs.core.inspector import checks
from qcs.core.io.exports import numbers_rows
from qcs.core.io.migrations import CURRENT_VERSION, migrate
from qcs.core.io.project import load_project
from qcs.core.physics.hamiltonian import HamiltonianSpec, build_hamiltonian, preview_terms
from qcs.core.sim.service import BasisResult, SimResult
from qcs.core.viz import quantum_plots as plots
from qcs.core.viz.figures import histogram_figure, statevector_figure

TOKENS = build_tokens("light")
DATA = Path(__file__).resolve().parents[1] / "data" / "projects"


def test_labels_put_q0_on_the_left() -> None:
    # Qiskit 的索引 1 是 q0=1、q1=0、q2=0：介面寫成 100
    assert bitorder.label(1, 3) == "100"
    assert bitorder.index_of("100") == 1
    assert bitorder.to_display("001") == "100"  # Qiskit 字串 → 介面字串
    assert bitorder.from_display("100") == "001"
    assert bitorder.label(0, 0) == ""


def test_counts_keep_their_totals_and_merge_register_spaces() -> None:
    shown = bitorder.display_counts({"01": 3, "0 1": 2, "10": 5})
    assert shown == {"10": 5, "01": 5}


def test_order_is_its_own_inverse() -> None:
    for n in range(5):
        o = bitorder.order(n)
        assert sorted(o) == list(range(2**n))
        assert np.array_equal(o[o], np.arange(2**n))


@pytest.mark.parametrize("n", [0, 1, 3, 6, 9, 12, 22])
def test_preview_order_matches_bit_labels_without_changing_the_cached_array(n) -> None:
    order = bitorder.order(n)
    assert order.shape == (1 << n,) and not order.flags.writeable
    # 小向量逐項比，最大向量則跨越低位和高位的分界。
    sample = range(1 << n) if n <= 12 else (0, 1, 2, 63, 64, 1 << 21, (1 << 22) - 1, 1234567)
    for i in sample:
        expected = int(format(i, f"0{n}b")[::-1], 2)
        assert order[i] == expected and order[expected] == i


def test_vector_and_matrix_follow_the_display_order() -> None:
    qc = QuantumCircuit(2)
    qc.x(0)  # q0=1、q1=0：介面寫成 |10⟩
    psi = Statevector(qc).data
    shown = bitorder.vector(psi)
    assert abs(shown[int("10", 2)]) == pytest.approx(1)
    # CX（控制 q0、目標 q1）在介面順序下就是教科書的 CNOT 矩陣
    cx = QuantumCircuit(2)
    cx.cx(0, 1)
    textbook = np.array([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1], [0, 0, 1, 0]])
    assert np.allclose(bitorder.matrix(Operator(cx)), textbook)


def test_pauli_text_is_read_with_q0_on_the_left() -> None:
    terms = parse_terms("XZI", 3)
    assert [t.label for t in terms] == ["IZX"]  # Qiskit 字串：q0 在右
    op = SparsePauliOp.from_list([(terms[0].label, 1.0)])
    qc = QuantumCircuit(3)
    qc.h(0)  # q0 是 |+⟩，X 的期望值 1；q1 是 |0⟩，Z 的期望值 1
    assert Statevector(qc).expectation_value(op).real == pytest.approx(1)


def test_hamiltonian_words_and_indexed_sites_agree() -> None:
    word = build_hamiltonian(HamiltonianSpec("custom", 3, expression="-ZZI"))
    indexed = build_hamiltonian(HamiltonianSpec("custom", 3, expression="-Z_0 Z_1"))
    assert word.equiv(indexed)
    assert [
        label for label, _ in preview_terms(HamiltonianSpec("custom", 3, expression="ZII"))
    ] == ["IIZ"]


def test_breakpoint_and_assertion_bits_put_q0_on_the_left() -> None:
    qc = QuantumCircuit(2)
    qc.x(0)
    psi = Statevector(qc).data
    cond = checks.parse_condition("P(|10⟩) > 0.5", 2)
    assert bitorder.index_of(cond.bits) == 1
    expected = checks.parse_state("|10⟩", 2)
    assert abs(np.vdot(expected, psi)) == pytest.approx(1)


def test_ket_terms_and_basis_labels_put_q0_on_the_left() -> None:
    qc = QuantumCircuit(3)
    qc.x(0)
    terms = plots.ket_terms(Statevector(qc))
    assert [t.ket for t in terms] == ["100"]
    assert terms[0].index == 1  # 索引仍是 Qiskit 狀態向量的索引


def test_figures_show_display_order() -> None:
    qc = QuantumCircuit(2)
    qc.x(0)
    fig = statevector_figure(Statevector(qc).data, TOKENS)
    indices, amplitudes, _n = fig._qcs_amplitudes  # 依介面順序；indices[k] 就是介面字串的二進位
    assert format(indices[np.argmax(np.abs(amplitudes))], "02b") == "10"
    # Qiskit 的計數 "01" 是 q0=1：長條畫在介面的 10 上
    ax = histogram_figure({"run": {"01": 7}}, 2, TOKENS).axes[0]
    labels = [t.get_text() for t in ax.get_xticklabels()]
    heights = {labels[round(p.get_x() + p.get_width() / 2)]: p.get_height() for p in ax.patches}
    assert heights["10"] == 7 and heights["01"] == 0


def test_ibm_counts_and_simulator_counts_show_the_same_way() -> None:
    # 硬體與模擬器都回傳 Qiskit 慣例的計數；兩者走同一個轉換，顯示一定一致
    hardware = {"01": 500, "11": 524}
    simulator = {"0 1": 500, "1 1": 524}
    assert bitorder.display_counts(hardware) == bitorder.display_counts(simulator)


def test_old_projects_keep_their_meaning() -> None:
    project = load_project(DATA / "v7_bit_order.qcs")
    # 舊檔案裡的 P(|01⟩) 是 q0=1；新的寫法是 |10⟩
    assert project.inspector.breakpoints[0].text == "P(|10⟩) > 0.5"
    assert project.inspector.assertions[0].expected == "|10⟩"
    assert project.hamiltonian.expression == "-IZ + 0.5*X_1"
    # 舊的 ZI 是 q1 做 Z（那時最右邊是 q0）
    old = build_hamiltonian(HamiltonianSpec("custom", 2, expression="-Z_1 + 0.5*X_1"))
    assert build_hamiltonian(project.hamiltonian).equiv(old)


def test_migration_leaves_other_text_alone() -> None:
    data = {
        "format_version": 7,
        "inspector": {
            "breakpoints": [{"text": "r_0 < 0.5"}, {"text": "P(110) > 0.1"}],
            "assertions": [{"expected": "(\\ket{01} + i|110⟩)/sqrt(2)"}],
        },
        "hamiltonian": {"expression": "-1.5*ZZ - Z_0 X_1 + pi*XI"},
    }
    out = migrate(data)
    assert out["format_version"] == CURRENT_VERSION
    assert [b["text"] for b in out["inspector"]["breakpoints"]] == ["r_0 < 0.5", "P(011) > 0.1"]
    assert out["inspector"]["assertions"][0]["expected"] == "(\\ket{10} + i|011⟩)/sqrt(2)"
    assert out["hamiltonian"]["expression"] == "-1.5*ZZ - Z_0 X_1 + pi*IX"


def test_csv_export_uses_display_order() -> None:
    basis = BasisResult("Z", {"001": 10}, None, 1.0, None, None)
    result = SimResult(1, 3, 10, 7, False, None, None, bases={"Z": basis})
    rows = numbers_rows(result)
    assert any("100" in row[0] for row in rows)
    assert not any("001" in row[0] for row in rows)
