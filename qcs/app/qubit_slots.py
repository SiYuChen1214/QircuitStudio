"""閘的「位元位置」：右鍵選單與「指定量子位元」對話框共用（不需要 Qt）。

一個閘作用在好幾條線上，每一條是一個「位置」：CX 有「控制」「目標」兩個位置，H 只有一個，
CCX 有兩個控制加一個目標。使用者要改的是「哪個位置接到哪一條線」。
"""

from __future__ import annotations

from dataclasses import dataclass

from qcs.core.model.circuit import CircuitModel, Operation


@dataclass(frozen=True)
class QubitSlot:
    index: int  # 在閘的位元清單裡是第幾個（從 0 算起）
    role: str  # "control"、"target"、"qubit"（沒有控制的閘）
    number: int | None  # 同一種角色有好幾個時的序號（從 1 算起），否則 None
    qubit: int  # 目前接的量子位元

    @property
    def title_key(self) -> str:
        if self.number is None:
            return f"assign.slot.{self.role}"
        return f"assign.slot.{self.role}_n"


def qubit_slots(model: CircuitModel, op: Operation) -> list[QubitSlot]:
    """這個閘每個位置的角色。隔板、沒有控制的雙位元閘（SWAP 等）用「位元 n」。"""
    spec = model.spec(op.gate)
    n = len(op.qubits)
    controls = spec.control_count(n) if spec is not None else 0
    targets = n - controls
    slots: list[QubitSlot] = []
    for i, q in enumerate(op.qubits):
        if controls and i < controls:
            slots.append(QubitSlot(i, "control", i + 1 if controls > 1 else None, q))
        elif controls:
            j = i - controls
            slots.append(QubitSlot(i, "target", j + 1 if targets > 1 else None, q))
        else:
            slots.append(QubitSlot(i, "qubit", i + 1 if n > 1 else None, q))
    return slots


def available_qubits(model: CircuitModel, op: Operation, slot: QubitSlot) -> list[tuple[int, bool]]:
    """（量子位元, 能不能選）。已經被這個閘的其他位置用掉的不能選；目前接的那條能選（不改）。"""
    taken = {q for i, q in enumerate(op.qubits) if i != slot.index}
    return [(q, q not in taken) for q in range(model.num_qubits)]
