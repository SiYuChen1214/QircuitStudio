"""參數掃描：掃一個電路參數（角度）或一個雜訊強度，畫出保真度、機率、Pauli 期望值的曲線。

全部是「精確值」（不取樣）：理想的值用精確狀態向量，含雜訊的值用密度矩陣法（Aer 的
`density_matrix`，和 `run_simulation` 算保真度同一條路），所以曲線沒有取樣雜訊，可以和解析式比到 1e-10。

- **電路參數**：沿用 `sweep.states`（使用者的掃描工具，每個點重新求值整個電路，非線性算式與其他
  固定參數都正確）。
- **雜訊強度**：快速設定的 p₁、p₂、讀取錯誤 e，或某一條規則的某個參數。理想的態只算一次。
- **讀取錯誤**：不改變量子態，所以保真度不含它；機率與 Pauli 期望值含它（每個位元的
  P(1|0)、P(0|1) 算進去），和「數值」面板用計數算出來的 ⟨ZZ⟩ 是同一個東西，只是沒有取樣雜訊。
  Pauli σ 經過讀取錯誤變成 βσ + αI，β = 1 − p01 − p10、α = p10 − p01（σ 在量測前被轉到 Z 基底，
  讀取錯誤作用在 Z 上，轉回來形式不變）。
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import numpy as np

from qcs.core import bitorder
from qcs.core.convert import lower_for_noise, to_qiskit
from qcs.core.convert.to_qiskit import aer_unsupported_gates
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import NoiseProfile, NoiseRule
from qcs.core.noise import build_noise_model
from qcs.core.noise.fake import fake_backend_name, load_fake_backend
from qcs.core.noise.plan import plan_readout
from qcs.core.sim.service import (
    MAX_FIDELITY_QUBITS,
    MAX_STATEVECTOR_QUBITS,
    ProgressFn,
    SimCancelled,
    _noisy_density_matrix,
)

if TYPE_CHECKING:
    from qiskit.quantum_info import SparsePauliOp

MAX_POINTS = 2000
MAX_PROBABILITY_QUBITS = 4  # 機率曲線：2ⁿ 條，最多 16 條


class ScanError(ValueError):
    """掃描做不了。訊息是白話文。"""


@dataclass(frozen=True)
class ScanAxis:
    """掃描的軸。kind＝"parameter"（電路的具名參數，單位弧度）或 "noise"。
    name：參數名稱；雜訊是 "p1"、"p2"、"readout"，或 "rule:<第幾條>:<參數名>"（第幾條從 0 算起）。"""

    kind: str
    name: str
    start: float
    stop: float
    points: int
    endpoint: bool = True  # 角度掃一整圈時可以設 False，避免 0 和 2π 重複


@dataclass(frozen=True)
class ScanRequest:
    circuit: dict[str, Any]  # CircuitModel.snapshot()
    noise: NoiseProfile  # 基準的雜訊設定；雜訊關閉就只算理想
    axis: ScanAxis
    pauli: str = ""  # Pauli 算式，例如 "ZZ"、"0.5*XX + YY"；空的就不算
    probabilities: bool = True
    fidelity: bool = True
    revision: int = 0


@dataclass
class ScanResult:
    axis: ScanAxis
    x: np.ndarray
    x_label: str
    num_qubits: int
    series: dict[str, np.ndarray] = field(default_factory=dict)
    pauli: str = ""
    noisy: bool = False  # 有沒有含雜訊的曲線
    notes: list[str] = field(default_factory=list)  # 白話提醒（哪些曲線沒畫、為什麼）
    revision: int = 0
    elapsed: float = 0.0


# ── 變數的單位 ─────────────────────────────────────────────────────────
def variable_unit(model: CircuitModel, name: str) -> str:
    """具名參數在電路裡是當弧度還是當度在用：
    閘裡直接寫 theta → 弧度；寫成 (theta)*pi/180（在「角度單位：度」下輸入就會這樣存）→ 度；
    兩種都有 → "mixed"。掃描掃的是變數本身的值，所以範圍要用這個單位。"""
    from qcs.core.expr import ExprError, free_names, to_python

    degrees = re.compile(rf"^\(\s*{re.escape(name)}\s*\)\s*\*\s*pi\s*/\s*180$")
    kinds: set[str] = set()
    for op in model.operations:
        for text in op.params:
            try:
                if name not in free_names(text, model.variables):
                    continue
            except ExprError:
                continue
            kinds.add("deg" if degrees.match(to_python(text, model.variables)) else "rad")
    if kinds == {"deg"}:
        return "deg"
    if kinds == {"rad"} or not kinds:
        return "rad"
    return "mixed"


# ── 雜訊軸 ─────────────────────────────────────────────────────────────
def noise_axis_names(noise: NoiseProfile) -> list[str]:
    """這份雜訊設定裡可以掃的強度。"""
    names = ["p1", "p2", "readout"]
    for i, rule in enumerate(noise.rules):
        names += [f"rule:{i}:{param}" for param, _ in rule.params]
    return names


def noise_at(noise: NoiseProfile, name: str, value: float) -> NoiseProfile:
    """把雜訊設定裡的一個強度換成 value（範圍不對就丟白話的 ValueError）。"""
    if name in ("p1", "p2", "readout"):
        return replace(noise, **{name: float(value)})
    kind, _, rest = name.partition(":")
    index_text, _, param = rest.partition(":")
    if kind != "rule" or not index_text.isdigit():
        raise ScanError(lmsg("core.sim.scan.01", name=name))
    index = int(index_text)
    if index >= len(noise.rules):
        raise ScanError(lmsg("core.sim.scan.02", rules=len(noise.rules), v=index + 1))
    rule = noise.rules[index]
    if param not in rule.param_dict:
        raise ScanError(lmsg("core.sim.scan.03", v=index + 1, param=param))
    params = {**rule.param_dict, param: float(value)}
    new_rule = NoiseRule.make(
        rule.channel, gates=rule.gates, qubits=rule.qubits, enabled=rule.enabled, **params
    )
    rules = list(noise.rules)
    rules[index] = new_rule
    return replace(noise, rules=tuple(rules))


def fixed_noise(noise: NoiseProfile, axis: ScanAxis) -> tuple | None:
    """這次掃描固定住的雜訊，用來判斷算好的曲線過期了沒有。關閉就是 None；假後端只看是哪一台。

    正在掃的那個強度不算在內（曲線本來就涵蓋它）。只供比較，不能拿去算：規則的參數拿掉一個就不是合法的規則。"""
    if not noise.enabled:
        return None
    if fake_backend_name(noise.source) is not None:
        return (noise.source,)
    quick = {name: getattr(noise, name) for name in ("p1", "p2", "readout")}
    rules = [(r.channel, r.gates, r.qubits, r.enabled, r.param_dict) for r in noise.rules]
    if axis.kind == "noise":
        if axis.name in quick:
            del quick[axis.name]
        else:
            _, index, param = axis.name.split(":")
            if int(index) < len(rules):
                rules[int(index)][-1].pop(param, None)
    return noise.source, quick, rules


# ── 讀取錯誤 ───────────────────────────────────────────────────────────
def readout_probabilities(noise: NoiseProfile, n: int) -> tuple[list[float], list[float]]:
    """每個位元的（P(1|0), P(0|1)）。雜訊關閉就是 0。"""
    p01, p10 = [0.0] * n, [0.0] * n
    if not noise.enabled:
        return p01, p10
    backend = fake_backend_name(noise.source)
    if backend is not None:
        target = load_fake_backend(backend).target
        measure = target.get("measure", {})
        for q in range(min(n, target.num_qubits)):
            prop = measure.get((q,))
            if prop is not None and prop.error is not None:
                p01[q] = float(getattr(prop, "prob_meas1_prep0", prop.error))
                p10[q] = float(getattr(prop, "prob_meas0_prep1", prop.error))
        return p01, p10
    for item in plan_readout(noise):
        for q in range(n) if item.qubits is None else item.qubits:
            if q < n:
                p01[q], p10[q] = item.p01, item.p10
    return p01, p10


def readout_matrix(p01: list[float], p10: list[float]) -> np.ndarray:
    """2ⁿ × 2ⁿ 的讀取錯誤矩陣 A[量到的][實際]（位元順序同 Qiskit，A = A_{n−1} ⊗ … ⊗ A_0）。"""
    from functools import reduce

    mats = [np.array([[1 - a, b], [a, 1 - b]]) for a, b in zip(p01, p10, strict=True)]
    return reduce(np.kron, reversed(mats))


def readout_observable(op: SparsePauliOp, p01: list[float], p10: list[float]) -> SparsePauliOp:
    """讀取錯誤作用在觀測量上：每個非 I 的位元 σ → βσ + αI（見模組說明）。"""
    from qiskit.quantum_info import SparsePauliOp

    if not any(p01) and not any(p10):
        return op
    total = None
    for label, coeff in zip(op.paulis.to_labels(), op.coeffs, strict=True):
        factor = None
        for position, char in enumerate(label):  # label 最左邊是最高位元
            q = len(label) - 1 - position
            if char == "I":
                piece = SparsePauliOp("I")
            else:
                beta, alpha = 1 - p01[q] - p10[q], p10[q] - p01[q]
                piece = SparsePauliOp([char, "I"], coeffs=[beta, alpha])
            factor = piece if factor is None else factor.tensor(piece)
        term = coeff * factor
        total = term if total is None else total + term
    return total.simplify()


# ── 掃描 ───────────────────────────────────────────────────────────────
def _validate(request: ScanRequest) -> tuple[CircuitModel, np.ndarray]:
    axis = request.axis
    if not 1 <= axis.points <= MAX_POINTS:
        raise ScanError(lmsg("core.sim.scan.04", MAX_POINTS=MAX_POINTS))
    if not np.isfinite([axis.start, axis.stop]).all():
        raise ScanError(lmsg("core.sim.scan.05"))
    model = CircuitModel.from_snapshot(request.circuit)
    reason = model.state_blocker()
    if reason is not None:
        raise ScanError(lmsg("core.sim.scan.06"))
    if model.num_qubits > MAX_STATEVECTOR_QUBITS:
        raise ScanError(lmsg("core.sim.scan.07", MAX_STATEVECTOR_QUBITS=MAX_STATEVECTOR_QUBITS))
    if request.noise.enabled and model.num_qubits > MAX_FIDELITY_QUBITS:
        raise ScanError(
            lmsg(
                "core.sim.scan.08",
                MAX_FIDELITY_QUBITS=MAX_FIDELITY_QUBITS,
                num_qubits=model.num_qubits,
            )
        )
    if axis.kind == "parameter":
        if axis.name not in model.variables or not model.variable_in_use(axis.name):
            raise ScanError(lmsg("core.sim.scan.09", name=axis.name))
    elif axis.kind == "noise":
        if not request.noise.enabled:
            raise ScanError(lmsg("core.sim.scan.10"))
        if fake_backend_name(request.noise.source):
            raise ScanError(lmsg("core.sim.scan.11"))
        for end in (axis.start, axis.stop):
            noise_at(request.noise, axis.name, end)  # 範圍不對（機率 > 1…）就在這裡說明
    else:
        raise ScanError(lmsg("core.sim.scan.12", kind=axis.kind))
    xs = np.linspace(axis.start, axis.stop, axis.points, endpoint=axis.endpoint)
    return model, xs


def run_scan(
    request: ScanRequest,
    progress: ProgressFn | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> ScanResult:
    from qiskit.quantum_info import DensityMatrix, Statevector, state_fidelity

    from qcs.core.analysis.pauli_expr import parse_pauli_expression
    from qcs.core.sim.sweep import states

    started = time.perf_counter()
    model, xs = _validate(request)
    axis, n = request.axis, model.num_qubits
    op = None
    if request.pauli.strip():
        try:
            op = parse_pauli_expression(request.pauli.strip(), n)
        except ValueError as exc:
            raise ScanError(str(exc)) from exc
    x_label = axis.name
    unit = variable_unit(model, axis.name) if axis.kind == "parameter" else ""
    if unit in ("rad", "deg"):
        x_label = f"{axis.name} ({unit})"
    result = ScanResult(axis, xs, x_label, n, pauli=request.pauli.strip())
    if unit == "mixed":
        result.notes.append(lmsg("core.sim.scan.13", name=axis.name))
    result.revision = request.revision
    noisy = request.noise.enabled
    result.noisy = noisy
    want_probs = request.probabilities and n <= MAX_PROBABILITY_QUBITS
    if request.probabilities and not want_probs:
        result.notes.append(
            lmsg("core.sim.scan.14", MAX_PROBABILITY_QUBITS=MAX_PROBABILITY_QUBITS, n=2**n)
        )
    # 機率欄依介面順序排列與命名（最左邊是 q0）；positions[k] 是 labels[k] 在 Qiskit 向量裡的索引
    positions = bitorder.order(n)
    labels = [format(k, f"0{n}b") for k in range(2**n)]
    cols: dict[str, list[float]] = {}

    def add(name: str, value: float) -> None:
        cols.setdefault(name, []).append(float(value))

    def ideal_values(vector: np.ndarray) -> dict[str, float]:
        values: dict[str, float] = {}
        if want_probs:
            for label, p in zip(labels, (np.abs(vector) ** 2)[positions], strict=True):
                values[f"p_ideal:{label}"] = float(p)
        if op is not None:
            values["expval_ideal"] = float(np.real(Statevector(vector).expectation_value(op)))
        return values

    def noisy_metrics(rho: DensityMatrix, vector: np.ndarray, noise: NoiseProfile) -> None:
        p01, p10 = readout_probabilities(noise, n)
        if request.fidelity:
            add("fidelity", float(state_fidelity(rho, Statevector(vector))))
        if want_probs:
            measured = readout_matrix(p01, p10) @ np.real(np.diag(rho.data))
            for label, p in zip(labels, measured[positions], strict=True):
                add(f"p:{label}", p)
        if op is not None:
            add("expval", float(np.real(rho.expectation_value(readout_observable(op, p01, p10)))))

    def density(noise_model: Any) -> DensityMatrix:
        lowered = lower_for_noise(
            to_qiskit(model, for_state=True), aer_unsupported_gates("density_matrix")
        )
        return _noisy_density_matrix(lowered, noise_model)

    def step(i: int) -> None:
        if cancelled is not None and cancelled():
            raise SimCancelled
        if progress is not None:
            progress(i / len(xs), f"{i + 1}/{len(xs)}")

    if axis.kind == "parameter":
        noise_model = build_noise_model(request.noise) if noisy else None
        stream = states(model, axis.name, xs, "CPU")
        for i, vector in enumerate(stream):
            step(i)
            for key, value in ideal_values(vector).items():
                add(key, value)
            if noise_model is not None:  # 生成器停在這個角度上：model 的參數還是這個點的值
                noisy_metrics(density(noise_model), vector, request.noise)
    else:
        vector = np.asarray(Statevector.from_instruction(to_qiskit(model, for_state=True)).data)
        reference = ideal_values(vector)  # 理想的態與你掃的雜訊無關，只算一次，當成參考線
        for i, x in enumerate(xs):
            step(i)
            for key, value in reference.items():
                add(key, value)
            varied = noise_at(request.noise, axis.name, float(x))
            noisy_metrics(density(build_noise_model(varied)), vector, varied)
    result.series = {name: np.asarray(values) for name, values in cols.items()}
    if progress is not None:
        progress(1.0, "done")
    result.elapsed = time.perf_counter() - started
    return result


# ── 輸出 ───────────────────────────────────────────────────────────────
def scan_rows(result: ScanResult) -> list[list[str]]:
    """CSV 的內容：第一列是欄名（x 軸，然後每條曲線），之後每個點一列（12 位有效數字）。"""
    names = list(result.series)
    rows = [[result.x_label, *names]]
    for i, x in enumerate(result.x):
        rows.append([f"{x:.12g}", *(f"{result.series[name][i]:.12g}" for name in names)])
    return rows
