"""電路的「過程」：理想的么正矩陣，以及含雜訊的通道（超算符）。給過程保真度用。

和態不同，過程描述的是電路對**所有**輸入態做了什麼，所以大小是 4ⁿ×4ⁿ（n 個位元），
位元數有上限（MAX_CHANNEL_QUBITS）。計算都交給 qiskit：理想的么正矩陣用
`Operator(circuit)`，含雜訊的通道用 Aer 的 superop 方法（雜訊模型和模擬用的同一個）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from qcs.core.analysis.info import AnalysisError
from qcs.core.convert import lower_for_noise, to_qiskit
from qcs.core.convert.to_qiskit import aer_unsupported_gates
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import NoiseProfile
from qcs.core.noise import build_noise_model

if TYPE_CHECKING:
    from qiskit.quantum_info import Operator, SuperOp

MAX_CHANNEL_QUBITS = 5  # 超算符是 4ⁿ×4ⁿ：5 個位元約 16 MB，再多就太大、太慢


def _unitary_circuit(model: CircuitModel, *, for_process: bool = True) -> Any:
    from qcs.core.convert import StateUnavailable

    if model.num_qubits > MAX_CHANNEL_QUBITS:
        raise AnalysisError(
            lmsg(
                "core.sim.channel.01",
                MAX_CHANNEL_QUBITS=MAX_CHANNEL_QUBITS,
                num_qubits=model.num_qubits,
            )
        )
    try:
        return to_qiskit(model, for_state=True)
    except StateUnavailable as exc:
        key = "core.sim.channel.02" if for_process else "core.sim.channel.03"
        raise AnalysisError(lmsg(key)) from exc


def circuit_operator(model: CircuitModel) -> Operator:
    """電路的理想么正矩陣（結尾的測量不算）。"""
    from qiskit.quantum_info import Operator

    return Operator(_unitary_circuit(model, for_process=False))


def noisy_channel(model: CircuitModel, noise: NoiseProfile) -> SuperOp:
    """電路在雜訊模型下的通道（超算符）。雜訊關閉時就是理想的么正過程。

    不含讀取錯誤：它發生在測量時，不屬於量子過程。
    """
    from qiskit import transpile
    from qiskit.quantum_info import SuperOp
    from qiskit_aer import AerSimulator

    circuit = _unitary_circuit(model)
    noise_model = build_noise_model(noise)
    if noise_model is None:
        return SuperOp(circuit)
    lowered = lower_for_noise(circuit, aer_unsupported_gates("superop"))
    lowered.save_superop()
    sim = AerSimulator(method="superop", noise_model=noise_model)
    compiled = transpile(lowered, sim, optimization_level=0)
    return SuperOp(sim.run(compiled).result().data()["superop"])
