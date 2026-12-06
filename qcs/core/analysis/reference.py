"""比較用的「參考」：態保真度、跡距離、過程保真度要拿什麼和目前的電路比。

參考一律是一個**電路**（所以既有它的末態，也有它的么正矩陣）：
- "zero"：全 0 態 |0…0⟩（沒有任何閘）
- "plus"：|+…+⟩（每個位元一個 H）
- 範本：內建的範本（Bell、GHZ、W、QFT…）與使用者自己存的範本，只列出「位元數和目前電路相同、而且沒有測量／重置／條件」的
  （有中途測量的電路沒有單一的末態，不能當參考）。有「位元數」參數的範本會自動用目前的位元數建立。
- "ideal"：特殊的參考，意思是「目前這個電路自己的理想結果」，預設值。態：含雜訊的 ρ 對理想態；
  過程：含雜訊的通道對理想么正矩陣。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from qcs.core.analysis.info import AnalysisError
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel
from qcs.core.templates import TEMPLATES
from qcs.core.templates.registry import Template

if TYPE_CHECKING:
    from qiskit.quantum_info import Operator, Statevector

IDEAL = "ideal"
ZERO = "zero"
PLUS = "plus"
TEMPLATE_PREFIX = "template:"


@dataclass(frozen=True)
class Reference:
    id: str
    group: str  # "ideal"、"basic"（全 0、全 +）、"template"（內建範本）、"user"（使用者自己的範本）
    template_id: str | None = None


def _build_template(template: Template, num_qubits: int) -> CircuitModel | None:
    """用目前的位元數建這個範本；建不出來（參數不合）或位元數不符就回傳 None。"""
    values: dict[str, int] = {}
    if any(p.id == "n" for p in template.params):
        values["n"] = num_qubits
    try:
        model = template.build(values)
    except (ValueError, KeyError, TypeError, IndexError):
        return None
    if model.num_qubits != num_qubits or model.state_blocker() is not None:
        return None
    return model


def _simple_model(num_qubits: int, plus: bool) -> CircuitModel:
    model = CircuitModel(num_qubits=num_qubits)
    if plus:
        for q in range(num_qubits):
            model.operations.append(model.new_operation("h", (q,)))
    return model


def reference_choices(num_qubits: int) -> list[Reference]:
    """這個位元數下可以選的參考（"ideal" 永遠排第一）。"""
    choices = [Reference(IDEAL, "ideal"), Reference(ZERO, "basic"), Reference(PLUS, "basic")]
    for template in TEMPLATES:
        if _build_template(template, num_qubits) is not None:
            group = "user" if template.owner == "user" else "template"
            choices.append(Reference(f"{TEMPLATE_PREFIX}{template.id}", group, template.id))
    return choices


def build_reference(ref_id: str, num_qubits: int) -> CircuitModel:
    """參考電路。"ideal" 沒有獨立的電路（它就是目前的電路），要呼叫端自己處理。"""
    if ref_id == IDEAL:
        raise AnalysisError(lmsg("core.analysis.reference.01"))
    if ref_id == ZERO:
        return _simple_model(num_qubits, plus=False)
    if ref_id == PLUS:
        return _simple_model(num_qubits, plus=True)
    if ref_id.startswith(TEMPLATE_PREFIX):
        template = TEMPLATES.get(ref_id[len(TEMPLATE_PREFIX) :])
        model = _build_template(template, num_qubits) if template is not None else None
        if model is not None:
            return model
    raise AnalysisError(lmsg("core.analysis.reference.02", ref_id=ref_id, num_qubits=num_qubits))


def reference_state(ref_id: str, num_qubits: int) -> Statevector:
    """參考電路的末態（從 |0…0⟩ 開始）。"""
    from qiskit.quantum_info import Statevector

    from qcs.core.convert import to_qiskit

    model = build_reference(ref_id, num_qubits)
    return Statevector.from_instruction(to_qiskit(model, for_state=True))


def reference_operator(ref_id: str, num_qubits: int) -> Operator:
    """參考電路的么正矩陣。"""
    from qiskit.quantum_info import Operator

    from qcs.core.convert import to_qiskit

    return Operator(to_qiskit(build_reference(ref_id, num_qubits), for_state=True))
