"""限制配置大小的稠密／稀疏精確光譜與熱態。"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from qcs.core.messages import lmsg
from qcs.core.physics.hamiltonian import build_hamiltonian

if TYPE_CHECKING:
    import numpy as np
    from qiskit.quantum_info import SparsePauliOp

    from qcs.core.physics.hamiltonian import HamiltonianSpec

MAX_DENSE_QUBITS = 10
MAX_SPARSE_QUBITS = 16
MAX_SPARSE_ENTRIES = 5_000_000
MAX_LEVELS = 24


@dataclass(frozen=True)
class GroundState:
    energy: float
    gap: float
    state: np.ndarray


def _validated(operator: SparsePauliOp) -> SparsePauliOp:
    import numpy as np

    if not 1 <= operator.num_qubits <= MAX_SPARSE_QUBITS:
        raise ValueError(lmsg("physics.error.size", limit=MAX_SPARSE_QUBITS))
    if not np.all(np.isfinite(operator.coeffs)):
        raise ValueError(lmsg("physics.error.coeff"))
    op = operator.simplify(atol=0, rtol=0)
    if not np.all(np.isfinite(op.coeffs)) or np.any(op.coeffs.imag != 0):
        raise ValueError(lmsg("physics.error.hermitian"))
    return op


def sparse_matrix(operator: SparsePauliOp):
    op = _validated(operator)
    if len(op) * (1 << op.num_qubits) > MAX_SPARSE_ENTRIES:
        raise ValueError(lmsg("physics.error.resources"))
    return op.to_matrix(sparse=True)


def _split_identity(operator: SparsePauliOp) -> tuple[SparsePauliOp, float]:
    """只供能譜與熱態使用：演化算符仍要保留常數項造成的全域相位。"""
    import numpy as np

    op = _validated(operator)
    active = np.any(op.paulis.x | op.paulis.z, axis=1)
    if np.all(active):
        return op, 0.0
    # simplify 已合併同一個 Pauli 字串。純常數保留原來的量子位元數和簡併度。
    offset = float(op.coeffs.real[~active][0])
    return (op[active] if np.any(active) else op * 0.0), offset


def lowest_eigenpairs(
    operator: SparsePauliOp, k: int = 2, *, method: str = "auto"
) -> tuple[np.ndarray, np.ndarray]:
    """絕對能量仍受浮點數間距限制；基態能隙請用 ground_state 的 gap。"""
    op, offset = _split_identity(operator)
    values, vectors = _solve_eigenpairs(op, k, method)
    return values + offset, vectors


def _solve_eigenpairs(op: SparsePauliOp, k: int, method: str) -> tuple[np.ndarray, np.ndarray]:
    import numpy as np
    from scipy.linalg import eigh
    from scipy.sparse.linalg import ArpackError, LinearOperator, eigsh

    dim = 1 << op.num_qubits
    if type(k) is not int or not 1 <= k <= dim or method not in ("auto", "dense", "sparse"):
        raise ValueError(lmsg("physics.error.levels", limit=dim))
    dense = method == "dense" or (method == "auto" and op.num_qubits <= 8) or k >= dim - 1
    if dense:
        if op.num_qubits > MAX_DENSE_QUBITS:
            raise ValueError(lmsg("physics.error.size", limit=MAX_DENSE_QUBITS))
        return eigh(op.to_matrix(), subset_by_index=(0, k - 1))
    if k > MAX_LEVELS:
        raise ValueError(lmsg("physics.error.levels", limit=MAX_LEVELS))
    matrix = sparse_matrix(op)
    diagonal = matrix.diagonal()
    # ARPACK 無法可靠分辨零矩陣或完全簡併的對角光譜。
    rows, cols = matrix.nonzero()
    if np.array_equal(rows, cols):
        order = np.argsort(diagonal.real, kind="stable")[:k]
        # 每一欄都是可直接交給 Qiskit 的連續狀態向量。
        vectors = np.zeros((dim, k), dtype=complex, order="F")
        vectors[order, np.arange(k)] = 1
        return diagonal.real[order], vectors
    # ARPACK 一次求 k 個值可能會跳過同一能階中的獨立本徵態。例如 n=9 的
    # 週期團簇模型，第三個能階會少算一個。逐一移走已求出的方向，保持重數；
    # 不建立稠密投影矩陣。先縮放至光譜位於 [-1, 1]，移動 +3 即足夠。
    scale = float(np.sum(np.abs(op.coeffs)))
    if not math.isfinite(scale) or scale == 0:
        raise ValueError(lmsg("physics.error.coeff"))
    if not np.any(matrix.data.imag):
        matrix = matrix.real
    matrix = matrix / scale
    basis = np.empty((dim, k), dtype=matrix.dtype, order="F")
    values = np.empty(k)
    rng = np.random.default_rng(0)
    for i in range(k):
        found = basis[:, :i]
        adjoint = found.conj().T

        def shifted(x, previous=found, project=adjoint):
            return matrix @ x + 3 * (previous @ (project @ x))

        shifted_matrix = LinearOperator(matrix.shape, shifted, dtype=matrix.dtype) if i else matrix
        start = rng.normal(size=dim)
        if np.iscomplexobj(matrix.data):
            start = start + 1j * rng.normal(size=dim)
        try:
            _, vectors = eigsh(shifted_matrix, k=1, which="SA", v0=start, tol=1e-12)
        except ArpackError as exc:
            raise ValueError(lmsg("physics.error.convergence")) from exc
        vector = vectors[:, 0]
        if i:
            vector -= found @ (adjoint @ vector)
        basis[:, i] = vector / np.linalg.norm(vector)
        values[i] = np.vdot(basis[:, i], matrix @ basis[:, i]).real * scale
    order = np.argsort(values)
    return values[order], basis[:, order]


def ground_energy(operator: SparsePauliOp) -> float:
    return float(lowest_eigenpairs(operator, 1)[0][0])


def ground_state(operator: SparsePauliOp, *, method: str = "auto") -> GroundState:
    op, offset = _split_identity(operator)
    values, vectors = _solve_eigenpairs(op, 2, method)
    # 先算能隙再加回基準能量，否則兩個絕對能量可能已捨入成同一個值。
    return GroundState(float(values[0]) + offset, float(values[1] - values[0]), vectors[:, 0])


def gibbs_state(operator: SparsePauliOp, beta: float) -> np.ndarray:
    import numpy as np
    from scipy.linalg import eigh

    op, _ = _split_identity(operator)
    if op.num_qubits > MAX_DENSE_QUBITS:
        raise ValueError(lmsg("physics.error.size", limit=MAX_DENSE_QUBITS))
    if not math.isfinite(beta):
        raise ValueError(lmsg("physics.error.coeff"))
    energies, vectors = eigh(op.to_matrix())
    with np.errstate(over="ignore", under="ignore"):
        reference = energies[0] if beta >= 0 else energies[-1]
        weights = np.exp(-beta * (energies - reference))
    return (vectors * (weights / weights.sum())) @ vectors.conj().T


def expectation(operator: SparsePauliOp, state) -> float:
    from qcs.core.analysis.info import _as_qiskit_state

    return float(_as_qiskit_state(state).expectation_value(_validated(operator)).real)


def level_scan(spec: HamiltonianSpec, parameter: str, values, k: int, *, cancel=None) -> np.ndarray:
    import numpy as np

    if (
        parameter not in {"J", "h", "g"}
        or spec.kind == "custom"
        or (parameter == "g" and spec.kind == "transverse")
    ):
        raise ValueError(lmsg("physics.error.scan"))
    values = list(values)
    if not 1 <= len(values) <= 201 or type(k) is not int or not 1 <= k <= MAX_LEVELS:
        raise ValueError(lmsg("physics.error.levels", limit=MAX_LEVELS))
    energies = []
    for value in values:
        if cancel is not None and cancel():
            raise InterruptedError
        energies.append(
            lowest_eigenpairs(build_hamiltonian(replace(spec, **{parameter: float(value)})), k)[0]
        )
    return np.array(energies)
