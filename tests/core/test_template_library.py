"""範本庫的「原理檢查」：每個範本都要做出它該做的事（結果由 Qiskit／Aer 算出來）。"""

from __future__ import annotations

import math

import numpy as np
import pytest
from qiskit import transpile
from qiskit.circuit.library import HalfAdderGate, QFTGate
from qiskit.quantum_info import Operator, Statevector
from qiskit_aer import AerSimulator

from qcs.core.convert import to_qiskit
from qcs.core.templates import TEMPLATES

SHOTS = 600


def counts(template_id: str, **values: int) -> dict[str, int]:
    model = TEMPLATES.get(template_id).build(values)
    qc = to_qiskit(model)
    sim = AerSimulator(seed_simulator=7)
    return sim.run(transpile(qc, sim, optimization_level=0), shots=SHOTS).result().get_counts()


def probs(template_id: str, **values: int) -> dict[str, float]:
    model = TEMPLATES.get(template_id).build(values)
    sv = Statevector(to_qiskit(model, for_state=True))
    return sv.probabilities_dict()


def test_every_template_builds_with_default_parameters() -> None:
    ids = {t.id for t in TEMPLATES}
    assert {
        "ghz", "w", "superdense", "teleport", "deutsch_jozsa", "bernstein_vazirani",
        "simon", "qft", "iqft", "qpe", "grover", "adder",
    } <= ids  # fmt: skip
    for template in TEMPLATES:
        model = template.build()
        assert model.num_qubits >= 2 and model.operations


@pytest.mark.parametrize("n", [2, 3, 5, 8])
def test_ghz_has_only_all_zeros_and_all_ones(n: int) -> None:
    p = probs("ghz", n=n)
    assert set(p) == {"0" * n, "1" * n}
    assert all(v == pytest.approx(0.5) for v in p.values())


@pytest.mark.parametrize("n", [2, 3, 4, 6])
def test_w_state_is_equal_superposition_of_single_excitations(n: int) -> None:
    p = probs("w", n=n)
    expected = {format(1 << i, f"0{n}b") for i in range(n)}
    assert set(p) == expected
    assert all(v == pytest.approx(1 / n) for v in p.values())


@pytest.mark.parametrize("n", range(2, 9))
def test_w_state_has_no_relative_phases(n: int) -> None:
    state = Statevector(to_qiskit(TEMPLATES.get("w").build({"n": n})))
    expected = np.zeros(2**n)
    expected[[1 << i for i in range(n)]] = 1 / math.sqrt(n)
    assert np.abs(state.data - expected).max() < 1e-12


@pytest.mark.parametrize(
    ("template_id", "n", "depth"), [("ghz", 10, 6), ("ghz", 5, 4), ("w", 8, 9)]
)
def test_entanglement_spreads_from_the_middle_to_both_sides(
    template_id: str, n: int, depth: int
) -> None:
    """只連相鄰的位元，兩邊同時進行：層數約為一路接到底的一半，含雜訊時保真度較高。"""
    model = TEMPLATES.get(template_id).build({"n": n})
    pairs = [op.qubits for op in model.operations if len(op.qubits) == 2]
    assert all(abs(a - b) == 1 for a, b in pairs)
    assert to_qiskit(model).depth() == depth


@pytest.mark.parametrize("message", [0, 1, 2, 3])
def test_superdense_coding_receives_the_message(message: int) -> None:
    assert counts("superdense", message=message) == {format(message, "02b"): SHOTS}


@pytest.mark.parametrize("angle", [0, 60, 90, 180])
def test_teleportation_restores_the_state(angle: int) -> None:
    result = counts("teleport", angle=angle)
    # 計數字串是 c2c1c0；c2（驗證位元）必須永遠是 0，而 c0、c1 是隨機的修正資訊
    assert all(bits[0] == "0" for bits in result)
    assert len(result) == 4  # 四種測量結果都會出現


@pytest.mark.parametrize("n", [1, 3, 5])
def test_deutsch_jozsa_tells_constant_from_balanced(n: int) -> None:
    assert counts("deutsch_jozsa", n=n, oracle=0) == {"0" * n: SHOTS}
    assert counts("deutsch_jozsa", n=n, oracle=1) == {"0" * n: SHOTS}
    assert counts("deutsch_jozsa", n=n, oracle=2) == {"1" * n: SHOTS}


@pytest.mark.parametrize(("n", "secret"), [(1, 1), (3, 0), (4, 11), (6, 45)])
def test_bernstein_vazirani_finds_the_secret(n: int, secret: int) -> None:
    assert counts("bernstein_vazirani", n=n, secret=secret) == {format(secret, f"0{n}b"): SHOTS}


@pytest.mark.parametrize(("n", "secret"), [(2, 3), (3, 5), (4, 9), (4, 15)])
def test_simon_outcomes_are_orthogonal_to_the_secret(n: int, secret: int) -> None:
    result = counts("simon", n=n, secret=secret)
    for bits in result:
        y = int(bits, 2)
        assert bin(y & secret).count("1") % 2 == 0  # y·s = 0 (mod 2)
    assert len(result) == 2 ** (n - 1)  # 恰好是 2^(n-1) 個合格的 y，次數夠多就都會出現


@pytest.mark.parametrize("n", [2, 3, 4])
def test_qft_matches_qiskit_operator(n: int) -> None:
    model = TEMPLATES.get("qft").build({"n": n, "input": 0})
    assert Operator(to_qiskit(model)).equiv(Operator(QFTGate(n)))


@pytest.mark.parametrize("n", [2, 3, 4])
def test_inverse_qft_matches_qiskit_operator(n: int) -> None:
    model = TEMPLATES.get("iqft").build({"n": n, "input": 0})
    assert Operator(to_qiskit(model)).equiv(Operator(QFTGate(n).inverse()))


def test_qft_then_inverse_qft_returns_the_input_state() -> None:
    forward = to_qiskit(TEMPLATES.get("qft").build({"n": 4, "input": 0}))
    back = to_qiskit(TEMPLATES.get("iqft").build({"n": 4, "input": 0}))
    assert Operator(forward).compose(Operator(back)).equiv(Operator(np.eye(16)))


@pytest.mark.parametrize(("m", "phase"), [(2, 1), (3, 3), (3, 7), (4, 9), (5, 0)])
def test_qpe_reads_out_the_exact_phase(m: int, phase: int) -> None:
    assert counts("qpe", m=m, phase=phase) == {format(phase, f"0{m}b"): SHOTS}


def test_qpe_does_not_swap_the_counting_qubits() -> None:
    """受控閘反過來接，逆 QFT 就不必先交換位元；每個交換閘要三個 CNOT。"""
    gates = [op.gate for op in TEMPLATES.get("qpe").build({"m": 6, "phase": 45}).operations]
    assert "swap" not in gates
    assert gates.count("cp") == 6 + 15


@pytest.mark.parametrize(("n", "target"), [(2, 0), (2, 3), (3, 5), (4, 9), (5, 17), (6, 40)])
def test_grover_finds_the_target_with_high_probability(n: int, target: int) -> None:
    p = probs("grover", n=n, target=target)
    assert p[format(target, f"0{n}b")] > 0.9


def test_grover_with_one_iteration_is_worse_than_optimal_for_five_qubits() -> None:
    best = probs("grover", n=5, target=3)["00011"]
    one = probs("grover", n=5, target=3, iterations=1)["00011"]
    assert best > 0.9 and one < best


def test_grover_rejects_a_target_that_does_not_fit() -> None:
    with pytest.raises(ValueError, match="目標"):
        TEMPLATES.get("grover").build({"n": 3, "target": 8})


@pytest.mark.parametrize("n", [1, 2, 3])
def test_adder_adds_every_pair(n: int) -> None:
    for a in range(2**n):
        for b in range(2**n):
            p = probs("adder", n=n, a=a, b=b)
            assert list(p.values()) == [pytest.approx(1.0)]  # 結果是確定的
            # 測量只讀 b 暫存器（n+1 位元）；用計數確認它等於 a+b
    for a, b in ((0, 0), (1, 1), (3, 3), (2, 3)):
        if a < 2**n and b < 2**n:
            assert counts("adder", n=n, a=a, b=b) == {format(a + b, f"0{n + 1}b"): SHOTS}


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_adder_is_the_one_qiskit_builds(n: int) -> None:
    """不需要另外的進位位元；整個矩陣都和 Qiskit 相同，所以疊加態的輸入也加得對。"""
    model = TEMPLATES.get("adder").build({"n": n, "a": 0, "b": 0})
    assert model.num_qubits == 2 * n + 1
    assert Operator(to_qiskit(model, for_state=True)).equiv(Operator(HalfAdderGate(n)))


def test_adder_with_four_bits() -> None:
    assert counts("adder", n=4, a=15, b=15) == {"11110": SHOTS}


def test_parameter_validation_gives_plain_messages() -> None:
    with pytest.raises(ValueError, match="之間"):
        TEMPLATES.get("ghz").build({"n": 1})
    with pytest.raises(ValueError, match="不在選項"):
        TEMPLATES.get("deutsch_jozsa").build({"oracle": 7})
    with pytest.raises(ValueError, match="之間"):
        TEMPLATES.get("simon").build({"n": 3, "secret": 0})
    with pytest.raises(ValueError, match="秘密字串"):
        TEMPLATES.get("bernstein_vazirani").build({"n": 2, "secret": 5})


def test_angles_are_written_with_full_precision() -> None:
    model = TEMPLATES.get("w").build({"n": 3})
    cry = next(o for o in model.operations if o.gate == "cry")
    assert float(cry.params[0]) == pytest.approx(2 * math.acos(math.sqrt(1 / 3)), abs=1e-15)
