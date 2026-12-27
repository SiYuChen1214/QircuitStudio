"""參數掃描：和解析式、Qiskit 直接計算比對（階段 5 驗收：p₂ 掃描的保真度誤差 < 1e-10）。"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest

from qcs.app.edits import AddOperation
from qcs.core.model import CircuitModel, NoiseProfile
from qcs.core.model.experiment import NoiseRule
from qcs.core.noise.fake import source_for
from qcs.core.sim.scan import (
    ScanAxis,
    ScanError,
    ScanRequest,
    fixed_noise,
    noise_at,
    noise_axis_names,
    readout_matrix,
    readout_probabilities,
    run_scan,
    scan_rows,
)
from qcs.core.sim.service import SimCancelled
from qcs.core.templates import TEMPLATES

BELL = TEMPLATES.get("bell.phi_plus").build()


def ry_circuit() -> CircuitModel:
    model = CircuitModel(1)
    model.set_variable("theta", 0.0)
    AddOperation("ry", (0,), params=("theta",)).apply(model)
    return model


def scan(model, noise, axis, **kwargs):
    return run_scan(ScanRequest(model.snapshot(), noise, axis, **kwargs))


# ── 驗收：p₂ 0 → 0.2 的保真度和解析式 ────────────────────────────────────
@pytest.mark.parametrize("p1", [0.0, 0.01, 0.1])
def test_p2_sweep_fidelity_matches_the_analytic_formula(p1) -> None:
    """Bell 態（H＋CX）：F = (1 − p₂)(1 − p₁/2) + p₂/4（單位元去極化 p₁ 作用在 H 上）。"""
    noise = NoiseProfile(True, p1, 0.0, 0.0)
    result = scan(BELL, noise, ScanAxis("noise", "p2", 0.0, 0.2, 21), probabilities=False)
    p2 = result.x
    analytic = (1 - p2) * (1 - p1 / 2) + p2 / 4
    assert np.max(np.abs(result.series["fidelity"] - analytic)) < 1e-10
    assert result.x[0] == 0.0 and result.x[-1] == pytest.approx(0.2) and len(p2) == 21


def test_p1_sweep_matches_its_own_formula() -> None:
    noise = NoiseProfile(True, 0.0, 0.05, 0.0)
    result = scan(BELL, noise, ScanAxis("noise", "p1", 0.0, 0.3, 7), probabilities=False)
    analytic = (1 - 0.05) * (1 - result.x / 2) + 0.05 / 4
    assert np.max(np.abs(result.series["fidelity"] - analytic)) < 1e-10


# ── 電路參數：Ry(θ)|0⟩ ────────────────────────────────────────────────
def test_parameter_sweep_ideal_curves_match_the_closed_forms() -> None:
    result = scan(
        ry_circuit(),
        NoiseProfile(False),
        ScanAxis("parameter", "theta", 0.0, 2 * math.pi, 41),
        pauli="Z",
    )
    theta = result.x
    assert np.max(np.abs(result.series["p_ideal:1"] - np.sin(theta / 2) ** 2)) < 1e-12
    assert np.max(np.abs(result.series["p_ideal:0"] - np.cos(theta / 2) ** 2)) < 1e-12
    assert np.max(np.abs(result.series["expval_ideal"] - np.cos(theta))) < 1e-12
    assert not result.noisy and "fidelity" not in result.series


def test_parameter_sweep_matches_qiskit_statevector_directly() -> None:
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import Statevector

    model = CircuitModel(2)
    model.set_variable("a", 0.0)
    for op in (AddOperation("rx", (0,), params=("a",)), AddOperation("cx", (0, 1))):
        op.apply(model)
    result = scan(
        model, NoiseProfile(False), ScanAxis("parameter", "a", 0.0, 3.0, 9, endpoint=False)
    )
    for i, a in enumerate(result.x):
        qc = QuantumCircuit(2)
        qc.rx(float(a), 0)
        qc.cx(0, 1)
        expected = np.abs(Statevector(qc).data) ** 2
        got = [result.series[f"p_ideal:{k:02b}"][i] for k in range(4)]
        assert np.max(np.abs(np.array(got) - expected)) < 1e-12


def test_amplitude_damping_curve_is_analytic() -> None:
    """Ry(θ) 之後振幅阻尼 γ：P(1) = (1 − γ)·sin²(θ/2)，⟨Z⟩ = 1 − 2·P(1)。"""
    gamma = 0.2
    noise = NoiseProfile(
        True, 0.0, 0.0, 0.0, (NoiseRule.make("amplitude_damping", gates="all_1q", gamma=gamma),)
    )
    result = scan(ry_circuit(), noise, ScanAxis("parameter", "theta", 0.0, math.pi, 25), pauli="Z")
    p1 = (1 - gamma) * np.sin(result.x / 2) ** 2
    assert np.max(np.abs(result.series["p:1"] - p1)) < 1e-10
    assert np.max(np.abs(result.series["expval"] - (1 - 2 * p1))) < 1e-10
    assert result.noisy and "fidelity" in result.series


# ── 讀取錯誤 ───────────────────────────────────────────────────────────
def test_readout_error_attenuates_expectations_exactly() -> None:
    """對稱讀取錯誤 e：⟨Z⟩_量到 = (1 − 2e)·⟨Z⟩；沒有閘誤差時 P(1) = e + (1 − 2e)·P_實際(1)。"""
    e = 0.1
    noise = NoiseProfile(True, 0.0, 0.0, e)
    result = scan(ry_circuit(), noise, ScanAxis("parameter", "theta", 0.0, math.pi, 13), pauli="Z")
    assert np.max(np.abs(result.series["expval"] - (1 - 2 * e) * np.cos(result.x))) < 1e-12
    exact = np.sin(result.x / 2) ** 2
    assert np.max(np.abs(result.series["p:1"] - (e + (1 - 2 * e) * exact))) < 1e-12
    assert np.max(np.abs(result.series["fidelity"] - 1.0)) < 1e-12  # 讀取錯誤不改變量子態


def test_asymmetric_readout_error_is_exact() -> None:
    """P(1|0) = 0.02、P(0|1) = 0.08：σ → βσ + αI，β = 0.9、α = 0.06。"""
    noise = NoiseProfile(True, 0.0, 0.0, 0.0, (NoiseRule.make("readout", p01=0.02, p10=0.08),))
    model = CircuitModel(1)
    model.set_variable("t", 0.0)
    AddOperation("rx", (0,), params=("t",)).apply(model)
    result = scan(model, noise, ScanAxis("parameter", "t", 0.0, math.pi, 9), pauli="Z")
    beta, alpha = 0.9, 0.06
    assert np.max(np.abs(result.series["expval"] - (beta * np.cos(result.x) + alpha))) < 1e-12


def test_expectation_with_readout_matches_the_shot_based_number_in_the_numbers_panel() -> None:
    """作業雜訊的 Bell ⟨ZZ⟩：精確值 (1 − p₂)(1 − 2e)² = 0.8394，和模擬的計數（0.840）一致。"""
    from qcs.core.model import homework_experiment
    from qcs.core.sim import SimRequest, run_simulation

    exp = homework_experiment()
    exact = scan(BELL, exp.noise, ScanAxis("noise", "p2", 0.05, 0.05, 1), pauli="ZZ")
    value = exact.series["expval"][0]
    assert value == pytest.approx((1 - 0.05) * (1 - 2 * 0.03) ** 2, abs=1e-12)
    sampled = run_simulation(SimRequest(BELL.snapshot(), exp)).bases["Z"].noisy_parity
    assert abs(value - sampled) < 0.03  # 4096 shots 的統計誤差約 0.015


def test_readout_helpers() -> None:
    noise = NoiseProfile(
        True, 0.0, 0.0, 0.03, (NoiseRule.make("readout", qubits=[1], p01=0.1, p10=0.2),)
    )
    p01, p10 = readout_probabilities(noise, 3)
    assert p01 == [0.03, 0.1, 0.03] and p10 == [0.03, 0.2, 0.03]
    a = readout_matrix([0.1, 0.2], [0.0, 0.0])
    assert a[0b01, 0b00] == pytest.approx(0.1 * 0.8) and np.allclose(a.sum(axis=0), 1)
    assert readout_probabilities(NoiseProfile(False), 2) == ([0.0, 0.0], [0.0, 0.0])


# ── 雜訊強度的名稱與換值 ───────────────────────────────────────────────
def test_axis_names_and_noise_at() -> None:
    rule = NoiseRule.make("thermal_relaxation", t1=5e-5, t2=6e-5, gate_time=1e-7)
    noise = NoiseProfile(True, 0.01, 0.05, 0.03, (rule,))
    assert noise_axis_names(noise)[:3] == ["p1", "p2", "readout"]
    assert "rule:0:gate_time" in noise_axis_names(noise)
    assert noise_at(noise, "p2", 0.2).p2 == 0.2
    changed = noise_at(noise, "rule:0:gate_time", 2e-7)
    assert changed.rules[0].param_dict["gate_time"] == 2e-7
    assert changed.rules[0].channel == rule.channel
    for bad, message in (
        ("p9", "不認得"),
        ("rule:5:t1", "沒有第 6 條"),
        ("rule:0:nope", "沒有參數"),
    ):
        with pytest.raises(ScanError, match=message):
            noise_at(noise, bad, 0.1)
    with pytest.raises(ValueError, match="必須介於 0 到 1"):
        noise_at(noise, "p2", 1.5)


def test_fixed_noise_ignores_the_scanned_strength_and_unused_settings() -> None:
    rule = NoiseRule.make("thermal_relaxation", t1=5e-5, t2=6e-5, gate_time=1e-7)
    noise = NoiseProfile(True, 0.01, 0.05, 0.03, rules=(rule,))
    p2 = ScanAxis("noise", "p2", 0.0, 0.2, 5)
    assert fixed_noise(noise, p2) == fixed_noise(replace(noise, p2=0.2), p2)
    assert fixed_noise(noise, p2) != fixed_noise(replace(noise, p1=0.2), p2)
    assert fixed_noise(noise, p2) != fixed_noise(replace(noise, enabled=False), p2)
    # 掃規則的參數：只忽略那一個參數（T1＝0 不是合法的規則，不能靠「換成 0」來比）
    t1 = ScanAxis("noise", "rule:0:t1", 3e-5, 9e-5, 5)
    longer = replace(
        noise, rules=(NoiseRule.make("thermal_relaxation", t1=9e-5, t2=6e-5, gate_time=1e-7),)
    )
    slower = replace(
        noise, rules=(NoiseRule.make("thermal_relaxation", t1=5e-5, t2=6e-5, gate_time=2e-7),)
    )
    assert fixed_noise(noise, t1) == fixed_noise(longer, t1)
    assert fixed_noise(noise, t1) != fixed_noise(slower, t1)
    assert fixed_noise(noise, t1) != fixed_noise(replace(noise, rules=()), t1)
    # 雜訊關閉、或用假後端時，快速設定的數字根本沒有用到
    theta = ScanAxis("parameter", "theta", 0.0, 1.0, 5)
    off = NoiseProfile(False, 0.01, 0.05, 0.03)
    assert fixed_noise(off, theta) == fixed_noise(replace(off, p1=0.5), theta)
    device = NoiseProfile(True, source="fake_backend:FakeManilaV2")
    assert fixed_noise(device, theta) == fixed_noise(replace(device, p1=0.5), theta)
    assert fixed_noise(device, theta) != fixed_noise(replace(device, source=None), theta)


def test_scanning_a_rule_parameter_matches_the_direct_formula() -> None:
    """振幅阻尼規則的 γ 掃描：|1⟩ 之後 P(0) = γ。"""
    model = CircuitModel(1)
    AddOperation("x", (0,)).apply(model)
    noise = NoiseProfile(
        True, 0.0, 0.0, 0.0, (NoiseRule.make("amplitude_damping", gates="all_1q", gamma=0.0),)
    )
    result = scan(model, noise, ScanAxis("noise", "rule:0:gamma", 0.0, 0.5, 11))
    assert np.max(np.abs(result.series["p:0"] - result.x)) < 1e-10
    assert np.all(result.series["p_ideal:1"] == 1.0)  # 理想的參考線是常數


# ── 檢查、提醒、取消、輸出 ─────────────────────────────────────────────
def test_invalid_requests_are_explained() -> None:
    noise = NoiseProfile(True)
    axis = ScanAxis("noise", "p2", 0.0, 0.2, 5)
    with pytest.raises(ScanError, match="點數"):
        scan(BELL, noise, ScanAxis("noise", "p2", 0.0, 0.2, 0))
    with pytest.raises(ScanError, match="有限"):
        scan(BELL, noise, ScanAxis("noise", "p2", 0.0, float("inf"), 5))
    with pytest.raises(ScanError, match="先開啟雜訊"):
        scan(BELL, NoiseProfile(False), axis)
    with pytest.raises(ScanError, match="假後端"):
        scan(BELL, NoiseProfile(True, source=source_for("FakeManilaV2")), axis)
    with pytest.raises(ScanError, match="沒有用到"):
        scan(BELL, noise, ScanAxis("parameter", "theta", 0.0, 1.0, 3))
    with pytest.raises(ValueError, match="必須介於 0 到 1"):
        scan(BELL, noise, ScanAxis("noise", "p2", 0.0, 1.5, 3))
    with pytest.raises(ScanError):
        scan(BELL, noise, axis, pauli="ZZZ")  # 位元數不對
    measured = CircuitModel(2)
    AddOperation("measure", (0,), clbits=(0,)).apply(measured)
    AddOperation("h", (0,)).apply(measured)  # 測量之後還有閘：中途測量
    with pytest.raises(ScanError, match="中途測量"):
        scan(measured, noise, axis)
    with pytest.raises(ScanError, match="最多 10"):
        scan(CircuitModel(11), noise, axis)


def test_many_qubits_skip_the_probability_curves_with_a_note() -> None:
    model = CircuitModel(5)
    AddOperation("h", (0,)).apply(model)
    result = scan(model, NoiseProfile(True), ScanAxis("noise", "p1", 0.0, 0.1, 3), pauli="ZIIII")
    assert not any(k.startswith("p:") for k in result.series) and result.notes
    assert "expval" in result.series and "fidelity" in result.series


def test_cancel_and_progress() -> None:
    seen: list[tuple[float, str]] = []
    request = ScanRequest(BELL.snapshot(), NoiseProfile(True), ScanAxis("noise", "p2", 0, 0.2, 4))
    run_scan(request, progress=lambda f, m: seen.append((f, m)))
    assert seen[0] == (0.0, "1/4") and seen[-1] == (1.0, "done")
    with pytest.raises(SimCancelled):
        run_scan(request, cancelled=lambda: True)


def test_csv_rows() -> None:
    result = scan(
        BELL,
        NoiseProfile(True, 0.0, 0.0, 0.0),
        ScanAxis("noise", "p2", 0.0, 0.2, 3),
        pauli="ZZ",
    )
    rows = scan_rows(result)
    assert rows[0][0] == "p2" and "fidelity" in rows[0] and "expval" in rows[0]
    assert len(rows) == 4 and rows[1][0] == "0" and rows[3][0] == "0.2"
    index = rows[0].index("fidelity")
    assert float(rows[3][index]) == pytest.approx(0.8 + 0.2 / 4)  # (1 − p₂) + p₂/4


def test_a_fake_backend_scan_uses_the_backends_readout_errors() -> None:
    """假後端的讀取錯誤取自校正資料；參數掃描照樣可以做（雜訊強度不能掃）。"""
    from qcs.core.noise.fake import load_fake_backend

    noise = NoiseProfile(True, source=source_for("FakeManilaV2"))
    p01, p10 = readout_probabilities(noise, 2)
    target = load_fake_backend("FakeManilaV2").target
    assert p01[0] == pytest.approx(target["measure"][(0,)].error)
    assert p10[1] == pytest.approx(target["measure"][(1,)].error)
    result = scan(ry_circuit(), noise, ScanAxis("parameter", "theta", 0.0, math.pi, 5), pauli="Z")
    assert result.noisy and np.all(result.series["fidelity"] > 0.99)


# ── 變數的單位（弧度或度）────────────────────────────────────────────────
def test_variable_unit_is_read_from_how_the_gates_write_it() -> None:
    from qcs.core.sim.scan import variable_unit

    rad = ry_circuit()
    assert variable_unit(rad, "theta") == "rad"
    deg = CircuitModel(1)
    deg.set_variable("theta", 0.0)
    AddOperation("ry", (0,), params=("(theta)*pi/180",)).apply(deg)
    assert variable_unit(deg, "theta") == "deg"
    AddOperation("rx", (0,), params=("( theta ) * pi / 180",)).apply(deg)  # 空白不影響
    assert variable_unit(deg, "theta") == "deg"
    AddOperation("rz", (0,), params=("theta",)).apply(deg)
    assert variable_unit(deg, "theta") == "mixed"
    assert variable_unit(deg, "other") == "rad"  # 沒用到：預設弧度
    own_tau = CircuitModel(1, variables={"τ": 30.0})  # τ 平常是 2π，在這裡是參數
    AddOperation("ry", (0,), params=("(τ)*pi/180",)).apply(own_tau)
    assert variable_unit(own_tau, "τ") == "deg"


@pytest.mark.parametrize("written", ["ｔｈｅｔａ", r"\theta"])
def test_the_unit_does_not_depend_on_how_the_name_is_written(written) -> None:
    """角度也可以寫全形的 ｔｈｅｔａ 或 LaTeX 的 \\theta，讀到的都是參數 theta。"""
    from qcs.core.sim.scan import variable_unit

    model = CircuitModel(1)
    model.set_variable("theta", 0.0)
    AddOperation("ry", (0,), params=(f"({written})*pi/180",)).apply(model)
    assert variable_unit(model, "theta") == "deg"


def test_a_degree_scan_sweeps_the_raw_variable_value() -> None:
    model = CircuitModel(1)
    model.set_variable("theta", 0.0)
    AddOperation("ry", (0,), params=("(theta)*pi/180",)).apply(model)
    result = scan(
        model, NoiseProfile(False), ScanAxis("parameter", "theta", 0.0, 360.0, 25), pauli="Z"
    )
    assert result.x_label == "theta (deg)" and result.x[-1] == 360.0
    assert np.max(np.abs(result.series["expval_ideal"] - np.cos(np.radians(result.x)))) < 1e-12
    mixed = CircuitModel(1)
    mixed.set_variable("t", 0.0)
    for params in (("t",), ("(t)*pi/180",)):
        AddOperation("rx", (0,), params=params).apply(mixed)
    result = scan(mixed, NoiseProfile(False), ScanAxis("parameter", "t", 0.0, 1.0, 3))
    assert result.x_label == "t" and any("本身的值" in n for n in result.notes)
