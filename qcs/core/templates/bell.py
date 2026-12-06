"""四種 Bell 態。q0 是控制位元、q1 是目標位元。

| 範本 | 電路 | 狀態（位元字串最右邊是 q0）|
| --- | --- | --- |
| bell.phi_plus | H(q0), CX(q0→q1) | (|00⟩+|11⟩)/√2 |
| bell.phi_minus | X(q0), H(q0), CX | (|00⟩−|11⟩)/√2 |
| bell.psi_plus | H(q0), CX, X(q1) | (|01⟩+|10⟩)/√2 |
| bell.psi_minus | X(q0), H(q0), CX, X(q1) | (|01⟩−|10⟩)/√2（差一個整體相位）|
"""

from __future__ import annotations

from qcs.core.templates.registry import TEMPLATES, Template

_BELL = {
    "bell.phi_plus": (("h", (0,)), ("cx", (0, 1))),
    "bell.phi_minus": (("x", (0,)), ("h", (0,)), ("cx", (0, 1))),
    "bell.psi_plus": (("h", (0,)), ("cx", (0, 1)), ("x", (1,))),
    "bell.psi_minus": (("x", (0,)), ("h", (0,)), ("cx", (0, 1)), ("x", (1,))),
}

# Φ⁺ 與 Φ⁻、Ψ⁺ 與 Ψ⁻ 的差別只在相對相位，Z 基底分不出來，X 基底才看得到
_BASIS = {"bell.phi_plus": "Z", "bell.phi_minus": "X", "bell.psi_plus": "Z", "bell.psi_minus": "X"}

for _id, _ops in _BELL.items():
    if _id not in TEMPLATES:
        TEMPLATES.register(Template(id=_id, num_qubits=2, operations=_ops, basis=_BASIS[_id]))
