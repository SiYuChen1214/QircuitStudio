"""「量子資訊」面板要顯示的所有數字（不需要 Qt，可以直接測試）。

把一個態（理想的純態或含雜訊的密度矩陣）和使用者的選擇（子系統 A、參考、Pauli 算式、取樣結果）
交給 `build_report`，回傳一份報告：每一項要嘛有數值，要嘛有一句白話說明「為什麼這一項現在沒有」
（例如混合態沒有糾纏熵、3 個位元沒有 concurrence）。計算全部在 `qcs.core.analysis`。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from qcs.core.analysis import info
from qcs.core.analysis.info import AnalysisError, ProbabilityComparison, Schmidt
from qcs.core.analysis.pauli_expr import PauliExpectation, PauliExprError, pauli_expectation
from qcs.core.messages import lmsg

MAX_INFO_QUBITS = 10  # 要建 4ⁿ 的矩陣：10 位元的密度矩陣約 16 MB，再多就太大
SCHMIDT_SHOWN = 6  # 面板上最多列幾個 Schmidt 係數


@dataclass
class InfoReport:
    num_qubits: int
    pure: bool
    purity: float
    entropy: float  # 整個態的 von Neumann 熵（純態是 0）
    subsystem: tuple[int, ...]
    # 每一項：數值，或 None 加上 reasons[欄位名] 的說明
    entanglement_entropy: float | None = None
    schmidt: Schmidt | None = None
    negativity: float | None = None
    log_negativity: float | None = None
    mutual_information: float | None = None
    concurrence: float | None = None
    state_fidelity: float | None = None
    trace_distance: float | None = None
    pauli: PauliExpectation | None = None
    comparison: ProbabilityComparison | None = None
    reasons: dict[str, str] = field(default_factory=dict)


def _try(report: InfoReport, name: str, fn):
    """算一項；算不了就把白話的原因記在 reasons[name]，不影響其他項。"""
    try:
        return fn()
    except (AnalysisError, PauliExprError) as exc:
        report.reasons[name] = str(exc)
        return None


def build_report(
    state: Any,
    *,
    subsystem: Sequence[int] = (0,),
    reference: Any | None = None,
    pauli_text: str = "",
    exact_probabilities: Mapping[str, float] | None = None,
    counts: Mapping[str, int] | None = None,
) -> InfoReport:
    """state：Statevector、DensityMatrix 或 numpy 陣列。reference：比較用的態（None 就不算保真度與跡距離）。"""
    # 要先看位元數、再轉成密度矩陣：轉換本身就要配置 4ⁿ 的記憶體（19 位元要 4 TiB，直接丟
    # 記憶體不足的例外，連面板一顯示就當掉）
    n = info.num_qubits_of(state)
    if n > MAX_INFO_QUBITS:
        raise AnalysisError(lmsg("app.info_report.01", MAX_INFO_QUBITS=MAX_INFO_QUBITS, n=n))
    # 保留純態向量。密度矩陣即使非常接近純態，也要保留完整的混合態分析。
    purity = info.purity(state)
    pure = abs(purity - 1.0) < info.PURE_TOL
    vector = pure and np.ndim(state) == 1
    rho = info.as_statevector(state) if vector else info.as_density(state)
    sub = tuple(sorted(int(q) for q in subsystem))
    report = InfoReport(
        num_qubits=n,
        pure=pure,
        purity=purity,
        entropy=0.0 if vector else info.von_neumann_entropy(rho),
        subsystem=sub,
    )

    # 糾纏：子系統 A 對其餘的位元
    if n >= 2:
        rest = tuple(q for q in range(n) if q not in sub)
        report.schmidt = _try(report, "schmidt", lambda: info.schmidt_decomposition(rho, sub))
        if vector and report.schmidt is not None:
            # 純態的兩側有相同的非零譜。部分轉置的負特徵值為 -λᵢλⱼ (i < j)。
            coeff = report.schmidt.coefficients
            report.entanglement_entropy = report.schmidt.entropy
            report.mutual_information = 2 * report.schmidt.entropy
            report.negativity = math.fsum(
                a * b for i, a in enumerate(coeff) for b in coeff[i + 1 :]
            )
            report.log_negativity = math.log2(1 + 2 * report.negativity)
        else:
            report.entanglement_entropy = _try(
                report, "entanglement_entropy", lambda: info.entanglement_entropy(rho, sub)
            )
            report.negativity = _try(report, "negativity", lambda: info.negativity(rho, sub))
            report.log_negativity = _try(
                report, "log_negativity", lambda: info.logarithmic_negativity(rho, sub)
            )
            report.mutual_information = _try(
                report, "mutual_information", lambda: info.mutual_information(rho, sub, rest)
            )
    else:
        for name in ("entanglement_entropy", "schmidt", "negativity", "mutual_information"):
            report.reasons[name] = lmsg("app.info_report.02")
    if n == 2:
        report.concurrence = _try(report, "concurrence", lambda: info.concurrence(rho))
    else:
        report.reasons["concurrence"] = lmsg("app.info_report.03")

    # 對參考
    if reference is None:
        report.reasons["state_fidelity"] = report.reasons["trace_distance"] = lmsg(
            "app.info_report.04"
        )
    else:
        report.state_fidelity = _try(
            report, "state_fidelity", lambda: info.state_fidelity(rho, reference)
        )
        report.trace_distance = _try(
            report, "trace_distance", lambda: info.trace_distance(rho, reference)
        )

    if pauli_text.strip():
        report.pauli = _try(report, "pauli", lambda: pauli_expectation(rho, pauli_text, n))
    if exact_probabilities is not None and counts:
        report.comparison = _try(
            report, "comparison", lambda: info.compare_probabilities(exact_probabilities, counts)
        )
    return report


def exact_probabilities(state_vector: np.ndarray) -> dict[str, float]:
    """理想態的精確機率（鍵是位元字串，最右邊是 q0），只留機率不為 0 的。"""
    n = int(round(np.log2(len(state_vector))))
    probs = np.abs(np.asarray(state_vector)) ** 2
    return {format(i, f"0{n}b"): float(p) for i, p in enumerate(probs) if p > 1e-15}
