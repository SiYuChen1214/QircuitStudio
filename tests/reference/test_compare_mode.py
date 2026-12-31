"""比較模式：每一列和「單獨用那個雜訊設定執行」的結果完全相同。"""

from __future__ import annotations

import pytest

from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from qcs.core.model.experiment import NoiseRule
from qcs.core.noise.fake import source_for
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.sim.backends import BackendError
from qcs.core.sim.compare import (
    MAX_COMPARE_PROFILES,
    CompareEntry,
    SimCancelled,
    check_comparison,
    compare_backend,
    run_comparison,
)
from qcs.core.templates import TEMPLATES

BELL = TEMPLATES.get("bell.phi_plus").build()
LIGHT = NoiseProfile(True, 0.001, 0.01, 0.0)
HEAVY = NoiseProfile(
    True, 0.02, 0.1, 0.05, (NoiseRule.make("amplitude_damping", gates="all_1q", gamma=0.05),)
)
BASE = Experiment(bases=("Z", "X"), shots=2048, seed=9)


def compare(entries, **kwargs):
    return run_comparison(SimRequest(BELL.snapshot(), BASE, 3), entries, **kwargs)


def test_each_row_equals_running_that_noise_alone() -> None:
    entries = [CompareEntry("輕", LIGHT), CompareEntry("重", HEAVY)]
    result = compare(entries)
    assert [r.label for r in result.rows] == ["ideal", "輕", "重"]
    for row, entry in zip(result.rows[1:], entries, strict=True):
        alone = run_simulation(
            SimRequest(BELL.snapshot(), Experiment(BASE.bases, 2048, 9, entry.noise))
        )
        for basis in BASE.bases:
            assert row.counts[basis] == alone.bases[basis].noisy_counts
            assert row.parity[basis] == alone.bases[basis].noisy_parity
        assert row.fidelity == alone.fidelity


def test_the_ideal_row_is_the_ideal_simulation() -> None:
    result = compare([CompareEntry("輕", LIGHT)])
    ideal = result.rows[0]
    assert ideal.fidelity == 1.0 and ideal.tvd == {"Z": 0.0, "X": 0.0}
    assert (
        ideal.counts["Z"]
        == run_simulation(SimRequest(BELL.snapshot(), Experiment(("Z", "X"), 2048, 9, LIGHT)))
        .bases["Z"]
        .ideal_counts
    )
    assert ideal.parity["Z"] == pytest.approx(1.0)


def test_more_noise_is_further_from_the_ideal() -> None:
    result = compare([CompareEntry("輕", LIGHT), CompareEntry("重", HEAVY)])
    light, heavy = result.rows[1], result.rows[2]
    assert light.fidelity > heavy.fidelity
    assert light.tvd["Z"] < heavy.tvd["Z"]
    assert light.parity["Z"] > heavy.parity["Z"]


def test_a_fake_backend_can_be_one_of_the_rows() -> None:
    backend = NoiseProfile(True, source=source_for("FakeManilaV2"))
    result = compare([CompareEntry("Manila", backend), CompareEntry("重", HEAVY)])
    assert result.rows[1].noise.source == "fake_backend:FakeManilaV2"
    assert 0.9 < result.rows[1].fidelity < 1.0


def test_limits_cancellation_and_progress() -> None:
    with pytest.raises(ValueError, match="至少"):
        compare([])
    with pytest.raises(ValueError, match="最多"):
        compare([CompareEntry(str(i), LIGHT) for i in range(MAX_COMPARE_PROFILES + 1)])
    with pytest.raises(SimCancelled):
        compare([CompareEntry("輕", LIGHT)], cancelled=lambda: True)
    seen: list[tuple[float, str]] = []
    compare(
        [CompareEntry("輕", LIGHT), CompareEntry("重", HEAVY)],
        progress=lambda f, m: seen.append((f, m)),
    )
    assert seen == [(0.0, "輕"), (0.5, "重"), (1.0, "done")]


def test_a_disabled_profile_is_still_compared_with_its_noise_on() -> None:
    """比較的就是「這份雜訊設定」，設定檔裡的 enabled 旗標不該讓那一列變成理想。"""
    off = NoiseProfile(False, 0.05, 0.1, 0.1)
    row = compare([CompareEntry("關著的", off)]).rows[1]
    assert row.tvd["Z"] > 0.02


def _request(backend: str, num_qubits: int = 2) -> SimRequest:
    model = CircuitModel(num_qubits=num_qubits)
    return SimRequest(model.snapshot(), Experiment(shots=64, seed=1, backend=backend))


@pytest.mark.parametrize("backend", ["aer", "aer_mps"])
def test_builtin_backends_are_kept(backend) -> None:
    """以前一律換成 aer，選 Aer MPS 的人拿到的是另一種模擬法的結果。"""
    assert compare_backend(backend) == backend


def test_unknown_or_plugin_backend_falls_back_to_aer() -> None:
    assert compare_backend("plugin.not_loaded") == "aer"


def test_mps_compares_a_circuit_too_wide_for_the_default_backend() -> None:
    entry = CompareEntry("x", NoiseProfile(True, 0.01, 0.02, 0.0))
    result = run_comparison(_request("aer_mps", 40), [entry])
    assert result.num_qubits == 40 and len(result.rows) == 2


def test_too_wide_for_the_backend_is_refused_with_a_plain_message() -> None:
    entry = CompareEntry("x", NoiseProfile(True, 0.01, 0.02, 0.0))
    with pytest.raises(BackendError, match="40"):
        check_comparison("aer", [entry], 40, title="Aer")
    check_comparison("aer_mps", [entry], 40)


def test_a_fake_backend_smaller_than_the_circuit_is_refused() -> None:
    entry = CompareEntry("m", NoiseProfile(True, source=source_for("FakeManilaV2")))
    check_comparison("aer", [entry], 5)
    with pytest.raises(BackendError, match="FakeManilaV2"):
        check_comparison("aer", [entry], 6)
