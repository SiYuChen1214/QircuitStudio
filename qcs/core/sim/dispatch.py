"""模擬與讀取錯誤緩解要放在哪裡算：很快就算完的留在執行緒，其他放到工作行程（D2）。

Aer 從開始算到結束都握著 Python 的全域鎖（GIL），緩解用的 SciPy nnls 也一樣。放在執行緒裡算，介面
一樣會停住，按「取消」也要等它算完；所以留在執行緒的必須夠快。估計寧可高估：多送一個小電路到工作
行程，只多花幾十毫秒。
"""

from __future__ import annotations

from collections.abc import Iterator

from qcs.core.gates.custom import custom_name, is_custom
from qcs.core.mitigation import MAX_MITIGATION_QUBITS
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import Experiment
from qcs.core.noise.fake import fake_backend_name
from qcs.core.sim.backends import resolve_backend
from qcs.core.sim.service import MAX_FIDELITY_QUBITS

# 以下的單位都是「更新一個振幅」，4 核心實測最多約 3 奈秒
QUICK_CALL = 3e7  # 約 0.1 秒
RERUN_COST = 5000  # 每次取樣都重跑電路時，重跑一次的固定成本
RERUN_GATE_COST = 200  # 同上，每個閘另外的固定成本
SHOT_COST = 80  # 每次取樣、每個位元：抽樣、讀取錯誤、整理計數
CALIBRATION_COST = 250  # 緩解的兩個校正電路合計：每次取樣、每個位元

_IN_WORKER = ("builtin", "document")  # 內建的閘，以及隨電路一起送過去的自訂閘


def _used_gates(model: CircuitModel) -> Iterator[tuple[str, int]]:
    """用到的（閘, 位元數）；複合閘換成裡面的閘。"""
    for op in model.operations:
        definition = model.definitions.get(custom_name(op.gate), {}) if is_custom(op.gate) else {}
        inner = definition.get("operations")
        if inner:
            yield from ((str(item["gate"]), len(item["qubits"])) for item in inner)
        else:
            yield op.gate, len(op.qubits)


def _size(gate: str, qubits: int) -> int:
    """約等於幾個單、雙位元閘。含雜訊時，矩陣閘與 3 個位元以上的閘會先拆開（lower_for_noise）。"""
    if gate == "barrier":
        return 0
    if is_custom(gate):
        return 4**qubits
    return 1 if qubits <= 2 else min(2 ** (qubits + 1), 20 * qubits)


def _longest_call(model: CircuitModel, experiment: Experiment) -> float:
    """run_simulation 裡最久的那一次 Aer 呼叫，要更新幾個振幅。"""
    qubits, shots = model.num_qubits, experiment.shots
    gates = sum(_size(*used) for used in _used_gates(model)) + 2 * qubits  # 換基底的 H 與測量
    state = 2**qubits
    rerun = shots * (gates * (state + RERUN_GATE_COST) + RERUN_COST)
    sampling = SHOT_COST * shots * qubits
    if model.state_blocker() is not None:  # 有中途測量、重置、條件：沒有雜訊也要每次重跑
        return rerun + sampling
    if not experiment.noise.enabled:
        return gates * state + sampling
    density = gates * state**2
    if qubits <= MAX_FIDELITY_QUBITS:  # 保真度一定用密度矩陣算
        return density + sampling
    return min(density, rerun) + sampling  # Aer 自己選：取樣次數比 2ⁿ 多才用密度矩陣


def takes_long(model: CircuitModel, experiment: Experiment) -> bool:
    """在執行緒裡算會不會讓介面停住：看最久的那一次 Aer 呼叫，兩次呼叫之間介面與「取消」都有反應。"""
    if resolve_backend(experiment.backend).aer_method != "automatic":
        return True  # MPS 的時間看糾纏多強，估不準；有些對稱的電路還會讓 Aer 停不下來，甚至當掉
    if experiment.noise.enabled and fake_backend_name(experiment.noise.source):
        return True  # 假後端的雜訊模型要用 Python 建 1～4 秒，和介面搶 GIL
    return _longest_call(model, experiment) > QUICK_CALL


def worker_can_run(model: CircuitModel, experiment: Experiment) -> bool:
    """工作行程算不算得了。外掛只在主程式裡載入，用到它的閘或取樣後端就不行。"""
    parts = [resolve_backend(experiment.backend)]
    parts += [model.spec(gate) for gate, _qubits in _used_gates(model)]
    return all(part is not None and part.owner in _IN_WORKER for part in parts)


def mitigation_takes_long(model: CircuitModel, experiment: Experiment) -> bool:
    """讀取錯誤緩解在執行緒裡算會不會讓介面停住。做不了緩解的，馬上就有答案。"""
    qubits = model.num_qubits
    if not experiment.noise.enabled or model.has_explicit_measure():
        return False
    if qubits > MAX_MITIGATION_QUBITS:
        return False
    # 兩個校正電路是同一次呼叫。多算的 1 個位元，是每次取樣的固定成本
    calibration = CALIBRATION_COST * experiment.shots * (qubits + 1)
    solve = 8**qubits / 6  # nnls 解 2ⁿ × 2ⁿ 的矩陣，最多 2ⁿ 輪：9 個位元 0.07 秒，10 個 0.5 秒
    return max(calibration, solve) > QUICK_CALL
