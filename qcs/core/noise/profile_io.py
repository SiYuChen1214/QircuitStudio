"""雜訊設定的存檔格式（dict／JSON）。專案檔裡的實驗設定與獨立的雜訊設定檔共用同一份寫法。

鐵則（CONVENTIONS.md 第 8 條）：獨立的雜訊設定檔有自己的 `format_version`。改格式時，
把 NOISE_FORMAT_VERSION 加 1，在 NOISE_MIGRATIONS 加升級函式，並附舊版的測試檔。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from qcs.core.messages import lmsg
from qcs.core.model.experiment import NoiseProfile, NoiseRule

NOISE_FORMAT_VERSION = 1
KIND = "qircuit-noise-profile"  # 檔案裡的 "kind"：避免把別種 JSON 誤當成雜訊設定

NoiseMigration = Callable[[dict[str, Any]], dict[str, Any]]
NOISE_MIGRATIONS: dict[int, NoiseMigration] = {}  # 鍵是「舊版本」


class NoiseFormatError(ValueError):
    """雜訊設定檔打不開。訊息是給使用者看的白話文。"""


def rule_to_dict(rule: NoiseRule) -> dict[str, Any]:
    return {
        "channel": rule.channel,
        "params": rule.param_dict,
        "gates": rule.gates if isinstance(rule.gates, str) else list(rule.gates),
        "qubits": None if rule.qubits is None else list(rule.qubits),
        "enabled": rule.enabled,
    }


def _enabled(data: dict[str, Any]) -> bool:
    value = data.get("enabled", True)
    if not isinstance(value, bool):
        raise ValueError(lmsg("core.noise.profile_io.09"))
    return value


def rule_from_dict(data: Any) -> NoiseRule:
    """一條規則；壞掉的內容（不是字典、參數不合法…）丟出說明得出來的 ValueError。"""
    if not isinstance(data, dict):
        raise ValueError(lmsg("core.noise.profile_io.01"))
    gates = data.get("gates", "all_1q")
    qubits = data.get("qubits")
    if qubits is not None and (
        not isinstance(qubits, (list, tuple)) or any(type(q) is not int for q in qubits)
    ):
        raise ValueError(lmsg("core.noise.profile_io.10"))
    params = data.get("params", {})
    if not isinstance(params, dict):
        raise ValueError(lmsg("core.noise.profile_io.02"))
    return NoiseRule.make(
        str(data.get("channel", "")),
        gates=gates if isinstance(gates, str) else list(gates),
        qubits=None if qubits is None else list(qubits),
        enabled=_enabled(data),
        **params,
    )


def rules_to_list(rules: tuple[NoiseRule, ...]) -> list[dict[str, Any]]:
    return [rule_to_dict(r) for r in rules]


def rules_from_list(items: Any) -> tuple[NoiseRule, ...]:
    if not isinstance(items, (list, tuple)):
        raise ValueError(lmsg("core.noise.profile_io.03"))
    rules = []
    for i, item in enumerate(items, start=1):
        try:
            rules.append(rule_from_dict(item))
        except (ValueError, TypeError) as exc:
            raise ValueError(lmsg("core.noise.profile_io.04", i=i, exc=exc)) from exc
    return tuple(rules)


def profile_to_dict(profile: NoiseProfile) -> dict[str, Any]:
    """專案檔的 `experiment.noise` 也用這個（沒有 format_version，跟著專案檔的版本走）。"""
    return {
        "enabled": profile.enabled,
        "p1": profile.p1,
        "p2": profile.p2,
        "readout": profile.readout,
        "rules": rules_to_list(profile.rules),
        "name": profile.name,
        "source": profile.source,
    }


def profile_from_dict(data: dict[str, Any]) -> NoiseProfile:
    """沒有的欄位用預設值（舊的專案檔沒有 rules、name、source）。"""
    source = data.get("source")
    return NoiseProfile(
        enabled=_enabled(data),
        p1=float(data.get("p1", 0.01)),
        p2=float(data.get("p2", 0.05)),
        readout=float(data.get("readout", 0.03)),
        rules=rules_from_list(data.get("rules", [])),
        name=str(data.get("name", "")),
        source=None if source is None else str(source),
    )


# ── 獨立的雜訊設定檔 ────────────────────────────────────────────────────
def to_file_dict(profile: NoiseProfile) -> dict[str, Any]:
    return {"format_version": NOISE_FORMAT_VERSION, "kind": KIND, **profile_to_dict(profile)}


def from_file_dict(data: Any) -> NoiseProfile:
    """讀雜訊設定檔的內容；版本比程式新、不是雜訊設定、內容壞掉，都用白話說明。"""
    if not isinstance(data, dict) or data.get("kind") != KIND:
        raise NoiseFormatError(lmsg("core.noise.profile_io.05"))
    version = data.get("format_version")
    if not isinstance(version, int) or version < 1:
        raise NoiseFormatError(lmsg("core.noise.profile_io.06"))
    if version > NOISE_FORMAT_VERSION:
        raise NoiseFormatError(
            lmsg(
                "core.noise.profile_io.07",
                version=version,
                NOISE_FORMAT_VERSION=NOISE_FORMAT_VERSION,
            )
        )
    while version < NOISE_FORMAT_VERSION:
        data = NOISE_MIGRATIONS[version](data)
        version += 1
    try:
        return profile_from_dict(data)
    except (ValueError, TypeError) as exc:
        raise NoiseFormatError(lmsg("core.noise.profile_io.08", exc=exc)) from exc
