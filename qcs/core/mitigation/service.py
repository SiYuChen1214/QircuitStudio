"""把讀取錯誤緩解接到模擬結果：校正（跑兩個電路）→ 對每個基底的含雜訊計數做緩解。

不修改 SimResult：緩解是「再算一次」的後處理，由背景工作執行，結果另外存放（見 gui/jobs）。
校正用「只有讀取錯誤」的雜訊模型：假後端取後端的讀取錯誤；自訂雜訊取快速設定的 e 與讀取錯誤規則。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from qcs.core.analysis import odd_parity_probability, parity_expectation
from qcs.core.mitigation.readout import (
    MAX_MITIGATION_QUBITS,
    Calibration,
    MitigationError,
    mitigate_probabilities,
    run_calibration,
)
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.noise.build import build_noise_model
from qcs.core.noise.channels import READOUT
from qcs.core.noise.fake import fake_backend_name, fake_readout_model

if TYPE_CHECKING:
    from qiskit_aer.noise import NoiseModel

    from qcs.core.sim import SimResult


@dataclass
class MitigatedBasis:
    counts: dict[str, float]  # 緩解後的「計數」（機率 × shots，小數），直方圖直接用
    probabilities: dict[str, float]
    parity: float  # 緩解後的 ⟨σ⊗…⊗σ⟩（Z 基底是 ⟨ZZ…⟩、X 基底是 ⟨XX…⟩）
    odd_probability: float
    quasi_negative: float  # 直接反矩陣會出現的負機率總量
    residual: float


@dataclass
class MitigationOutcome:
    calibration: Calibration
    bases: dict[str, MitigatedBasis]
    shots: int
    result_stamp: float  # 對應的 SimResult.finished_at：結果換了，這份緩解就不是它的了
    revision: int


def readout_noise_model(noise: NoiseProfile) -> NoiseModel | None:
    """只有讀取錯誤的雜訊模型；雜訊關閉時是 None。"""
    if not noise.enabled:
        return None
    backend = fake_backend_name(noise.source)
    if backend is not None:
        return fake_readout_model(backend)
    only = tuple(r for r in noise.rules if r.channel == READOUT)
    return build_noise_model(replace(noise, p1=0.0, p2=0.0, rules=only))


def unavailable_reason(circuit: dict, experiment: Experiment, result: SimResult) -> str | None:
    """為什麼不能做緩解（代碼）；可以就回傳 None。"""
    if not experiment.noise.enabled or not result.noise_enabled:
        return "noise_off"
    if result.measure_bits:  # 電路自己有測量元件：哪個位元寫進哪個古典位元，這裡不處理
        return "measure"
    if result.num_qubits > MAX_MITIGATION_QUBITS:
        return "size"
    if not any(b.noisy_counts is not None for b in result.bases.values()):
        return "noise_off"
    return None


def mitigate_result(circuit: dict, experiment: Experiment, result: SimResult) -> MitigationOutcome:
    """校正一次，再把每個基底的含雜訊計數都緩解。做不了就丟 MitigationError（白話）。"""
    reason = unavailable_reason(circuit, experiment, result)
    if reason is not None:
        raise MitigationError(reason, reason)
    n = CircuitModel.from_snapshot(circuit).num_qubits
    calibration = run_calibration(
        n, readout_noise_model(experiment.noise), experiment.shots, experiment.seed + 1
    )
    bases: dict[str, MitigatedBasis] = {}
    for basis, br in result.bases.items():
        if br.noisy_counts is None:
            continue
        m = mitigate_probabilities(calibration, br.noisy_counts)
        counts = {key: p * result.shots for key, p in m.probabilities.items()}
        bases[basis] = MitigatedBasis(
            counts=counts,
            probabilities=m.probabilities,
            parity=parity_expectation(m.probabilities),
            odd_probability=odd_parity_probability(m.probabilities),
            quasi_negative=m.quasi_negative,
            residual=m.residual,
        )
    return MitigationOutcome(calibration, bases, result.shots, result.finished_at, result.revision)
