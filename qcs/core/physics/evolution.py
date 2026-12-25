"""精確作用在態向量，以及可匯入畫布的 Trotter 電路。"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from qcs.core.messages import lmsg
from qcs.core.physics.exact import _validated, sparse_matrix

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

    import numpy as np
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import SparsePauliOp

    from qcs.core.model import CircuitModel

MAX_EVOLUTION_GATES = 40_000
MAX_TIME_SAMPLES = 201


def _state(operator: SparsePauliOp, state) -> np.ndarray:
    import numpy as np

    data = np.asarray(state, dtype=complex)
    if (
        data.shape != (1 << operator.num_qubits,)
        or not np.all(np.isfinite(data))
        or not np.isclose(np.linalg.norm(data), 1, rtol=0, atol=1e-10)
    ):
        raise ValueError(lmsg("physics.error.state"))
    return data


def evolve_exact(operator: SparsePauliOp, state, time: float) -> np.ndarray:
    from scipy.sparse.linalg import expm_multiply

    if not math.isfinite(time):
        raise ValueError(lmsg("physics.error.time"))
    return expm_multiply((-1j * time) * sparse_matrix(operator), _state(operator, state))


def trotter_circuit(
    operator: SparsePauliOp, time: float, *, steps: int = 8, order: int = 2
) -> QuantumCircuit:
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import PauliEvolutionGate
    from qiskit.synthesis import LieTrotter, SuzukiTrotter

    op = _validated(operator)
    if not math.isfinite(time):
        raise ValueError(lmsg("physics.error.time"))
    if (
        type(steps) is not int
        or not 1 <= steps <= 1024
        or type(order) is not int
        or order not in (1, 2)
        or steps * len(op) * op.num_qubits * 4 * order > MAX_EVOLUTION_GATES
    ):
        raise ValueError(lmsg("physics.error.trotter"))
    qc = QuantumCircuit(op.num_qubits)
    if time == 0 or not op.coeffs.any():
        return qc
    synthesis = LieTrotter(reps=steps) if order == 1 else SuzukiTrotter(order=2, reps=steps)
    qc.append(PauliEvolutionGate(op, time=time, synthesis=synthesis), qc.qubits)
    return qc.decompose()


def model_for_trotter(
    operator: SparsePauliOp, time: float, *, steps: int = 8, order: int = 2
) -> CircuitModel:
    from qiskit import transpile

    from qcs.core.convert.from_qiskit import from_qiskit

    circuit = trotter_circuit(operator, time, steps=steps, order=order)
    simple = transpile(
        circuit, basis_gates=["rz", "rx", "ry", "h", "cx", "s", "sdg"], optimization_level=0
    )
    return from_qiskit(simple).model


def evolution_states(
    operator: SparsePauliOp,
    initial,
    times: Sequence[float],
    *,
    method: str = "exact",
    steps: int = 8,
    cancel=None,
) -> Iterator[np.ndarray]:
    from qiskit.quantum_info import Statevector
    from scipy.sparse.linalg import expm_multiply

    if not 1 <= len(times) <= MAX_TIME_SAMPLES or not all(math.isfinite(t) for t in times):
        raise ValueError(lmsg("physics.error.time"))
    if method not in {"exact", "lie", "suzuki"}:
        raise ValueError(lmsg("physics.error.trotter"))
    initial = _state(operator, initial)
    matrix = sparse_matrix(operator) if method == "exact" else None
    # 精確演化的計算量和走過的時間成正比：從上一個時間點接著走，不必每次都從 t = 0 重算
    previous, reached = initial, 0.0
    for time in times:
        if cancel is not None and cancel():
            raise InterruptedError
        if matrix is None:
            # t=0 也須先驗證算符與步數，不能先交出看似有效的第一筆結果。
            circuit = trotter_circuit(
                operator, time, steps=steps, order=1 if method == "lie" else 2
            )
            yield initial.copy() if time == 0 else Statevector(initial).evolve(circuit).data
            continue
        if abs(time) < abs(time - reached):
            previous, reached = initial, 0.0
        if time != reached:
            previous, reached = expm_multiply(-1j * (time - reached) * matrix, previous), time
        yield previous.copy()


def subsystem_entropy_curve(states: Iterable, subsystem: Sequence[int]) -> np.ndarray:
    """純態時可稱糾纏熵；混態時不能把子系統熵當作糾纏量。"""
    import numpy as np
    from qiskit.quantum_info import Statevector

    from qcs.core.analysis.info import (
        _as_qiskit_state,
        entanglement_entropy,
        num_qubits_of,
        reduced_state,
        von_neumann_entropy,
    )

    values = []
    for state in states:
        source = _as_qiskit_state(state)
        n = num_qubits_of(source)
        if (
            not subsystem
            or len(set(subsystem)) != len(subsystem)
            or any(type(i) is not int or i < 0 or i >= n for i in subsystem)
        ):
            raise ValueError(lmsg("physics.error.subsystem"))
        if isinstance(source, Statevector):
            # 共用函式保留較小的一側，避免為 16 位元純態建立 4¹⁶ 個元素。
            entropy = 0.0 if len(subsystem) == n else entanglement_entropy(source, subsystem)
        else:
            # 混合態不能偷換成補集，S(A) 和 S(B) 一般不相等。
            entropy = von_neumann_entropy(reduced_state(source, subsystem))
        values.append(entropy)
    return np.asarray(values)
