"""測試專用：Bell 雜訊實驗的設定（p1=0.01、p2=0.05、e=0.03、4096 shots、seed 42）。

這組數字原本是正式版的「作業預設」命令；正式版已經拿掉那個命令，
但很多測試要一個固定、已知解析值的雜訊設定，所以搬到這裡，只給測試用。
"""

from __future__ import annotations

from qcs.app.settings import Settings
from qcs.core.model import homework_experiment


def apply_noise_preset(s: Settings) -> None:
    exp = homework_experiment()
    s.set("sim.run_both_bases", True)
    s.set("sim.shots", exp.shots)
    s.set("sim.seed", exp.seed)
    s.set("sim.noise_enabled", True)
    s.set("sim.p1", exp.noise.p1)
    s.set("sim.p2", exp.noise.p2)
    s.set("sim.readout", exp.noise.readout)
    s.set("sim.noise_rules", [])
    s.set("sim.noise_source", "")


def apply_bell_noise_preset(ctx) -> bool:
    """載入 Bell 範本並套用上面的雜訊設定（舊的 experiment.homework_preset 命令做的事）。"""
    ctx.run_command("template.load.bell.phi_plus")
    apply_noise_preset(ctx.settings)
    return True
