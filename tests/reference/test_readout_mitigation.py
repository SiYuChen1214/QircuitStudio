"""讀取錯誤緩解：驗收（Bell 的 ⟨ZZ⟩ 回到約 0.95）、解析檢查、與 Aer 的比對。"""

from __future__ import annotations

from functools import reduce

import numpy as np
import pytest

from qcs.app.edits import AddOperation
from qcs.core.analysis import parity_expectation, total_variation_distance
from qcs.core.mitigation import (
    MitigationError,
    assignment_matrix,
    calibration_from_counts,
    calibration_from_probabilities,
    mitigate_probabilities,
    mitigate_result,
    readout_noise_model,
    run_calibration,
)
from qcs.core.model import CircuitModel, Experiment, NoiseProfile, homework_experiment
from qcs.core.model.experiment import NoiseRule
from qcs.core.noise.fake import load_fake_backend, source_for
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.templates import TEMPLATES

BELL = TEMPLATES.get("bell.phi_plus").build()


def run(model: CircuitModel, exp: Experiment):
    return run_simulation(SimRequest(model.snapshot(), exp))


# ── 驗收 ────────────────────────────────────────────────────────────────
def test_bell_zz_comes_back_from_about_0_839_to_about_0_95() -> None:
    """ROADMAP 階段 5：作業雜訊（p1=0.01、p2=0.05、e=0.03、4096 shots、seed 42）。"""
    exp = homework_experiment()
    result = run(BELL, exp)
    noisy_zz = result.bases["Z"].noisy_parity
    assert noisy_zz == pytest.approx(0.839, abs=0.02)
    outcome = mitigate_result(BELL.snapshot(), exp, result)
    assert outcome.bases["Z"].parity == pytest.approx(0.95, abs=0.02)
    assert outcome.bases["Z"].parity > noisy_zz + 0.08  # 確實有改善，不是剛好落在範圍內


def test_the_exact_zz_without_readout_error_is_the_value_mitigation_aims_for() -> None:
    """沒有取樣雜訊時：精確的 ⟨ZZ⟩（密度矩陣，不含讀取錯誤）× 讀取錯誤的衰減 = 含讀取錯誤的值；
    緩解把後者拉回前者。"""
    exp = homework_experiment()
    rho = run(BELL, exp).density_matrix
    z = np.diag([1.0, -1.0])
    exact = float(np.real(np.trace(rho @ np.kron(z, z))))
    assert exact == pytest.approx(0.95, abs=1e-9)  # = 1 − p₂
    e = exp.noise.readout
    cal = calibration_from_probabilities([e, e], [e, e])
    p_meas = assignment_matrix(cal) @ np.real(np.diag(rho))
    measured = {format(i, "02b"): float(v) for i, v in enumerate(p_meas)}
    assert parity_expectation(measured) == pytest.approx(exact * (1 - 2 * e) ** 2, abs=1e-12)
    back = mitigate_probabilities(cal, measured)
    assert parity_expectation(back.probabilities) == pytest.approx(exact, abs=1e-9)


# ── 解析：已知的矩陣，反推要完全還原 ───────────────────────────────────
@pytest.mark.parametrize("n", [1, 2, 3, 5])
def test_exact_distribution_is_recovered_to_machine_precision(n) -> None:
    rng = np.random.default_rng(n)
    p01 = list(rng.uniform(0.0, 0.2, n))
    p10 = list(rng.uniform(0.0, 0.2, n))
    cal = calibration_from_probabilities(p01, p10)
    truth = rng.dirichlet(np.ones(2**n))
    measured = assignment_matrix(cal) @ truth
    out = mitigate_probabilities(cal, {format(i, f"0{n}b"): v for i, v in enumerate(measured)})
    got = np.array([out.probabilities[format(i, f"0{n}b")] for i in range(2**n)])
    assert np.abs(got - truth).max() < 1e-9
    assert out.quasi_negative == 0.0 and out.residual < 1e-9


def test_the_assignment_matrix_follows_qiskit_bit_order() -> None:
    """q0 是字串最右邊的位元：A = A_1 ⊗ A_0。"""
    cal = calibration_from_probabilities([0.1, 0.2], [0.0, 0.0])  # 只有 P(1|0) 有錯誤
    a = assignment_matrix(cal)
    # 實際 "00" 讀成 "01"（只有 q0 讀錯）：0.1 × (1 − 0.2)
    assert a[0b01, 0b00] == pytest.approx(0.1 * 0.8)
    # 實際 "00" 讀成 "10"（只有 q1 讀錯）：(1 − 0.1) × 0.2
    assert a[0b10, 0b00] == pytest.approx(0.9 * 0.2)
    assert np.allclose(a.sum(axis=0), 1.0)  # 每一欄是機率分布
    kron = reduce(np.kron, [cal.matrices[1], cal.matrices[0]])
    assert np.array_equal(a, kron)


def test_noise_that_pushes_the_inverse_negative_is_clipped_not_returned() -> None:
    cal = calibration_from_probabilities([0.1, 0.1], [0.1, 0.1])
    # 全部是 "00" 的計數：直接反矩陣會有負機率（取樣雜訊的樣子）
    out = mitigate_probabilities(cal, {"00": 1000})
    values = np.array(list(out.probabilities.values()))
    assert (values >= 0).all() and values.sum() == pytest.approx(1.0)
    assert out.probabilities["00"] > 0.99  # 本來就差不多是 00


def test_an_unusable_calibration_is_explained() -> None:
    cal = calibration_from_probabilities([0.5], [0.5])  # 量到什麼都和實際無關
    with pytest.raises(MitigationError, match="不能反推"):
        mitigate_probabilities(cal, {"0": 10, "1": 10})


def test_too_many_qubits_is_refused_with_the_limit() -> None:
    cal = calibration_from_probabilities([0.01] * 11, [0.01] * 11)
    with pytest.raises(MitigationError, match="最多支援 10"):
        mitigate_probabilities(cal, {"0" * 11: 1})


# ── 校正：和 Aer 的讀取錯誤比對 ─────────────────────────────────────────
def test_calibration_measures_the_readout_error_the_noise_model_has() -> None:
    noise = NoiseProfile(
        True,
        0.3,  # 閘的誤差很大：校正用的雜訊模型只能有讀取錯誤，不能被它污染
        0.3,
        0.03,
        (NoiseRule.make("readout", qubits=[1], p01=0.02, p10=0.08),),
    )
    model = readout_noise_model(noise)
    cal = run_calibration(2, model, 40000, 1)
    assert cal.p01(0) == pytest.approx(0.03, abs=0.003) and cal.p10(0) == pytest.approx(
        0.03, abs=0.003
    )
    assert cal.p01(1) == pytest.approx(0.02, abs=0.003) and cal.p10(1) == pytest.approx(
        0.08, abs=0.004
    )


def test_calibration_from_counts_reads_strings_right_to_left() -> None:
    zeros = {"00": 90, "01": 10}  # q0 有 10% 讀成 1
    ones = {"11": 80, "10": 20}  # q0 有 20% 讀成 0
    cal = calibration_from_counts(zeros, ones, 2)
    assert (cal.p01(0), cal.p10(0)) == pytest.approx((0.1, 0.2))
    assert (cal.p01(1), cal.p10(1)) == (0.0, 0.0)


def test_noise_off_has_no_readout_model() -> None:
    assert readout_noise_model(NoiseProfile(False)) is None


@pytest.mark.slow
def test_fake_backend_calibration_matches_its_calibration_data() -> None:
    backend = load_fake_backend("FakeManilaV2")
    noise = NoiseProfile(True, source=source_for("FakeManilaV2"))
    cal = run_calibration(2, readout_noise_model(noise), 60000, 1)
    for q in range(2):
        prop = backend.target["measure"][(q,)]
        # 後端有分開給「0 讀成 1」「1 讀成 0」就用分開的，沒有就是同一個 error（Aer 也是這樣讀）
        p01 = getattr(prop, "prob_meas1_prep0", prop.error)
        p10 = getattr(prop, "prob_meas0_prep1", prop.error)
        assert cal.p01(q) == pytest.approx(p01, abs=0.003)
        assert cal.p10(q) == pytest.approx(p10, abs=0.003)


# ── 接上模擬結果 ────────────────────────────────────────────────────────
def test_mitigation_moves_the_distribution_toward_the_ideal() -> None:
    model = CircuitModel(3)
    for op in (AddOperation("h", (0,)), AddOperation("cx", (0, 1)), AddOperation("cx", (1, 2))):
        op.apply(model)
    exp = Experiment(bases=("Z",), shots=8192, seed=11, noise=NoiseProfile(True, 0.0, 0.0, 0.05))
    result = run(model, exp)
    br = result.bases["Z"]
    outcome = mitigate_result(model.snapshot(), exp, result)
    mitigated = outcome.bases["Z"]
    before = total_variation_distance(br.ideal_counts, br.noisy_counts)
    after = total_variation_distance(br.ideal_counts, {k: v for k, v in mitigated.counts.items()})
    assert after < before / 2
    assert sum(mitigated.counts.values()) == pytest.approx(exp.shots)


def test_both_bases_are_mitigated_with_one_calibration() -> None:
    exp = homework_experiment()
    outcome = mitigate_result(BELL.snapshot(), exp, run(BELL, exp))
    assert set(outcome.bases) == {"Z", "X"}
    assert outcome.calibration.num_qubits == 2 and outcome.shots == exp.shots


def test_it_is_deterministic_for_the_same_seed() -> None:
    exp = homework_experiment()
    result = run(BELL, exp)
    a = mitigate_result(BELL.snapshot(), exp, result)
    b = mitigate_result(BELL.snapshot(), exp, result)
    assert a.bases["Z"].counts == b.bases["Z"].counts


# ── 做不了的情況要說得出原因 ────────────────────────────────────────────
def test_unavailable_cases_carry_a_code() -> None:
    exp = homework_experiment()
    off = Experiment(bases=("Z",), noise=NoiseProfile(False))
    with pytest.raises(MitigationError) as err:
        mitigate_result(BELL.snapshot(), off, run(BELL, off))
    assert err.value.code == "noise_off"

    measured = CircuitModel(2)
    for op in (AddOperation("h", (0,)), AddOperation("measure", (0,), clbits=(0,))):
        op.apply(measured)
    with pytest.raises(MitigationError) as err:
        mitigate_result(measured.snapshot(), exp, run(measured, exp))
    assert err.value.code == "measure"

    big = CircuitModel(11)
    AddOperation("h", (0,)).apply(big)
    big_exp = Experiment(bases=("Z",), shots=64, noise=NoiseProfile(True))
    with pytest.raises(MitigationError) as err:
        mitigate_result(big.snapshot(), big_exp, run(big, big_exp))
    assert err.value.code == "size"
