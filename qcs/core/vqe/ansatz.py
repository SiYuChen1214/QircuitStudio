"""變分電路：以現有的 CircuitModel 表達參數並支援 QASM 3。"""

from __future__ import annotations

from typing import Literal

from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel

AnsatzKind = Literal["hea", "hva"]
MAX_VQE_QUBITS = 18
MAX_VQE_DEPTH = 12


def chain_pairs(qubits: int, periodic: bool) -> list[tuple[int, int]]:
    """一維鏈上相鄰的位元對。兩個位元只有一條鍵，週期邊界不重複算。"""
    pairs = [(q, q + 1) for q in range(qubits - 1)]
    if periodic and qubits > 2:
        pairs.append((qubits - 1, 0))
    return pairs


def make_ansatz(
    kind: AnsatzKind,
    qubits: int = 4,
    depth: int = 2,
    *,
    periodic: bool = False,
    minus: bool = False,
) -> CircuitModel:
    """產生開邊界或週期邊界的可編輯 HEA／橫場 Ising HVA。

    minus：HVA 從 |−…−⟩ 而不是 |+…+⟩ 出發。橫場反向（h < 0）時，它才是橫場項的基態。"""
    if (
        type(qubits) is not int
        or type(depth) is not int
        or not 1 <= qubits <= MAX_VQE_QUBITS
        or not 1 <= depth <= MAX_VQE_DEPTH
    ):
        raise ValueError(lmsg("vqe.error.size", qubits=MAX_VQE_QUBITS, depth=MAX_VQE_DEPTH))
    if kind not in ("hea", "hva"):
        raise ValueError(lmsg("vqe.error.ansatz", kind=kind))
    model = CircuitModel(num_qubits=qubits)
    pairs = chain_pairs(qubits, periodic)

    def gate(name: str, *bits: int, angle: str | None = None) -> None:
        model.operations.append(model.new_operation(name, bits, (angle,) if angle else None))

    if kind == "hea":
        for layer in range(depth):
            for q in range(qubits):
                name = f"theta_{layer}_{q}"
                model.variables[name] = 0.0
                gate("ry", q, angle=name)
            for a, b in pairs:
                gate("cz", a, b)
    else:
        for q in range(qubits):
            if minus:
                gate("x", q)
            gate("h", q)
        for layer in range(depth):
            if pairs:
                gamma = f"gamma_{layer}"
                model.variables[gamma] = 0.0
                for a, b in pairs:
                    gate("rzz", a, b, angle=gamma)
            beta = f"beta_{layer}"
            model.variables[beta] = 0.0
            for q in range(qubits):
                gate("rx", q, angle=beta)
    return model
