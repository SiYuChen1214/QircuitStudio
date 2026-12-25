"""變分能量與梯度：和 Qiskit 的 Statevector 比對；梯度和 Qiskit 能量的中央差分比對。"""

from __future__ import annotations

import numpy as np
import pytest
from qiskit.quantum_info import SparsePauliOp, Statevector, random_hermitian

from qcs.core.convert import to_qiskit
from qcs.core.physics.hamiltonian import transverse_ising
from qcs.core.vqe.ansatz import make_ansatz
from qcs.core.vqe.energy import AnsatzEnergy
from qcs.core.vqe.solver import VqeRequest, run_vqe


def _qiskit_energy(model, operator, names, values) -> float:
    model.variables.update({name: float(v) for name, v in zip(names, values, strict=True)})
    state = Statevector.from_instruction(to_qiskit(model, for_state=True))
    return float(state.expectation_value(operator).real)


def _random_operator(n: int, seed: int) -> SparsePauliOp:
    """每一種 Pauli 字串都有（含 Y、左右不對稱），位元順序或相位弄錯就會對不上。"""
    matrix = random_hermitian(2**n, seed=seed)
    return SparsePauliOp.from_operator(matrix).simplify()


@pytest.mark.parametrize("kind", ["hea", "hva"])
@pytest.mark.parametrize(
    "n, depth, periodic", [(1, 2, False), (2, 1, False), (3, 2, True), (5, 3, False)]
)
def test_energy_and_gradient_match_qiskit(kind, n, depth, periodic) -> None:
    model = make_ansatz(kind, n, depth, periodic=periodic)
    operator = _random_operator(n, seed=n)
    target = AnsatzEnergy(model, operator)
    symbolic = to_qiskit(model, for_state=True, symbolic=True)
    assert target.names == tuple(p.name for p in symbolic.parameters)
    values = np.random.default_rng(5).uniform(-np.pi, np.pi, len(target.names))
    energy, gradient = target.energy_and_gradient(values)
    assert energy == pytest.approx(_qiskit_energy(model, operator, target.names, values), abs=1e-11)
    assert target.energy(values) == pytest.approx(energy, abs=1e-12)
    step = 1e-5
    for k in range(len(values)):
        plus, minus = values.copy(), values.copy()
        plus[k] += step
        minus[k] -= step
        slope = (
            _qiskit_energy(model, operator, target.names, plus)
            - _qiskit_energy(model, operator, target.names, minus)
        ) / (2 * step)
        assert gradient[k] == pytest.approx(slope, abs=1e-7), target.names[k]


def test_many_parameters_converge_within_the_evaluation_budget() -> None:
    """數值差分每求一次梯度就要「參數個數＋1」次評估：18 個參數、每個起點 600 次，
    四個起點都還沒收斂額度就用完了。"""
    result = run_vqe(VqeRequest(transverse_ising(6), kind="hea", depth=3))
    assert result.converged_starts == 4 and result.evaluations < 1200
    assert result.exact_energy - 1e-9 <= result.energy < -7.16  # 數值差分用完 2400 次時停在 −7.156


def test_one_annealing_start_beats_many_random_ones() -> None:
    """HVA 的第一個起點照「橫場慢慢關、耦合慢慢開」排角度。n = 8、4 層時，
    24 個隨機起點裡最好的相對誤差是 4.1e-3，中位數 6.7e-3。"""
    result = run_vqe(VqeRequest(transverse_ising(8), kind="hva", depth=4, starts=1))
    assert result.relative_error < 2.7e-3
    assert result.converged_starts == 1 and result.evaluations < 150


@pytest.mark.parametrize("kind", ["hva", "hea"])
def test_reversing_the_field_does_not_change_the_ground_energy(kind) -> None:
    """每個位元作用 Z 就把 h 變成 −h，基態能量不變。以前 HVA 仍從 |+…+⟩ 出發，
    那是反向橫場的最高能態，RX 又和它對易，誤差會到三、四成。"""
    plus = run_vqe(VqeRequest(transverse_ising(6, 1.0, 1.0), kind=kind, depth=3))
    minus = run_vqe(VqeRequest(transverse_ising(6, 1.0, -1.0), kind=kind, depth=3))
    assert minus.exact_energy == pytest.approx(plus.exact_energy, abs=1e-9)
    assert minus.energy == pytest.approx(plus.energy, abs=1e-6)


@pytest.mark.parametrize("unit", [1e-300, 1e300])
def test_the_start_does_not_depend_on_the_energy_unit(unit) -> None:
    result = run_vqe(VqeRequest(unit * transverse_ising(3), kind="hva", depth=2, starts=1))
    plain = run_vqe(VqeRequest(transverse_ising(3), kind="hva", depth=2, starts=1))
    assert result.energy / unit == pytest.approx(plain.energy, rel=1e-9)
