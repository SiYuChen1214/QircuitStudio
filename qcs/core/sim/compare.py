"""比較模式：同一個電路，在「理想」與好幾種雜訊設定下各跑一次，結果放在一起比。

每一種雜訊設定就是一次完整的 `run_simulation`（同一個 shots、seed、基底），所以每一列的數字
和「只用那個設定單獨執行」的結果完全一樣（測試確認）。理想那一列取自第一次執行裡的理想計數
（理想模擬不受雜訊設定影響）。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from qcs.core.analysis import parity_expectation, total_variation_distance
from qcs.core.messages import lmsg
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.noise.fake import fake_backend_name, load_fake_backend
from qcs.core.sim.backends import DEFAULT_BACKEND, SAMPLING_BACKENDS, BackendError
from qcs.core.sim.service import ProgressFn, SimCancelled, SimRequest, run_simulation

MAX_COMPARE_PROFILES = 3  # 直方圖的系列色只有 4 種（理想＋3 種雜訊）


@dataclass(frozen=True)
class CompareEntry:
    label: str
    noise: NoiseProfile


@dataclass
class CompareRow:
    label: str
    counts: dict[str, dict[str, int]]  # {基底: 計數}；理想那一列是理想計數
    fidelity: float | None  # 理想那一列是 1.0；位元太多算不出來就是 None
    parity: dict[str, float]  # {基底: ⟨σ⊗…⊗σ⟩}
    tvd: dict[str, float]  # {基底: 與理想分布的總變差距離}；理想那一列是 0
    noise: NoiseProfile | None = None  # 理想那一列是 None


@dataclass
class CompareResult:
    num_qubits: int
    shots: int
    seed: int
    bases: tuple[str, ...]
    rows: list[CompareRow] = field(default_factory=list)  # 第一列永遠是理想
    revision: int = 0
    measure_bits: int = 0  # 電路有測量元件時，計數字串的位元數（古典位元）


def compare_backend(backend_id: str) -> str:
    """比較實際會用的取樣後端。比較在工作行程裡算，那裡沒有載入外掛：內建的照用，其餘退回 Aer。"""
    backend = SAMPLING_BACKENDS.get(backend_id)
    return backend_id if backend is not None and backend.owner == "builtin" else DEFAULT_BACKEND


def check_comparison(
    backend_id: str, entries: list[CompareEntry], num_qubits: int, title: str | None = None
) -> None:
    """工作開始前檢查位元數；放不下就丟 `BackendError`（白話），不要讓底層的 Qiskit 報錯。"""
    from qiskit_aer import AerSimulator

    backend = SAMPLING_BACKENDS.get(compare_backend(backend_id))
    limit = AerSimulator(**dict(backend.aer_options or ())).num_qubits
    if num_qubits > limit:
        raise BackendError(
            lmsg("core.sim.backends.03", backend=title or backend.id, limit=limit, n=num_qubits)
        )
    for entry in entries:
        name = fake_backend_name(entry.noise.source)
        if name is not None and num_qubits > (size := load_fake_backend(name).num_qubits):
            raise BackendError(lmsg("core.sim.compare.03", name=name, limit=size, n=num_qubits))


def run_comparison(
    request: SimRequest,
    entries: list[CompareEntry],
    ideal_label: str = "ideal",
    progress: ProgressFn | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> CompareResult:
    """request.experiment 提供 shots、seed、基底；每個 entry 換上自己的雜訊設定各跑一次。"""
    if not entries:
        raise ValueError(lmsg("core.sim.compare.01"))
    if len(entries) > MAX_COMPARE_PROFILES:
        raise ValueError(lmsg("core.sim.compare.02", MAX_COMPARE_PROFILES=MAX_COMPARE_PROFILES))
    exp = replace(request.experiment, backend=compare_backend(request.experiment.backend))
    results: list[tuple[CompareEntry, Any]] = []
    for i, entry in enumerate(entries):
        if cancelled is not None and cancelled():
            raise SimCancelled
        if progress is not None:
            progress(i / len(entries), entry.label)
        noisy = replace(entry.noise, enabled=True)
        run_exp: Experiment = replace(exp, noise=noisy)
        result = run_simulation(SimRequest(request.circuit, run_exp, request.revision))
        results.append((entry, result))
    first = results[0][1]
    ideal_counts = {b: br.ideal_counts for b, br in first.bases.items()}
    out = CompareResult(
        first.num_qubits,
        first.shots,
        first.seed,
        tuple(first.bases),
        revision=request.revision,
        measure_bits=first.measure_bits,
    )
    out.rows.append(
        CompareRow(
            ideal_label,
            ideal_counts,
            1.0,
            {b: parity_expectation(c) for b, c in ideal_counts.items()},
            dict.fromkeys(ideal_counts, 0.0),
        )
    )
    for entry, result in results:
        counts = {b: br.noisy_counts for b, br in result.bases.items() if br.noisy_counts}
        out.rows.append(
            CompareRow(
                entry.label,
                counts,
                result.fidelity,
                {b: parity_expectation(c) for b, c in counts.items()},
                {b: total_variation_distance(ideal_counts[b], c) for b, c in counts.items()},
                entry.noise,
            )
        )
    if progress is not None:
        progress(1.0, "done")
    return out
