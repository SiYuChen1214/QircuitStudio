"""真機結果和模擬並排比較用的計算（不碰 Qt）。

比的是**當時送出的電路**（工作紀錄裡的 snapshot），不是編輯器裡現在的電路。
- 理想：精確模擬（Aer，無雜訊），同樣的 shots。
- 假後端的雜訊模擬：如果有對應的假後端（`ibm_sherbrooke` → `FakeSherbrooke`），用它的校正資料模擬
  （那是某一天的快照，和這次真機的狀況不會完全一樣，只是參考）。
"""

from __future__ import annotations

from qcs.core.model import Experiment, NoiseProfile
from qcs.core.noise.fake import fake_backend_names, source_for
from qcs.core.resources import available_memory, check_memory
from qcs.core.sim import SimRequest, run_simulation

from .store import JobRecord

SEED = 42  # 模擬取樣用的固定種子（可重現）


def fake_name_for(backend: str) -> str | None:
    """真機名稱 → 對應的假後端名稱；沒有就是 None。示範模式的後端本身就是假後端，直接用。"""
    if backend in fake_backend_names():
        return backend
    base = backend.removeprefix("ibm_").replace("_", " ").title().replace(" ", "")
    for candidate in (f"Fake{base}", f"Fake{base}V2"):
        if candidate in fake_backend_names():
            return candidate
    return None


def can_simulate(record: JobRecord) -> bool:
    """這台電腦的記憶體夠不夠算這個電路。真機可以跑 30 個位元，模擬卻要 2ⁿ 個振幅。"""
    n = record.circuit.get("num_qubits", 0)
    return check_memory(n, "statevector", available_memory()).level != "block"


def ideal_counts(record: JobRecord) -> dict[str, int]:
    exp = Experiment(bases=("Z",), shots=record.shots, seed=SEED, noise=NoiseProfile(enabled=False))
    return run_simulation(SimRequest(record.circuit, exp, 0)).bases["Z"].ideal_counts


def noisy_counts(record: JobRecord, fake_name: str) -> dict[str, int]:
    noise = NoiseProfile(enabled=True, source=source_for(fake_name))
    exp = Experiment(bases=("Z",), shots=record.shots, seed=SEED, noise=noise)
    result = run_simulation(SimRequest(record.circuit, exp, 0)).bases["Z"]
    assert result.noisy_counts is not None
    return result.noisy_counts


def tv_distance(a: dict[str, int], b: dict[str, int]) -> float:
    """兩組計數的總變差距離（先各自換成機率）。0＝一樣，1＝完全不重疊。"""
    na, nb = sum(a.values()) or 1, sum(b.values()) or 1
    keys = set(a) | set(b)
    return 0.5 * sum(abs(a.get(k, 0) / na - b.get(k, 0) / nb) for k in keys)


def result_bits(record: JobRecord) -> int:
    """結果位元字串的長度（用在直方圖的橫軸）。"""
    keys = list(record.counts or {})
    return len(keys[0]) if keys else 1
