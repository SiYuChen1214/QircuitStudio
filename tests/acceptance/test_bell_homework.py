"""作業驗收標準（ROADMAP 階段 1）。從第 1 階段起永遠不能壞。

條件：Bell 範本（q0 加 H，再 CNOT q0→q1）、雜訊 p1=0.01、p2=0.05、讀取錯誤 e=0.03、
4096 shots、seed 42。X 基底在測量前對每個位元加 H（這些 H 也套用雜訊）；
狀態向量與保真度取測量前、換基底前的狀態。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import numpy as np
import pytest

from qcs.core.analysis import probabilities
from qcs.core.model import homework_experiment
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.templates import TEMPLATES

pytestmark = pytest.mark.acceptance
SAMPLED_TOL = 0.02


@pytest.fixture(scope="module")
def result():
    model = TEMPLATES.get("bell.phi_plus").build()
    return run_simulation(SimRequest(model.snapshot(), homework_experiment(), revision=1))


def test_statevector_is_bell_state(result) -> None:
    expected = np.array([1, 0, 0, 1]) / np.sqrt(2)
    assert np.allclose(result.statevector, expected, atol=1e-10)
    assert result.statevector[0].real == pytest.approx(0.7071, abs=1e-4)


@pytest.mark.parametrize("basis", ["Z", "X"])
def test_ideal_only_00_and_11_about_half_each(result, basis) -> None:
    p = probabilities(result.bases[basis].ideal_counts)
    assert set(p) == {"00", "11"}
    assert p["00"] == pytest.approx(0.5, abs=SAMPLED_TOL)
    assert p["11"] == pytest.approx(0.5, abs=SAMPLED_TOL)


def test_noisy_z_basis_probabilities(result) -> None:
    p = probabilities(result.bases["Z"].noisy_counts)
    assert p["00"] == pytest.approx(0.45985, abs=SAMPLED_TOL)
    assert p["11"] == pytest.approx(0.45985, abs=SAMPLED_TOL)
    assert p["01"] == pytest.approx(0.04014, abs=SAMPLED_TOL)
    assert p["10"] == pytest.approx(0.04014, abs=SAMPLED_TOL)


def test_fidelity_is_0_9578(result) -> None:
    # 定值：F = (1-p2)(1-p1/2) + p2/4 = 0.95775，四捨五入到小數 4 位為 0.9578
    assert result.fidelity == pytest.approx(0.95775, abs=1e-9)
    # 0.95775 剛好在四捨五入的中點：浮點表示可能略小於 0.95775，round() 和 :.4f 會因平台得到 0.9577。
    # 改用容許誤差判斷「四捨五入到小數 4 位是 0.9578」（和 0.9578 相差不超過半個 0.0001）。
    assert result.fidelity == pytest.approx(0.9578, abs=5e-5)
    # 作業腳本印出的格式：先取到小數 9 位去掉浮點雜訊，再用十進位四捨五入（ROUND_HALF_UP）到小數 4 位，
    # 不受 :.4f 在中點 0.95775 因平台而印出 0.9577 的影響
    shown = Decimal(format(result.fidelity, ".9f")).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    assert shown == Decimal("0.9578")


def test_zz_and_xx_correlators(result) -> None:
    assert result.bases["Z"].noisy_parity == pytest.approx(0.839, abs=SAMPLED_TOL)
    assert result.bases["X"].noisy_parity == pytest.approx(0.815, abs=SAMPLED_TOL)


def test_ideal_correlators_are_one(result) -> None:
    assert result.bases["Z"].ideal_parity == pytest.approx(1.0)
    assert result.bases["X"].ideal_parity == pytest.approx(1.0)


def test_odd_parity_probability_in_z_basis(result) -> None:
    assert result.bases["Z"].noisy_odd_probability == pytest.approx(0.0803, abs=SAMPLED_TOL)
