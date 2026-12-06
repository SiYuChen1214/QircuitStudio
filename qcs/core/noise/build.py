"""NoiseProfile → Aer 的 NoiseModel。

作業的雜訊模型：單位元閘去極化 p1、雙位元閘去極化 p2、每個位元的讀取錯誤 e。
去極化通道：E(ρ) = (1-p)ρ + p·I/d。進階規則（其他通道、指定閘與位元）見 plan.py。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from qcs.core.gates import GATES
from qcs.core.model.experiment import NoiseProfile

if TYPE_CHECKING:
    from qiskit_aer.noise import NoiseModel


def noisy_gate_names() -> tuple[list[str], list[str]]:
    """（單位元閘名稱, 雙位元閘名稱），名稱是 Qiskit 的指令名稱。包含 X 基底用的 h。"""
    one: list[str] = []
    two: list[str] = []
    for spec in GATES:
        if spec.category == "measure":  # 測量、重置、隔板不是「閘」，不掛去極化（讀取錯誤另外處理）
            continue
        name = spec.instruction().name
        target = one if spec.num_qubits == 1 else two if spec.num_qubits == 2 else None
        if target is not None and name not in target:
            target.append(name)
    return one, two


def basis_gate_names() -> list[str]:
    """含雜訊模擬時要保留原樣的指令名稱（產生的 Qiskit 程式碼也用同一份）。"""
    from qcs.core.convert.to_qiskit import aer_unsupported_gates

    one, two = noisy_gate_names()
    lacking = set(aer_unsupported_gates("automatic"))
    return [name for name in one + two if name not in lacking] + ["unitary"]


def build_noise_model(profile: NoiseProfile) -> NoiseModel | None:
    """雜訊關閉時回傳 None（使用理想模擬器）。規則怎麼組成見 `qcs.core.noise.plan`。"""
    if not profile.enabled:
        return None
    from qcs.core.noise.fake import fake_backend_name, fake_noise_model

    backend = fake_backend_name(profile.source)
    if backend is not None:  # 假後端：用官方的 NoiseModel.from_backend，快速設定與規則不套用
        return fake_noise_model(backend)

    from qiskit_aer.noise import NoiseModel, ReadoutError

    from qcs.core.noise.plan import build_error, plan_gate_errors, plan_readout

    model = NoiseModel()
    # 基底一律列出「所有會套雜訊、Aer 支援的閘」，再加上 unitary（lower_for_noise 把 CH、iSWAP
    # 換成的帶標籤矩陣閘）。Aer 的基底只含「有掛雜訊」的閘：p2 = 0 時 CZ、CP、SWAP… 會被轉譯拆成
    # CX 加單位元閘，單位元閘又各自多套一次 p1。每個閘原樣模擬，雜訊才會正好套一次。
    model.add_basis_gates(basis_gate_names())
    for item in plan_gate_errors(profile):
        error = build_error(item)
        if item.qubits is None:
            model.add_all_qubit_quantum_error(error, list(item.gates))
        else:
            model.add_quantum_error(error, list(item.gates), list(item.qubits))
    for item in plan_readout(profile):
        readout = ReadoutError([[1 - item.p01, item.p01], [item.p10, 1 - item.p10]])
        if item.qubits is None:
            model.add_all_qubit_readout_error(readout)
        else:
            model.add_readout_error(readout, list(item.qubits))
    return model
