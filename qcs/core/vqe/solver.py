"""以無抽樣期望值與多起點最佳化求變分基態。

L-BFGS-B 用解析梯度（`energy.py` 的伴隨法），一次評估就同時得到能量和整組梯度；
COBYLA 不用梯度，每次評估只算能量。

HVA 的第一個起點照絕熱演化排角度（`_annealing_start`），其餘起點由種子隨機產生。"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from qcs.core.messages import lmsg
from qcs.core.vqe.ansatz import MAX_VQE_QUBITS, AnsatzKind, chain_pairs, make_ansatz

if TYPE_CHECKING:
    import numpy as np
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


# HVA 第一個起點每層的演化時間（以橫場、耦合中較大的為能量單位）。0.2～0.8 都找得到同樣低的能量，
# 1.0 開始會掉進別的極小值（n = 2～8、1～5 層、h/J = 0.2～5 共 54 組實測）。
ANNEALING_STEP = 0.6


def _ising_part(operator: SparsePauliOp, pairs: list[tuple[int, int]]) -> tuple[float, float]:
    """哈密頓量裡和 HVA 同形的部分：X 項與相鄰 ZZ 項的平均係數，以最大的係數為單位。"""
    import numpy as np

    coeffs = operator.coeffs.real / (np.max(np.abs(operator.coeffs.real)) or 1.0)
    found: dict[tuple, float] = {}
    for x, z, coeff in zip(operator.paulis.x, operator.paulis.z, coeffs, strict=True):
        key = tuple(np.flatnonzero(x)), tuple(np.flatnonzero(z))
        found[key] = found.get(key, 0.0) + float(coeff)
    n = operator.num_qubits
    field = math.fsum(found.get(((q,), ()), 0.0) for q in range(n)) / n
    coupling = math.fsum(found.get(((), tuple(sorted(pair))), 0.0) for pair in pairs)
    return field, coupling / max(1, len(pairs))


def _annealing_start(
    names: tuple[str, ...], depth: int, field: float, coupling: float
) -> np.ndarray | None:
    """HVA 的起點：橫場慢慢關掉、耦合慢慢打開，切成 depth 段。

    起始態就是橫場項的基態，照絕熱定理慢慢過渡會停在整個哈密頓量的基態附近，最佳化只要再修一點。
    隨機起點在同樣的額度下常卡在高一倍的局部極小。沒有橫場或沒有耦合時梯度剛好是零，不能用。"""
    import numpy as np

    if not field or not coupling:
        return None
    largest = max(abs(field), abs(coupling))
    angles = {}
    for layer in range(depth):
        done = (layer + 0.5) / depth
        angles[f"gamma_{layer}"] = 2 * ANNEALING_STEP * coupling / largest * done
        angles[f"beta_{layer}"] = 2 * ANNEALING_STEP * field / largest * (1 - done)
    return np.array([angles[name] for name in names])


def run_vqe(
    request: VqeRequest,
    *,
    progress: Callable[[float, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> VqeResult:
    """以態向量算期望值；每次呼叫目標函數都計入上限。"""
    import numpy as np
    from qiskit.quantum_info import SparsePauliOp
    from scipy.optimize import minimize

    from qcs.core.vqe.energy import AnsatzEnergy, parameter_names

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

    field, coupling = _ising_part(operator, chain_pairs(operator.num_qubits, request.periodic))
    model = make_ansatz(
        request.kind,
        operator.num_qubits,
        request.depth,
        periodic=request.periodic,
        minus=field > 0,
    )
    names = parameter_names(model)
    first = (
        _annealing_start(names, request.depth, field, coupling) if request.kind == "hva" else None
    )
    # 常數項不影響最佳參數。若連它一起算，1e8*I + Z 的能量變化會被捨入掉；
    # 純量算符也不能因態的微小範數誤差而低於基態。
    active = np.any(operator.paulis.x | operator.paulis.z, axis=1)
    try:
        offset = math.fsum(float(c) for c in operator.coeffs.real[~active])
    except OverflowError as exc:
        raise ValueError(lmsg("vqe.error.energy")) from exc
    varying = operator[active] if np.any(active) else None
    # 最佳化器的絕對容差不應隨物理能量單位而變；輸出與收斂圖仍保留原單位。
    scale = (float(np.max(np.abs(varying.coeffs.real))) or 1.0) if varying is not None else 1.0
    target = AnsatzEnergy(model, varying) if varying is not None else None
    uses_gradient = request.method == "L-BFGS-B"
    rng = np.random.default_rng(request.seed)
    best_energy = best_varying = math.inf
    best_params = None
    history: list[float] = []
    converged = 0
    total = request.starts * request.evaluations_per_start
    # 每次回報最佳值，避免大量通訊拖慢背景程序。
    tick = max(1, total // 100)

    for start in range(request.starts):
        used = 0

        def objective(values):
            nonlocal best_energy, best_varying, best_params, used
            check_cancel()
            if used >= request.evaluations_per_start:
                raise _BudgetExhausted
            used += 1
            energy, gradient = 0.0, np.zeros(len(names))
            if target is not None:
                if uses_gradient:
                    energy, gradient = target.energy_and_gradient(values)
                else:
                    energy = target.energy(values)
            value = offset + energy
            if not math.isfinite(value):
                raise ValueError(lmsg("vqe.error.energy"))
            if energy < best_varying:
                best_varying = energy
                best_energy, best_params = value, np.array(values, copy=True)
            history.append(best_energy)
            if progress is not None and (len(history) == 1 or len(history) % tick == 0):
                progress(min(0.95, 0.95 * len(history) / total), f"{len(history)},{best_energy!r}")
            return (energy / scale, gradient / scale) if uses_gradient else energy / scale

        if start == 0 and first is not None:
            initial = first
        else:
            initial = rng.uniform(-math.pi, math.pi, len(names))
        options = (
            {"maxfun": request.evaluations_per_start, "ftol": 1e-12, "gtol": 1e-8}
            if uses_gradient
            else {"maxiter": request.evaluations_per_start, "tol": 1e-8}
        )
        try:
            outcome = minimize(
                objective, initial, method=request.method, jac=uses_gradient, options=options
            )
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
        tuple((name, float(v)) for name, v in zip(names, best_params, strict=True)),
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
