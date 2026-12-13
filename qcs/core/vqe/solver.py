"""以無抽樣期望值與多起點最佳化求變分基態。"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from qcs.core.convert import to_qiskit
from qcs.core.messages import lmsg
from qcs.core.vqe.ansatz import MAX_VQE_QUBITS, AnsatzKind, make_ansatz

if TYPE_CHECKING:
    from qiskit.quantum_info import SparsePauliOp

    from qcs.core.physics.hamiltonian import HamiltonianSpec

Method = Literal["L-BFGS-B", "COBYLA"]
MAX_EVALUATIONS = 50_000
MAX_RESTARTS = 12


class VqeCancelled(Exception):
    """取消本次求解。"""


class _BudgetExhausted(Exception):
    pass


@dataclass(frozen=True)
class VqeRequest:
    operator: SparsePauliOp
    kind: AnsatzKind = "hva"
    depth: int = 2
    periodic: bool = False
    method: Method = "L-BFGS-B"
    seed: int = 7
    starts: int = 4
    evaluations_per_start: int = 600
    compare_exact: bool = True


@dataclass(frozen=True)
class VqeResult:
    energy: float
    exact_energy: float | None
    absolute_error: float | None
    relative_error: float | None
    parameters: tuple[tuple[str, float], ...]
    history: tuple[float, ...]
    evaluations: int
    converged_starts: int
    exact_unavailable: str | None = None
    energy_difference: float | None = None  # 有符號 ΔE，不能從捨入後的絕對能量重算。


def run_vqe(
    request: VqeRequest,
    *,
    progress: Callable[[float, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> VqeResult:
    """以 Statevector 算期望值；每次呼叫目標函數都計入上限。"""
    import numpy as np
    from qiskit.quantum_info import SparsePauliOp, Statevector
    from scipy.optimize import minimize

    def check_cancel() -> None:
        if cancelled is not None and cancelled():
            raise VqeCancelled

    check_cancel()
    operator = request.operator
    if (
        not isinstance(operator, SparsePauliOp)
        or not 1 <= operator.num_qubits <= MAX_VQE_QUBITS
        or not 1 <= len(operator.coeffs) <= 4096
    ):
        raise ValueError(lmsg("vqe.error.operator", qubits=MAX_VQE_QUBITS))
    try:
        valid = np.all(np.isfinite(operator.coeffs)) and np.all(operator.coeffs.imag == 0)
    except TypeError:
        valid = False
    if not valid:
        raise ValueError(lmsg("vqe.error.hermitian"))
    if request.method not in ("L-BFGS-B", "COBYLA"):
        raise ValueError(lmsg("vqe.error.method"))
    if (
        type(request.seed) is not int
        or not 0 <= request.seed <= 2**32 - 1
        or type(request.starts) is not int
        or type(request.evaluations_per_start) is not int
        or not 1 <= request.starts <= MAX_RESTARTS
        or request.evaluations_per_start < 1
        or request.starts * request.evaluations_per_start > MAX_EVALUATIONS
    ):
        raise ValueError(lmsg("vqe.error.budget", starts=MAX_RESTARTS, count=MAX_EVALUATIONS))

    model = make_ansatz(request.kind, operator.num_qubits, request.depth, periodic=request.periodic)
    circuit = to_qiskit(model, for_state=True, symbolic=True)
    params = tuple(circuit.parameters)
    # 常數項不影響最佳參數。若連它一起微分，1e8*I + Z 的數值梯度
    # 會被捨入成零；純量算符也不能因態的微小範數誤差而低於基態。
    active = np.any(operator.paulis.x | operator.paulis.z, axis=1)
    try:
        offset = math.fsum(float(c) for c in operator.coeffs.real[~active])
    except OverflowError as exc:
        raise ValueError(lmsg("vqe.error.energy")) from exc
    varying = operator[active] if np.any(active) else None
    # 最佳化器的絕對容差不應隨物理能量單位而變；輸出與收斂圖仍保留原單位。
    scale = (float(np.max(np.abs(varying.coeffs.real))) or 1.0) if varying is not None else 1.0
    rng = np.random.default_rng(request.seed)
    best_energy = best_varying = math.inf
    best_params = None
    history: list[float] = []
    converged = 0
    total = request.starts * request.evaluations_per_start
    # 每次回報最佳值，避免大量通訊拖慢背景程序。
    tick = max(1, total // 100)

    for _ in range(request.starts):
        used = 0

        def objective(values):
            nonlocal best_energy, best_varying, best_params, used
            check_cancel()
            if used >= request.evaluations_per_start:
                raise _BudgetExhausted
            used += 1
            energy = 0.0
            if varying is not None:
                bound = circuit.assign_parameters(dict(zip(params, values, strict=True)))
                energy = float(Statevector.from_instruction(bound).expectation_value(varying).real)
            value = offset + energy
            if not math.isfinite(value):
                raise ValueError(lmsg("vqe.error.energy"))
            if energy < best_varying:
                best_varying = energy
                best_energy, best_params = value, np.array(values, copy=True)
            history.append(best_energy)
            if progress is not None and (len(history) == 1 or len(history) % tick == 0):
                progress(min(0.95, 0.95 * len(history) / total), f"{len(history)},{best_energy!r}")
            return energy / scale

        initial = rng.uniform(-math.pi, math.pi, len(params))
        options = (
            {"maxfun": request.evaluations_per_start, "ftol": 1e-12, "gtol": 1e-8}
            if request.method == "L-BFGS-B"
            else {"maxiter": request.evaluations_per_start, "tol": 1e-8}
        )
        try:
            outcome = minimize(objective, initial, method=request.method, options=options)
            converged += int(outcome.success)
        except _BudgetExhausted:
            pass

    check_cancel()
    exact = None
    error = None
    exact_unavailable = None
    if request.compare_exact:
        from qcs.core.physics.exact import MAX_SPARSE_QUBITS, ground_energy

        if operator.num_qubits <= MAX_SPARSE_QUBITS:
            if progress is not None:
                progress(0.96, f"{len(history)},{best_energy!r}")
            try:
                # 常數偏移不改變能量差。在加回偏移前做減法，避免兩個絕對能量
                # 四捨五入為同一值，例如 |+⟩ 對 1e17*I + Z 的 ΔE 仍是 1。
                reference = ground_energy(varying) if varying is not None else 0.0
                ref = offset + reference
                if not math.isfinite(ref):
                    raise ValueError(lmsg("vqe.error.energy"))
                exact = ref
                error = best_varying - reference
            except (ValueError, MemoryError) as exc:
                # 精確法可能超過稀疏記憶體上限，仍保留成功的 VQE。
                exact_unavailable = str(exc)
    check_cancel()
    assert best_params is not None
    # 例如 I-X 的零基態可能由 LAPACK 回傳為 2e-17。係數相對尺度
    # 才能辨認這種捨入殘差，又不會把 1e-25 * Z 的基態也視為零。
    floor = math.fsum(64 * math.ulp(1.0) * abs(float(c)) for c in operator.coeffs.real)
    relative = None if error is None or abs(exact) <= floor else abs(error / exact)
    if progress is not None:
        progress(1.0, f"{len(history)},{best_energy!r}")
    return VqeResult(
        best_energy,
        exact,
        None if error is None else abs(error),
        relative,
        tuple((p.name, float(v)) for p, v in zip(params, best_params, strict=True)),
        tuple(history),
        len(history),
        converged,
        exact_unavailable,
        energy_difference=error,
    )


@dataclass(frozen=True)
class VqeInput:
    qubits: int
    J: float
    h: float
    expression: str = ""
    kind: AnsatzKind = "hva"
    depth: int = 2
    periodic: bool = False
    method: Method = "L-BFGS-B"
    seed: int = 7
    starts: int = 4
    compare_exact: bool = True
    project_spec: HamiltonianSpec | None = None


def run_vqe_input(
    inputs: VqeInput, *, progress: Callable[[float, str], None] | None = None
) -> VqeResult:
    """由尚未載入引擎的 GUI 傳入普通資料，在子程序建構算符。"""
    from qcs.core.physics.hamiltonian import HamiltonianSpec, build_hamiltonian

    expression = inputs.expression.strip().replace("−", "-")
    spec = inputs.project_spec or HamiltonianSpec(
        kind="custom" if expression else "transverse",
        qubits=inputs.qubits,
        J=inputs.J,
        h=inputs.h,
        periodic=inputs.periodic,
        expression=expression,
    )
    operator = build_hamiltonian(spec, limit=MAX_VQE_QUBITS)
    return run_vqe(
        VqeRequest(
            operator,
            kind=inputs.kind,
            depth=inputs.depth,
            periodic=spec.periodic,
            method=inputs.method,
            seed=inputs.seed,
            starts=inputs.starts,
            compare_exact=inputs.compare_exact,
        ),
        progress=progress,
    )
