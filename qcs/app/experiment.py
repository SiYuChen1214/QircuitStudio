"""設定 → 實驗（Experiment）。實驗卡片、執行命令、程式碼面板都從同一個地方取得實驗設定。"""

from __future__ import annotations

import hashlib
import json

from qcs.app.settings import Settings
from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from qcs.core.noise.profile_io import rules_from_list, rules_to_list
from qcs.core.sim.backends import effective_backend_id


def experiment_from_settings(s: Settings) -> Experiment:
    bases = ("Z", "X") if s.get("sim.run_both_bases") else (s.get("sim.basis"),)
    return Experiment(
        bases=bases,
        shots=s.get("sim.shots"),
        seed=s.get("sim.seed"),
        backend=effective_backend_id(s.get("sim.backend")),
        noise=NoiseProfile(
            enabled=s.get("sim.noise_enabled"),
            p1=float(s.get("sim.p1")),
            p2=float(s.get("sim.p2")),
            readout=float(s.get("sim.readout")),
            rules=rules_from_list(s.get("sim.noise_rules")),
            source=s.get("sim.noise_source") or None,
        ),
    )


def apply_experiment(s: Settings, exp: Experiment) -> None:
    """把一份實驗設定寫回設定（開啟專案檔時使用）。"""
    values = {
        "sim.run_both_bases": len(exp.bases) > 1,
        "sim.basis": exp.bases[0],
        "sim.shots": exp.shots,
        "sim.seed": exp.seed,
        "sim.noise_enabled": exp.noise.enabled,
        "sim.p1": exp.noise.p1,
        "sim.p2": exp.noise.p2,
        "sim.readout": exp.noise.readout,
        "sim.noise_rules": rules_to_list(exp.noise.rules),
        "sim.noise_source": exp.noise.source or "",
    }
    # Validate the whole experiment before changing any live setting or document.
    for key, value in values.items():
        s.validate(key, value)
    for key, value in values.items():
        s.set(key, value)


def apply_noise_profile(s: Settings, profile: NoiseProfile) -> None:
    """載入一份雜訊設定（雜訊面板的「載入」）。只動雜訊的部分，shots、seed 等不變。"""
    s.set("sim.noise_enabled", profile.enabled)
    s.set("sim.p1", profile.p1)
    s.set("sim.p2", profile.p2)
    s.set("sim.readout", profile.readout)
    s.set("sim.noise_rules", rules_to_list(profile.rules))
    s.set("sim.noise_source", profile.source or "")


# 影響模擬結果的設定（改了其中任何一個，已經算出來的結果就和目前的設定不一致了）
_SIM_KEYS = (
    "sim.shots",
    "sim.seed",
    "sim.random_seed",
    "sim.basis",
    "sim.run_both_bases",
    "sim.noise_enabled",
    "sim.p1",
    "sim.p2",
    "sim.readout",
    "sim.noise_rules",
    "sim.noise_source",
    "sim.backend",
)


def config_hash(model: CircuitModel, s: Settings) -> str:
    """「電路內容＋所有模擬設定」的雜湊。

    結果過期與否看這個，不看文件的修改次數：改了又 Undo 回原狀，雜湊會回到一樣，
    結果自動恢復為有效。"""
    payload = {"circuit": model.snapshot(), "settings": {k: s.get(k) for k in _SIM_KEYS}}
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
