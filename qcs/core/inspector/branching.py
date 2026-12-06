"""條件閘（if_test）的逐步整體態：依古典位元的值分支、加權後相加。

條件閘取決於測量結果，所以只靠量子態不夠，要連古典暫存器一起追蹤。做法是「分支」：
- 每個分支是（古典位元的值）→（未正規化的密度矩陣 ρ_b，它的跡 = 這個分支發生的機率）。
- 測量：每個分支依結果 0／1 各分出一個（投影 PρP），並把結果寫進古典位元；古典位元值相同的分支合併。
- 條件閘：只作用在「那個古典位元等於條件值」的分支。
- 其他閘、重置：作用在每個分支。
- 每一步顯示的整體態 = 所有分支相加（跡 = 1）。

分支數 ≤ 2^(用到的古典位元數)，所以限制古典位元數與量子位元數（密度矩陣 4ⁿ）。
理想用 qiskit.quantum_info 的 DensityMatrix.evolve；雜訊用 Aer 密度矩陣法**一次一個閘**：
先 set_density_matrix（把分支的態正規化放進去），跑這個閘（套雜訊的方式和整條電路的雜訊路徑
完全一樣：同一個 NoiseModel、lower_for_noise、optimization_level=0），再 save_density_matrix，
最後乘回分支的機率。測量與重置本身不套閘的雜訊（和沒有條件時的雜訊路徑一致）。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from qcs.core.model.circuit import CircuitModel, Operation

MAX_BRANCH_QUBITS = 8
MAX_BRANCH_CLBITS = 6
PRUNE = 1e-15  # 機率小於這個的分支丟掉

Applier = Callable[[np.ndarray, Operation], np.ndarray]


def branching_supported(model: CircuitModel) -> bool:
    """有條件閘、而且位元數夠小可以分支時才走這條路。"""
    bits = {c for op in model.operations for c in op.clbits}
    bits |= {op.condition[0] for op in model.operations if op.condition is not None}
    return model.num_qubits <= MAX_BRANCH_QUBITS and len(bits) <= MAX_BRANCH_CLBITS


def has_condition(model: CircuitModel) -> bool:
    return any(op.condition is not None for op in model.operations)


def _project(rho: np.ndarray, n: int, qubit: int, outcome: int) -> np.ndarray:
    """投影到「這個位元 = outcome」：PρP（未正規化，跡 = 機率）。"""
    t = rho.reshape([2] * (2 * n))
    keep = [slice(None)] * (2 * n)
    keep[n - 1 - qubit] = outcome  # 列軸
    keep[2 * n - 1 - qubit] = outcome  # 行軸
    out = np.zeros_like(t)
    out[tuple(keep)] = t[tuple(keep)]
    return out.reshape(rho.shape)


def _reset(rho: np.ndarray, n: int, qubit: int) -> np.ndarray:
    """重置到 |0⟩：P₀ρP₀ + |0⟩⟨1|ρ|1⟩⟨0|。"""
    p0 = _project(rho, n, qubit, 0)
    t = rho.reshape([2] * (2 * n))
    src = [slice(None)] * (2 * n)
    src[n - 1 - qubit] = 1
    src[2 * n - 1 - qubit] = 1
    dst = [slice(None)] * (2 * n)
    dst[n - 1 - qubit] = 0
    dst[2 * n - 1 - qubit] = 0
    moved = np.zeros_like(t)
    moved[tuple(dst)] = t[tuple(src)]
    return p0 + moved.reshape(rho.shape)


def run_branching(
    n: int,
    ops: list[Operation],
    applier: Applier,
    cancelled: Callable[[], bool] | None = None,
) -> list[np.ndarray]:
    """第 0～len(ops) 步的整體態（密度矩陣）。applier 把一個閘作用在一個（未正規化的）ρ 上。"""
    rho0 = np.zeros((2**n, 2**n), dtype=complex)
    rho0[0, 0] = 1.0
    branches: dict[int, np.ndarray] = {0: rho0}
    states = [rho0]
    for op in ops:
        if cancelled is not None and cancelled():
            from qcs.core.inspector.timeline import TimelineCancelled

            raise TimelineCancelled
        if op.gate == "barrier":
            pass
        elif op.gate == "measure":
            q, c = op.qubits[0], op.clbits[0]
            merged: dict[int, np.ndarray] = {}
            for key, rho in branches.items():
                for outcome in (0, 1):
                    piece = _project(rho, n, q, outcome)
                    if np.real(np.trace(piece)) < PRUNE:
                        continue
                    new_key = (key & ~(1 << c)) | (outcome << c)
                    merged[new_key] = merged.get(new_key, 0) + piece
            branches = merged
        else:
            cond = op.condition
            for key in list(branches):
                if cond is not None and ((key >> cond[0]) & 1) != cond[1]:
                    continue  # 這個分支的條件不成立：閘不執行
                if op.gate == "reset":
                    branches[key] = _reset(branches[key], n, op.qubits[0])
                else:
                    branches[key] = applier(branches[key], op)
        total = sum(branches.values())
        states.append(np.asarray(total))
    return states


def ideal_applier(model: CircuitModel) -> Applier:
    from qiskit.quantum_info import DensityMatrix

    from qcs.core.inspector.timeline import _Evolver

    evolver = _Evolver(model)

    def apply(rho: np.ndarray, op: Operation) -> np.ndarray:
        return np.asarray(DensityMatrix(rho).evolve(evolver.circuit(op)).data)

    return apply


def noisy_applier(model: CircuitModel, noise_model: Any) -> Applier:
    """一次一個閘的雜訊路徑（見模組說明）。"""
    from qiskit import QuantumCircuit, transpile
    from qiskit.quantum_info import DensityMatrix
    from qiskit_aer import AerSimulator

    from qcs.core.convert import lower_for_noise
    from qcs.core.convert.to_qiskit import aer_unsupported_gates
    from qcs.core.inspector.timeline import _Evolver

    n = model.num_qubits
    evolver = _Evolver(model)
    replace = aer_unsupported_gates("density_matrix")
    sim = AerSimulator(method="density_matrix", noise_model=noise_model)

    def apply(rho: np.ndarray, op: Operation) -> np.ndarray:
        weight = float(np.real(np.trace(rho)))
        if weight < PRUNE:
            return rho
        qc = QuantumCircuit(n)
        qc.set_density_matrix(DensityMatrix(rho / weight))
        qc.compose(
            lower_for_noise(evolver.circuit(op), replace), qubits=list(range(n)), inplace=True
        )
        qc.save_density_matrix()
        out = sim.run(transpile(qc, sim, optimization_level=0)).result().data()["density_matrix"]
        return weight * np.asarray(getattr(out, "data", out))

    return apply
