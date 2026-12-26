"""Aer MPS 取樣會不會失真：估計截斷後的量子態和精確態的保真度。

MPS 的每個鍵最多保留 χ 個 Schmidt 係數，糾纏太強時多出來的會被丟掉，取樣的機率分布跟著改變。Aer 的
`mps_log_data` 會列出每次丟掉的權重 ε，把 (1 − ε) 全部乘起來就是保真度的估計（Zhou、Stoudenmire、
Waintal，PRX 10, 041038，式 17）。這條式子假設各次截斷的誤差正負隨機；同一組閘一直重複的電路（例如
Trotter 演化）誤差會往同一個方向累積，實際的保真度會比估計值低一些。

- 含雜訊時，每次取樣抽到的雜訊不同，糾纏與截斷也不同，只看理想電路會漏掉。這裡重跑實際執行的前幾次
  取樣（Aer 第 i 次取樣的種子是 seed + i），再取平均。
- **只能在專用的行程裡執行**（`qcs.gui.jobs.runner` 的 checker，不和取樣共用）：這份記錄是整個行程共用的，
  Aer 沒有替它上鎖，也不會清掉。同時有別的 MPS 模擬在跑就會寫壞記憶體，讓整個行程當掉。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from statistics import fmean
from typing import Any

from qcs.core.convert.to_qiskit import aer_unsupported_gates
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel
from qcs.core.noise import build_noise_model
from qcs.core.sim.backends import AerOptions, has_control_flow
from qcs.core.sim.service import SimRequest, sampled_circuit

TRAJECTORIES = 8  # 單條軌跡的保真度起伏實測最多約 0.24（標準差），平均 8 條就分得出有沒有失真
# 低於這個值就警告。F ≥ 0.99 時，任何測量的機率分布和精確值的總變差距離都不超過 √(1 − F) = 0.1
RELIABLE_FIDELITY = 0.99

_DISCARDED = re.compile(r"discarded_value=([0-9.eE+-]+)")


@dataclass(frozen=True)
class MpsFidelity:
    """截斷後的量子態和精確態的估計保真度，1 是沒有失真。"""

    ideal: float
    noisy: float | None  # 各條雜訊軌跡的平均；雜訊關閉時是 None

    @property
    def distorted(self) -> bool:
        return self.ideal < RELIABLE_FIDELITY or (
            self.noisy is not None and self.noisy < RELIABLE_FIDELITY
        )

    def describe(self) -> str:
        """「理想約 1.000、含雜訊約 0.18」：執行紀錄與結果上方的提示共用。"""
        if self.noisy is None:
            return lmsg("core.sim.truncation.01", ideal=_short(self.ideal))
        return lmsg("core.sim.truncation.02", ideal=_short(self.ideal), noisy=_short(self.noisy))


def _short(value: float) -> str:
    """估計值印 2 位就夠；接近 1 時多印一位，才看得出是低於還是高於 0.99。"""
    return f"{value:.3f}" if value >= 0.985 else f"{value:.2f}"


def _mean_fidelity(qc: Any, options: AerOptions, noise_model: Any, seed: int, shots: int) -> float:
    from qiskit import QuantumCircuit, transpile
    from qiskit_aer import AerSimulator

    # 檢查和真正的取樣同時進行，只用 1 個執行緒，盡量不和它搶核心
    settings = {**dict(options), "mps_log_data": True, "max_parallel_threads": 1}
    if has_control_flow(qc):
        settings["enable_truncation"] = False
    if noise_model is not None:
        settings["noise_model"] = noise_model
    sim = AerSimulator(**settings)

    def log_after(circuit: Any, shot_seed: int) -> str:
        # 一次只跑一條軌跡：好幾條同時寫那份共用的記錄會寫壞記憶體（實測每次都當掉）
        result = sim.run(circuit, shots=1, seed_simulator=shot_seed).result()
        return result.results[0].metadata["MPS_log_data"].strip("{}")

    compiled = transpile(qc, sim, optimization_level=0)
    empty = QuantumCircuit(1)
    empty.measure_all()
    seen = len(log_after(empty, seed))  # 記錄從行程開始就一直累加，先跑空電路知道這次從哪裡算起
    fidelities = []
    for i in range(shots):
        log = log_after(compiled, seed + i)
        fidelities.append(math.prod(1 - float(w) for w in _DISCARDED.findall(log[seen:])))
        seen = len(log)
    return fmean(fidelities)


def estimate_mps_fidelity(request: SimRequest, options: AerOptions) -> MpsFidelity:
    """options：取樣後端的 AerSimulator 參數。外掛的後端在獨立行程裡查不到，所以由呼叫端傳進來。"""
    exp = request.experiment
    model = CircuitModel.from_snapshot(request.circuit)
    basis = exp.bases[0]  # 換基底只多了單位元閘，不會改變截斷，看其中一個就夠
    shots = min(TRAJECTORIES, exp.shots)
    # 理想電路沒有中途測量、重置與條件時，每次取樣都是同一個量子態，跑一次就好
    ideal_shots = 1 if model.state_blocker() is None else shots
    ideal = _mean_fidelity(sampled_circuit(model, basis), options, None, exp.seed, ideal_shots)
    noise_model = build_noise_model(exp.noise)
    if noise_model is None:
        return MpsFidelity(ideal, None)
    noisy_circuit = sampled_circuit(model, basis, aer_unsupported_gates("matrix_product_state"))
    return MpsFidelity(ideal, _mean_fidelity(noisy_circuit, options, noise_model, exp.seed, shots))
