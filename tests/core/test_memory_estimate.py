"""記憶體估算：MPS 看鍵維度上限，不看 2ⁿ；其他模擬方法的估算和以前相同。"""

from __future__ import annotations

import pytest

from qcs.core import resources
from qcs.core.resources import check_memory, estimate_bytes

GB = 1024**3
MPS = "matrix_product_state"


def pretend_cores(monkeypatch, count: int | None) -> None:
    monkeypatch.setattr(resources.os, "cpu_count", lambda: count)


# 實測：Linux、qiskit-aer 0.18.4，30 位元的隨機電路加上雜訊，把鍵維度撐到上限。整個執行（取樣與截斷
# 檢查兩個行程）的 RSS 峰值比開始前多幾 MB，3 次取最大。量測方式見 ARCHITECTURE.md 5.3
@pytest.mark.parametrize(
    ("bond_dimension", "cores", "measured_mb"),
    [(64, 1, 19.7), (64, 4, 39.2), (64, 16, 105.9), (64, 32, 198.1), (128, 4, 106.2)],
)
def test_mps_estimate_matches_the_measured_peak(
    monkeypatch, bond_dimension, cores, measured_mb
) -> None:
    """電路物件等和鍵維度無關的用量沒有算進去，核心少的時候估算會低幾 MB。"""
    pretend_cores(monkeypatch, cores)
    estimate = estimate_bytes(30, MPS, bond_dimension=bond_dimension) / 1024**2
    assert measured_mb - 5 < estimate < 2 * measured_mb


@pytest.mark.parametrize("num_qubits", [24, 30])
def test_mps_estimate_counts_one_copy_per_core_and_one_for_the_truncation_check(
    monkeypatch, num_qubits
) -> None:
    pretend_cores(monkeypatch, 4)
    one_copy = num_qubits * 2 * 64**2 * 16
    assert estimate_bytes(num_qubits, MPS, bond_dimension=64) == one_copy * (4 + 1) * 2


def test_unknown_core_count_is_treated_as_one(monkeypatch) -> None:
    """`os.cpu_count()` 查不到時回傳 None。"""
    pretend_cores(monkeypatch, None)
    unknown = estimate_bytes(30, MPS, bond_dimension=64)
    pretend_cores(monkeypatch, 1)
    assert unknown == estimate_bytes(30, MPS, bond_dimension=64)


@pytest.mark.parametrize("bond_dimension", [1, 64, 1024, 2**15, None])
def test_mps_estimate_is_never_stricter_than_the_statevector_estimate(
    monkeypatch, bond_dimension
) -> None:
    """上限很大或沒有上限時，最壞情況會超過狀態向量。以前能執行的電路不能因此被擋下來。"""
    pretend_cores(monkeypatch, 64)
    for n in range(1, 31):
        assert estimate_bytes(n, MPS, bond_dimension=bond_dimension) <= estimate_bytes(n)


def test_mps_without_a_limit_is_estimated_like_a_statevector() -> None:
    assert estimate_bytes(30, MPS) == estimate_bytes(30)


def test_large_mps_circuit_fits_where_the_statevector_does_not() -> None:
    assert check_memory(30, "statevector", 8 * GB).level == "block"
    assert check_memory(30, MPS, 8 * GB, bond_dimension=64).level == "ok"


@pytest.mark.parametrize(
    ("available_gb", "warned", "blocked"), [(8, [27, 28], [29, 30]), (16, [28, 29], [30])]
)
def test_statevector_thresholds_stay_the_same(available_gb, warned, blocked) -> None:
    levels = {n: check_memory(n, "statevector", available_gb * GB).level for n in range(1, 31)}
    assert [n for n, level in levels.items() if level == "warn"] == warned
    assert [n for n, level in levels.items() if level == "block"] == blocked
