"""把一份雜訊設定（NoiseProfile）排成「要加進 Aer 的誤差清單」。

Aer 的規則有個陷阱：對某些位元「單獨指定」的誤差，會**取代**（不是疊加）同一個閘的「全部位元」誤差。
如果規則直接一條一條加進去，「所有單位元閘去極化」加上「q0 的 x 閘熱弛豫」會讓 q0 的 x 閘
失去去極化，和使用者看到的規則不一樣。所以這裡自己算好每個（閘, 位元）最後要套的誤差：

1. 快速設定（p1、p2）當成最前面的兩條去極化規則，再接 `profile.rules`（只取啟用的）。
2. 對每個閘，找出所有符合的規則，**依規則的順序依序作用**（誤差 1 之後接誤差 2…，用 `compose`）。
3. 沒指定位元的規則是「全部位元」的誤差；有指定位元的規則，在它指定的位元（雙位元閘：位元對）上，
   會得到「全部位元的規則＋這條規則」的合併誤差。
4. 完全相同的誤差合併成一次 `add_*_quantum_error` 呼叫，所以沒有進階規則時，
   建出來的 NoiseModel 和以前的完全一樣。

單位元通道（振幅阻尼、相位阻尼、熱弛豫、位元翻轉、相位翻轉、Pauli）用在雙位元閘上時，
對兩個位元各作用一份（張量積）；去極化本來就有 n 位元版。

讀取錯誤另外處理（`plan_readout`）：沒指定位元的規則取代快速設定的讀取錯誤；有指定位元的，
只改那幾個位元；同一個位元有多條規則時以後面的為準（讀取錯誤是機率矩陣，不是可以疊加的通道）。
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations
from typing import TYPE_CHECKING

from qcs.core.messages import lmsg
from qcs.core.model.experiment import ALL_1Q, ALL_2Q, NoiseProfile, NoiseRule
from qcs.core.noise.channels import NOISE_CHANNELS, READOUT, rule_params

if TYPE_CHECKING:
    from qiskit_aer.noise import QuantumError

Step = tuple[str, tuple[tuple[str, float], ...]]  # （通道代號, 參數）


@dataclass(frozen=True)
class GateError:
    """一次 `add_all_qubit_quantum_error`（qubits 是 None）或 `add_quantum_error` 的呼叫。"""

    gates: tuple[str, ...]  # Qiskit 指令名稱
    qubits: tuple[int, ...] | None
    steps: tuple[Step, ...]  # 依序作用
    num_qubits: int  # 閘的位元數（1 或 2）


@dataclass(frozen=True)
class ReadoutPlan:
    qubits: tuple[int, ...] | None  # None＝全部位元
    p01: float  # P(讀成 1 | 實際是 0)
    p10: float  # P(讀成 0 | 實際是 1)


def quick_rules(profile: NoiseProfile) -> list[NoiseRule]:
    """快速設定 p1、p2 對應的去極化規則（機率 0 就不產生）。"""
    rules: list[NoiseRule] = []
    if profile.p1 > 0:
        rules.append(NoiseRule.make("depolarizing", gates=ALL_1Q, p=profile.p1))
    if profile.p2 > 0:
        rules.append(NoiseRule.make("depolarizing", gates=ALL_2Q, p=profile.p2))
    return rules


def active_rules(profile: NoiseProfile) -> list[NoiseRule]:
    """依序要套用的閘誤差規則：快速設定在前，再來是啟用中的進階規則（不含讀取錯誤）。"""
    return quick_rules(profile) + [r for r in profile.rules if r.enabled and r.channel != READOUT]


def _arities() -> dict[str, int]:
    from qcs.core.noise.build import noisy_gate_names

    one, two = noisy_gate_names()
    return {**dict.fromkeys(one, 1), **dict.fromkeys(two, 2)}


def _target_gates(rule: NoiseRule, arity: dict[str, int]) -> list[str]:
    """規則對應到的閘名稱（依閘清單的順序）。名稱不存在就丟白話的錯誤。"""
    if rule.gates == ALL_1Q:
        return [g for g, n in arity.items() if n == 1]
    if rule.gates == ALL_2Q:
        return [g for g, n in arity.items() if n == 2]
    unknown = [g for g in rule.gates if g not in arity]
    if unknown:
        raise ValueError(
            lmsg(
                "core.noise.plan.01",
                unknown=lmsg("sep.list").join(unknown),
                arity=lmsg("sep.list").join(arity),
            )
        )
    return [g for g in arity if g in rule.gates]


def _keys(gate_arity: int, qubits: tuple[int, ...]) -> list[tuple[int, ...]]:
    """規則指定的位元清單，對這個閘來說有哪些（位元）組合：單位元閘是每個位元，雙位元閘是有順序的位元對。"""
    if gate_arity == 1:
        return [(q,) for q in qubits]
    return list(permutations(qubits, 2))


def _step(rule: NoiseRule) -> Step | None:
    spec = NOISE_CHANNELS.get(rule.channel)
    assert spec is not None
    params = rule_params(rule)
    if spec.is_identity is not None and spec.is_identity(params):
        return None  # 什麼都不做的步驟（例如機率 0）直接略過
    return rule.channel, tuple(sorted(params.items()))


def plan_gate_errors(profile: NoiseProfile) -> list[GateError]:
    arity = _arities()
    # 每個閘：依規則順序的（位元限制, 步驟）
    entries: dict[str, list[tuple[tuple[int, ...] | None, Step]]] = {g: [] for g in arity}
    for rule in active_rules(profile):
        step = _step(rule)
        if step is None:
            continue
        for gate in _target_gates(rule, arity):
            entries[gate].append((rule.qubits, step))

    # 分組時要連「閘的位元數」一起看：同樣的步驟用在 1 位元閘和 2 位元閘上，建出來的誤差不一樣
    global_groups: dict[tuple[int, tuple[Step, ...]], list[str]] = {}
    local_groups: dict[tuple[int, tuple[int, ...], tuple[Step, ...]], list[str]] = {}
    for gate, items in entries.items():
        if not items:
            continue
        n = arity[gate]
        steps = tuple(step for qubits, step in items if qubits is None)
        if steps:
            global_groups.setdefault((n, steps), []).append(gate)
        keys: dict[tuple[int, ...], None] = {}
        for qubits, _ in items:
            if qubits is not None:
                keys.update(dict.fromkeys(_keys(n, qubits)))
        for key in keys:
            merged = tuple(
                step for qubits, step in items if qubits is None or set(key) <= set(qubits)
            )
            local_groups.setdefault((n, key, merged), []).append(gate)

    plan = [GateError(tuple(gates), None, steps, n) for (n, steps), gates in global_groups.items()]
    plan += [
        GateError(tuple(gates), key, steps, n) for (n, key, steps), gates in local_groups.items()
    ]
    return plan


def plan_readout(profile: NoiseProfile) -> list[ReadoutPlan]:
    base: ReadoutPlan | None = (
        ReadoutPlan(None, profile.readout, profile.readout) if profile.readout > 0 else None
    )
    per_qubit: dict[int, ReadoutPlan] = {}
    for rule in profile.rules:
        if not rule.enabled or rule.channel != READOUT:
            continue
        p = rule_params(rule)
        if rule.qubits is None:
            base = ReadoutPlan(None, p["p01"], p["p10"]) if (p["p01"] or p["p10"]) else None
            per_qubit.clear()  # 之後的「全部位元」規則取代前面所有的設定
        else:
            for q in rule.qubits:
                per_qubit[q] = ReadoutPlan((q,), p["p01"], p["p10"])
    return ([base] if base is not None else []) + list(per_qubit.values())


def build_error(error: GateError) -> QuantumError:
    """用 Aer 的官方函式組出這次呼叫要加的誤差（依序 compose）。"""
    result: QuantumError | None = None
    for channel, params in error.steps:
        spec = NOISE_CHANNELS.get(channel)
        assert spec is not None and spec.build is not None
        step_error = spec.build(dict(params), error.num_qubits)
        result = step_error if result is None else result.compose(step_error)
    assert result is not None
    return result


def error_source(error: GateError) -> str:
    """同一個誤差的 Python 程式碼文字（Aer 的函式與 .compose／.tensor）。"""
    parts = []
    for channel, params in error.steps:
        spec = NOISE_CHANNELS.get(channel)
        assert spec is not None and spec.source is not None
        parts.append(spec.source(dict(params), error.num_qubits))
    text = parts[0]
    for part in parts[1:]:
        text += f".compose({part})"
    return text
