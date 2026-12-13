"""雜訊通道的註冊表：每種通道有參數的範圍、怎麼檢查、怎麼用 Aer 的官方函式建出誤差。

「一切皆註冊」：之後外掛要加新通道（api.noise_channels）也走這個註冊表。
介面（雜訊面板）依這裡的參數表自動產生欄位，不用另外寫一份。

每個通道有兩個互相對照的函式：
- `build`：回傳 Aer 的 `QuantumError`（模擬用）。
- `source`：回傳同一個誤差的 Python 程式碼文字（「Qiskit 程式碼」分頁與匯出的 .py 用）。
測試會確認兩者建出一模一樣的誤差。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from qcs.core.messages import lmsg
from qcs.core.registry import Registry

if TYPE_CHECKING:
    from qiskit_aer.noise import QuantumError

    from qcs.core.model.experiment import NoiseRule

READOUT = "readout"  # 讀取錯誤不是閘的誤差，另外處理


@dataclass(frozen=True)
class ParamSpec:
    name: str
    minimum: float
    maximum: float
    default: float
    unit: str = ""  # 顯示用的單位提示（t1、t2、gate_time 都是秒）


@dataclass
class ChannelSpec:
    id: str
    params: tuple[ParamSpec, ...]
    # 回傳 Aer 的 QuantumError：（參數, 閘的位元數）
    build: Callable[[dict[str, float], int], QuantumError] | None = None
    # 回傳同一個誤差的程式碼文字
    source: Callable[[dict[str, float], int], str] | None = None
    # 額外的檢查（範圍之外的規則，例如 T2 ≤ 2·T1）；不合就丟 ValueError
    check: Callable[[dict[str, float]], None] | None = None
    # 參數代入後是不是「什麼都不做」（例如機率 0）：是的話規劃時直接略過，和「快速設定」的行為一致
    is_identity: Callable[[dict[str, float]], bool] | None = None
    # 單位元通道用在雙位元閘時，對兩個位元各作用一份（張量積）。去極化本來就有 n 位元版，不需要。
    per_qubit: bool = True
    title_key: str = ""
    owner: str = "builtin"


NOISE_CHANNELS: Registry[ChannelSpec] = Registry("kind.noise_channel")


def _num(value: float) -> str:
    return repr(float(value))


def _prob(name: str) -> ParamSpec:
    return ParamSpec(name, 0.0, 1.0, 0.0)


def _single_qubit(
    id: str,
    params: tuple[ParamSpec, ...],
    expr: Callable[[dict[str, float]], str],
    make: Callable[[dict[str, float]], Any],
    *,
    check: Callable[[dict[str, float]], None] | None = None,
    identity: Callable[[dict[str, float]], bool] | None = None,
) -> ChannelSpec:
    """單位元通道的共通寫法：用在雙位元閘時，把單位元誤差對兩個位元各作用一份（張量積）。"""

    def build(p: dict[str, float], n: int) -> QuantumError:
        error = make(p)
        return error.tensor(error) if n == 2 else error

    def source(p: dict[str, float], n: int) -> str:
        text = expr(p)
        return text if n == 1 else f"{text}.tensor({text})"

    return ChannelSpec(
        id, params, build, source, check, identity, True, title_key=f"noise.channel.{id}"
    )


def _check_thermal(p: dict[str, float]) -> None:
    if p["t1"] <= 0 or p["t2"] <= 0:
        raise ValueError(lmsg("core.noise.channels.01"))
    if p["t2"] > 2 * p["t1"] + 1e-18:
        raise ValueError(lmsg("core.noise.channels.02"))


def _check_pauli(p: dict[str, float]) -> None:
    if p["px"] + p["py"] + p["pz"] > 1.0 + 1e-12:
        raise ValueError(lmsg("core.noise.channels.03"))


def _depolarizing_build(p: dict[str, float], n: int) -> QuantumError:
    from qiskit_aer.noise import depolarizing_error

    return depolarizing_error(p["p"], n)


def _pauli_error(terms: list[tuple[str, float]]) -> Any:
    from qiskit_aer.noise import pauli_error

    return pauli_error(terms)


def _amplitude_damping(p: dict[str, float]) -> QuantumError:
    from qiskit_aer.noise import amplitude_damping_error

    return amplitude_damping_error(p["gamma"])


def _phase_damping(p: dict[str, float]) -> QuantumError:
    from qiskit_aer.noise import phase_damping_error

    return phase_damping_error(p["gamma"])


def _thermal_relaxation(p: dict[str, float]) -> QuantumError:
    from qiskit_aer.noise import thermal_relaxation_error

    return thermal_relaxation_error(p["t1"], p["t2"], p["gate_time"])


def _register_builtin() -> None:
    # The GUI needs channel metadata before it needs the simulator.
    NOISE_CHANNELS.register(
        ChannelSpec(
            "depolarizing",
            (_prob("p"),),
            _depolarizing_build,
            lambda p, n: f"depolarizing_error({_num(p['p'])}, {n})",
            None,
            lambda p: p["p"] == 0.0,
            per_qubit=False,
            title_key="noise.channel.depolarizing",
        )
    )
    NOISE_CHANNELS.register(
        _single_qubit(
            "amplitude_damping",
            (_prob("gamma"),),
            lambda p: f"amplitude_damping_error({_num(p['gamma'])})",
            _amplitude_damping,
            identity=lambda p: p["gamma"] == 0.0,
        )
    )
    NOISE_CHANNELS.register(
        _single_qubit(
            "phase_damping",
            (_prob("gamma"),),
            lambda p: f"phase_damping_error({_num(p['gamma'])})",
            _phase_damping,
            identity=lambda p: p["gamma"] == 0.0,
        )
    )
    NOISE_CHANNELS.register(
        _single_qubit(
            "thermal_relaxation",
            (
                ParamSpec("t1", 0.0, 1.0, 50e-6, "s"),
                ParamSpec("t2", 0.0, 2.0, 70e-6, "s"),
                ParamSpec("gate_time", 0.0, 1.0, 50e-9, "s"),
            ),
            lambda p: (
                f"thermal_relaxation_error({_num(p['t1'])}, {_num(p['t2'])}, "
                f"{_num(p['gate_time'])})"
            ),
            _thermal_relaxation,
            check=_check_thermal,
        )
    )
    NOISE_CHANNELS.register(
        _single_qubit(
            "bit_flip",
            (_prob("p"),),
            lambda p: f'pauli_error([("X", {_num(p["p"])}), ("I", {_num(1 - p["p"])})])',
            lambda p: _pauli_error([("X", p["p"]), ("I", 1 - p["p"])]),
            identity=lambda p: p["p"] == 0.0,
        )
    )
    NOISE_CHANNELS.register(
        _single_qubit(
            "phase_flip",
            (_prob("p"),),
            lambda p: f'pauli_error([("Z", {_num(p["p"])}), ("I", {_num(1 - p["p"])})])',
            lambda p: _pauli_error([("Z", p["p"]), ("I", 1 - p["p"])]),
            identity=lambda p: p["p"] == 0.0,
        )
    )
    NOISE_CHANNELS.register(
        _single_qubit(
            "pauli",
            (_prob("px"), _prob("py"), _prob("pz")),
            lambda p: (
                f'pauli_error([("X", {_num(p["px"])}), ("Y", {_num(p["py"])}), '
                f'("Z", {_num(p["pz"])}), ("I", {_num(1 - p["px"] - p["py"] - p["pz"])})])'
            ),
            lambda p: _pauli_error(
                [
                    ("X", p["px"]),
                    ("Y", p["py"]),
                    ("Z", p["pz"]),
                    ("I", 1 - p["px"] - p["py"] - p["pz"]),
                ]
            ),
            check=_check_pauli,
            identity=lambda p: p["px"] == p["py"] == p["pz"] == 0.0,
        )
    )
    # 讀取錯誤：p01 = P(讀成 1 | 實際是 0)，p10 = P(讀成 0 | 實際是 1)。不是閘的誤差，沒有 build／source。
    NOISE_CHANNELS.register(
        ChannelSpec(READOUT, (_prob("p01"), _prob("p10")), title_key="noise.channel.readout")
    )


_register_builtin()


def gate_channels() -> list[ChannelSpec]:
    """會套在閘上的通道（不含讀取錯誤）。"""
    return [c for c in NOISE_CHANNELS if c.id != READOUT]


def channel_params(spec: ChannelSpec, given: dict[str, float]) -> dict[str, float]:
    """補上預設值並檢查範圍；多出來的參數、超出範圍的值用白話說明。"""
    names = {p.name for p in spec.params}
    extra = sorted(set(given) - names)
    if extra:
        raise ValueError(
            lmsg(
                "core.noise.channels.04",
                id=spec.id,
                extra=lmsg("sep.list").join(extra),
                v=lmsg("sep.list").join(sorted(names)),
            )
        )
    out: dict[str, float] = {}
    for p in spec.params:
        value = given.get(p.name, p.default)
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
        ):
            raise ValueError(lmsg("core.noise.channels.05", name=p.name, value=value))
        if not p.minimum <= value <= p.maximum:
            raise ValueError(
                lmsg(
                    "core.noise.channels.06",
                    name=p.name,
                    minimum=p.minimum,
                    maximum=p.maximum,
                    value=value,
                )
            )
        out[p.name] = float(value)
    if spec.check is not None:
        spec.check(out)
    return out


def validate_rule(rule: NoiseRule) -> None:
    """規則建立時就檢查：通道存在、參數合法、閘與位元的寫法正確。"""
    spec = NOISE_CHANNELS.get(rule.channel)
    if spec is None:
        known = lmsg("app.style.themes.05").join(c.id for c in NOISE_CHANNELS)
        raise ValueError(lmsg("core.noise.channels.07", channel=rule.channel, known=known))
    channel_params(spec, rule.param_dict)
    if rule.channel != READOUT:
        gates = rule.gates
        if isinstance(gates, str):
            if gates not in ("all_1q", "all_2q"):
                raise ValueError(lmsg("core.noise.channels.08", gates=gates))
        elif not gates or not all(isinstance(g, str) and g for g in gates):
            raise ValueError(lmsg("core.noise.channels.09"))
    if rule.qubits is not None:
        if not rule.qubits or any((not isinstance(q, int)) or q < 0 for q in rule.qubits):
            raise ValueError(lmsg("core.noise.channels.10"))
        if len(set(rule.qubits)) != len(rule.qubits):
            raise ValueError(lmsg("core.noise.channels.11"))
        if rule.gates == "all_2q" and len(rule.qubits) < 2:
            raise ValueError(lmsg("core.noise.channels.12"))


def rule_params(rule: NoiseRule) -> dict[str, float]:
    """補齊預設值後的參數。"""
    spec = NOISE_CHANNELS.get(rule.channel)
    assert spec is not None
    return channel_params(spec, rule.param_dict)
