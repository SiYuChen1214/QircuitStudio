"""Qiskit Aer 矩陣乘積態（MPS）大系統時間演化與局域觀測量。

不自行實作模擬器（鐵則 2）：一律使用 `qiskit_aer.AerSimulator(method="matrix_product_state")`，
並以局域 `save_expectation_value` 計算磁化與能量，不展開 2ⁿ 完整狀態向量。

誠實限制：
- 完整態檢視（狀態向量、密度矩陣、精確子系統熵）仍需完整態模擬。
- Qiskit Aer MPS 不做 DMRG 基態求解，初態僅支援乘積態或電路製備態。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from qcs.core.messages import lmsg
from qcs.core.physics.evolution import MAX_TIME_SAMPLES
from qcs.core.physics.hamiltonian import MAX_MPS_QUBITS, HamiltonianSpec, local_terms
from qcs.core.sim.backends import (
    DEFAULT_MPS_MAX_BOND_DIMENSION,
    DEFAULT_MPS_TRUNCATION_THRESHOLD,
    mps_simulator,
    recount_rewrites,
    run_checked,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    import numpy as np
    from qiskit import QuantumCircuit

MAX_MPS_BOND_DIMENSION = 1024
MAX_MPS_STEPS = 1024


@dataclass(frozen=True)
class MpsOptions:
    max_bond_dimension: int | None = DEFAULT_MPS_MAX_BOND_DIMENSION
    truncation_threshold: float = DEFAULT_MPS_TRUNCATION_THRESHOLD
    trotter_order: int = 2


@dataclass(frozen=True)
class MpsEvolutionResult:
    times: np.ndarray
    magnetization_z: np.ndarray
    energy: np.ndarray
    energy_density: np.ndarray
    site_z: np.ndarray
    qubits: int
    steps: int
    trotter_order: int
    max_bond_dimension: int | None
    truncation_threshold: float
    elapsed: float
    limitations: tuple[str, ...]
    spec: HamiltonianSpec
    initial: str


def mps_limitations() -> tuple[str, ...]:
    """回傳目前環境語系的 MPS 限制說明，供介面與匯出報表共用。"""
    return (
        lmsg("physics.mps.limit.state"),
        lmsg("physics.mps.limit.dmrg"),
    )


def validate_mps_options(options: MpsOptions) -> None:
    chi = options.max_bond_dimension
    if chi is not None and (type(chi) is not int or not 1 <= chi <= MAX_MPS_BOND_DIMENSION):
        raise ValueError(lmsg("physics.error.mps_chi", limit=MAX_MPS_BOND_DIMENSION))
    thresh = options.truncation_threshold
    if type(thresh) not in (float, int) or not math.isfinite(thresh) or not 0.0 <= thresh < 1.0:
        raise ValueError(lmsg("physics.error.mps_truncation"))
    if type(options.trotter_order) is not int or options.trotter_order not in (1, 2):
        raise ValueError(lmsg("physics.error.trotter"))


def _validate_initial(initial: str, qubits: int) -> str:
    if not initial:
        return ""
    if len(initial) != qubits or set(initial) - {"0", "1"}:
        raise ValueError(lmsg("physics.error.state"))
    return initial


def _apply_initial(qc: QuantumCircuit, initial: str) -> None:
    # 介面慣例：位元字串最左邊是 q0（見 docs/CONVENTIONS.md）
    for i, bit in enumerate(initial):
        if bit == "1":
            qc.x(i)


def append_pauli_rotation(
    qc: QuantumCircuit, word: str, sites: Sequence[int], theta: float
) -> None:
    """在電路上施加 exp(-i * (theta / 2) * P)，其中 `word[k]` 作用於 `sites[k]`。"""
    if not sites or theta == 0.0:
        return
    if len(sites) == 1:
        pauli, q = word[0], sites[0]
        if pauli == "X":
            qc.rx(theta, q)
        elif pauli == "Y":
            qc.ry(theta, q)
        elif pauli == "Z":
            qc.rz(theta, q)
        return
    if len(sites) == 2:
        if word == "ZZ":
            qc.rzz(theta, sites[0], sites[1])
            return
        if word == "XX":
            qc.rxx(theta, sites[0], sites[1])
            return
        if word == "YY":
            qc.ryy(theta, sites[0], sites[1])
            return
    for pauli, q in zip(word, sites, strict=True):
        if pauli == "X":
            qc.h(q)
        elif pauli == "Y":
            qc.sdg(q)
            qc.h(q)
    for k in range(len(sites) - 1):
        qc.cx(sites[k], sites[k + 1])
    qc.rz(theta, sites[-1])
    for k in range(len(sites) - 2, -1, -1):
        qc.cx(sites[k], sites[k + 1])
    for pauli, q in zip(word, sites, strict=True):
        if pauli == "X":
            qc.h(q)
        elif pauli == "Y":
            qc.h(q)
            qc.s(q)


def _commuting_run(terms: Sequence[tuple[str, tuple[int, ...], float]]) -> int:
    """從頭開始有幾項彼此都對易。兩個 Pauli 字串在偶數個位置上「都不是 I 且不同」就對易。"""
    group: list[tuple[int, int]] = []
    any_x = any_z = 0
    for count, (word, sites, _coeff) in enumerate(terms):
        x = sum(1 << site for pauli, site in zip(word, sites, strict=True) if pauli != "Z")
        z = sum(1 << site for pauli, site in zip(word, sites, strict=True) if pauli != "X")
        overlaps = x & any_z or z & any_x  # 沒有就一定對易，不必逐項比
        if overlaps and any(((x & b) ^ (z & a)).bit_count() % 2 for a, b in group):
            return count
        group.append((x, z))
        any_x |= x
        any_z |= z
    return len(terms)


def append_trotter_steps(
    qc: QuantumCircuit,
    terms: Sequence[tuple[str, tuple[int, ...], float]],
    dt: float,
    steps: int,
    *,
    order: int = 2,
) -> None:
    """施加 steps 步一階 Lie–Trotter 或二階 Suzuki–Trotter 演化，每步 exp(-i H dt)。

    二階的一步是「正向半步＋反向半步」。頭尾是同一批彼此對易的項，所以上一步的尾和下一步的頭可以
    合成整步，正中間的兩個半步也一樣。結果和逐項寫開完全相同，但兩位元閘少將近一半，
    而 MPS 的時間幾乎都花在每個兩位元閘之後的 SVD。"""

    def rotate(group, time: float) -> None:
        for word, sites, coeff in group:
            append_pauli_rotation(qc, word, sites, 2.0 * coeff * time)

    if dt == 0.0 or not terms:
        return
    first = _commuting_run(terms)
    if first == len(terms):
        rotate(terms, steps * dt)  # 全部對易：沒有 Trotter 誤差，一步就是精確的
        return
    if order == 1:
        for _ in range(steps):
            rotate(terms, dt)
        return
    rest = terms[first:]
    last = len(rest) - _commuting_run(rest[::-1])
    head, middle, tail = terms[:first], rest[:last], rest[last:]
    rotate(head, dt / 2)
    for step in range(steps):
        rotate(middle, dt / 2)
        rotate(tail, dt)
        rotate(middle[::-1], dt / 2)
        rotate(head, dt if step < steps - 1 else dt / 2)


def trotter_mps_circuit(
    spec: HamiltonianSpec,
    evolution_time: float,
    *,
    initial: str = "",
    steps: int = 8,
    order: int = 2,
    limit: int = MAX_MPS_QUBITS,
) -> QuantumCircuit:
    """建立含初態製備與 Trotter 時間演化的電路（不經過畫布 30 位元上限）。"""
    from qiskit import QuantumCircuit

    if not math.isfinite(evolution_time):
        raise ValueError(lmsg("physics.error.time"))
    if type(steps) is not int or not 1 <= steps <= MAX_MPS_STEPS or order not in (1, 2):
        raise ValueError(lmsg("physics.error.trotter"))
    terms = local_terms(spec, limit=limit)
    checked_initial = _validate_initial(initial, spec.qubits)
    qc = QuantumCircuit(spec.qubits)
    _apply_initial(qc, checked_initial)
    if evolution_time != 0.0 and terms:
        append_trotter_steps(qc, terms, evolution_time / steps, steps, order=order)
    return qc


def _run_once(sim: Any, qc: QuantumCircuit, options: MpsOptions) -> dict[str, Any]:
    """跑一次電路，回傳存下來的期望值。"""
    # 位元數可以到 256，Aer 估的記憶體會超過 MPS_MEMORY_LIMIT_MB。只跑一次時，官方的關閉方式（-1）有效
    unchecked = {} if options.max_bond_dimension is None else {"max_memory_mb": -1}
    return sim.run(qc, shots=1, **unchecked).result().data(0)


def mps_expectation_values(
    qc: QuantumCircuit,
    terms: Sequence[tuple[str, tuple[int, ...], float]],
    *,
    options: MpsOptions = MpsOptions(),
) -> list[float]:
    """用 Aer MPS 計算電路末態的局域 Pauli 期望值，精度取決於鍵維度和截斷門檻。"""
    from qiskit.quantum_info import Pauli

    validate_mps_options(options)
    # Aer 載入後才會替 QuantumCircuit 註冊 save_expectation_value。
    sim = mps_simulator(
        max_bond_dimension=options.max_bond_dimension,
        truncation_threshold=options.truncation_threshold,
    )
    probe = qc.copy()
    labels: list[str | None] = []
    for idx, (word, sites, _coeff) in enumerate(terms):
        if not sites:
            labels.append(None)
            continue
        label = f"exp_{idx}"
        # Qiskit Pauli 字串最右邊對應 qubits[0]，故反轉 word 以對齊 sites 順序
        probe.save_expectation_value(Pauli(word[::-1]), list(sites), label=label)
        labels.append(label)
    data = _run_once(sim, probe, options)
    return [1.0 if label is None else float(data[label]) for label in labels]


def mps_sample_counts(
    qc: QuantumCircuit,
    *,
    shots: int = 1024,
    seed: int = 42,
    options: MpsOptions = MpsOptions(),
    noise_model: Any = None,
) -> dict[str, int]:
    """用 Aer MPS 抽樣電路並回傳 Qiskit 慣例原始計數（最右邊是 q0）。"""
    from qiskit import transpile

    validate_mps_options(options)
    sim = mps_simulator(
        max_bond_dimension=options.max_bond_dimension,
        truncation_threshold=options.truncation_threshold,
        noise_model=noise_model,
    )
    compiled = transpile(qc, sim, optimization_level=0)
    run = {"shots": shots, "seed_simulator": seed}
    return recount_rewrites(sim, compiled, run_checked(sim, compiled, **run), **run)


def _save_snapshot(
    qc: QuantumCircuit,
    sample_idx: int,
    qubits: int,
    terms: Sequence[tuple[str, tuple[int, ...], float]],
    pauli_cls: Any,
) -> None:
    pauli_z = pauli_cls("Z")
    for i in range(qubits):
        qc.save_expectation_value(pauli_z, [i], label=f"z_{sample_idx}_{i}")
    for t_idx, (word, sites, _coeff) in enumerate(terms):
        if sites:
            qc.save_expectation_value(
                pauli_cls(word[::-1]), list(sites), label=f"h_{sample_idx}_{t_idx}"
            )


def _extract_snapshot(
    data: dict[str, Any],
    sample_idx: int,
    qubits: int,
    terms: Sequence[tuple[str, tuple[int, ...], float]],
) -> tuple[list[float], float]:
    zs = [float(data[f"z_{sample_idx}_{i}"]) for i in range(qubits)]
    energy = 0.0
    for t_idx, (_word, sites, coeff) in enumerate(terms):
        energy += coeff if not sites else coeff * float(data[f"h_{sample_idx}_{t_idx}"])
    return zs, energy


def evolve_mps(
    spec: HamiltonianSpec,
    times: Sequence[float],
    *,
    initial: str = "",
    steps: int = 8,
    options: MpsOptions = MpsOptions(),
    cancel=None,
) -> MpsEvolutionResult:
    """以 Qiskit Aer MPS 執行自旋鏈／哈密頓量 Trotter 時間演化並計算局域觀測量。

    - 當 `times` 單調非遞減且起點 ≥ 0 時，在單一 MPS 電路內遞增演化並在每個取樣時間點快照期望值，
      讓大系統（如 n = 100）維持 O(samples) 時間與極低記憶體。
    - 結果中的 `site_z[:, i]` 對應第 i 個量子位元 `q_i`（i = 0 為 q0）。
    """
    import numpy as np
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import Pauli

    if not 1 <= len(times) <= MAX_TIME_SAMPLES or not all(math.isfinite(t) for t in times):
        raise ValueError(lmsg("physics.error.time"))
    if type(steps) is not int or not 1 <= steps <= MAX_MPS_STEPS:
        raise ValueError(lmsg("physics.error.trotter"))
    validate_mps_options(options)
    terms = local_terms(spec, limit=MAX_MPS_QUBITS)
    checked_initial = _validate_initial(initial, spec.qubits)
    if cancel is not None and cancel():
        raise InterruptedError

    t0 = time.perf_counter()
    time_arr = np.asarray(times, dtype=float)
    n = spec.qubits
    num_samples = len(time_arr)
    site_z = np.empty((num_samples, n), dtype=float)
    energy = np.empty(num_samples, dtype=float)

    sim = mps_simulator(
        max_bond_dimension=options.max_bond_dimension,
        truncation_threshold=options.truncation_threshold,
    )

    monotonic = bool(time_arr[0] >= 0.0 and np.all(np.diff(time_arr) >= 0.0))
    if monotonic:
        qc = QuantumCircuit(n)
        _apply_initial(qc, checked_initial)
        prev_t = 0.0
        for s_idx, target_t in enumerate(time_arr):
            if cancel is not None and cancel():
                raise InterruptedError
            delta = float(target_t - prev_t)
            if delta > 0.0 and terms:
                append_trotter_steps(qc, terms, delta / steps, steps, order=options.trotter_order)
            _save_snapshot(qc, s_idx, n, terms, Pauli)
            prev_t = float(target_t)
        data = _run_once(sim, qc, options)
        for s_idx in range(num_samples):
            zs, e_val = _extract_snapshot(data, s_idx, n, terms)
            site_z[s_idx] = zs
            energy[s_idx] = e_val
    else:
        for s_idx, target_t in enumerate(time_arr):
            if cancel is not None and cancel():
                raise InterruptedError
            qc = trotter_mps_circuit(
                spec,
                float(target_t),
                initial=checked_initial,
                steps=steps,
                order=options.trotter_order,
                limit=MAX_MPS_QUBITS,
            )
            _save_snapshot(qc, 0, n, terms, Pauli)
            data = _run_once(sim, qc, options)
            zs, e_val = _extract_snapshot(data, 0, n, terms)
            site_z[s_idx] = zs
            energy[s_idx] = e_val

    elapsed = time.perf_counter() - t0
    magnetization_z = np.mean(site_z, axis=1)
    energy_density = energy / n
    return MpsEvolutionResult(
        times=time_arr,
        magnetization_z=magnetization_z,
        energy=energy,
        energy_density=energy_density,
        site_z=site_z,
        qubits=n,
        steps=steps,
        trotter_order=options.trotter_order,
        max_bond_dimension=options.max_bond_dimension,
        truncation_threshold=options.truncation_threshold,
        elapsed=elapsed,
        limitations=mps_limitations(),
        spec=spec,
        initial=checked_initial or "0" * n,
    )
