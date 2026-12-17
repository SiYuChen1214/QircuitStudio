"""階段 5f 第 2 批：條件式斷點、量子態斷言、專案檔第 6 版。

基準：預期的態對 Qiskit 的 Statevector、斷點對「用前綴電路重算每一步」的暴力比對、
斷言的保真度對 Qiskit 的 state_fidelity。
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import numpy as np
import pytest
from qiskit.quantum_info import DensityMatrix, Statevector, state_fidelity

from qcs.core.convert import to_qiskit
from qcs.core.inspector import IDEAL, NOISY, build_timeline, checks, execution_order
from qcs.core.io.migrations import CURRENT_VERSION, FormatError
from qcs.core.io.project import Project, from_dict, load_project, save_project, to_dict
from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from tests.reference.test_inspector_core import build, random_model

pytestmark = pytest.mark.reference

DATA = Path(__file__).parent.parent / "data" / "projects"
BELL = [("h", (0,)), ("cx", (0, 1))]
S2 = 1 / math.sqrt(2)


def prefix_state(model: CircuitModel, k: int) -> Statevector:
    ops = [model.operations[i] for i in execution_order(model)][:k]
    sub = CircuitModel(num_qubits=model.num_qubits, operations=ops, next_id=model.next_id)
    return Statevector(to_qiskit(sub, for_state=True))


# ── 預期的態 ───────────────────────────────────────────
@pytest.mark.parametrize(
    "text",
    [
        r"\frac{1}{\sqrt{2}}(|00\rangle+|11\rangle)",
        "(|00>+|11>)/sqrt(2)",
        "(|00⟩ + |11⟩) / sqrt(2)",
        r"\frac{|00\rangle+|11\rangle}{\sqrt{2}}",
        r"\ket{00}/\sqrt{2}+\ket{11}/\sqrt{2}",
        "|00>+|11>",  # 沒有正規化：自動正規化
    ],
)
def test_bell_written_in_different_ways_is_the_bell_state_from_qiskit(text: str) -> None:
    want = Statevector(to_qiskit(build(2, BELL), for_state=True))
    got = checks.parse_state(text, 2)
    assert abs(state_fidelity(Statevector(got), want) - 1) < 1e-12
    assert np.allclose(got, want.data, atol=1e-12)  # 連全域相位都一樣（係數都是正的）


def test_amplitudes_phases_and_bit_order() -> None:
    got = checks.parse_state(r"\frac{|00\rangle - i|11\rangle}{\sqrt{2}}", 2)
    assert np.allclose(got, [S2, 0, 0, -1j * S2])
    # 最左邊是 q0：|01⟩ 是 q0=0、q1=1，在 Qiskit 向量裡是索引 2
    assert np.allclose(checks.parse_state("|01>", 2), [0, 0, 1, 0])
    assert np.allclose(checks.parse_state("|10⟩", 2), [0, 1, 0, 0])
    three = checks.parse_state("|110>", 3)  # q0=1、q1=1、q2=0：Qiskit 索引 3
    assert three[3] == 1 and np.count_nonzero(three) == 1
    phased = checks.parse_state(r"e^{i\pi/4}|0>", 1)  # 整體相位保留，但保真度不受影響
    assert abs(phased[0] - np.exp(1j * np.pi / 4)) < 1e-12
    assert (
        abs(np.linalg.norm(checks.parse_state(r"\frac{1+i}{2}|0>+\frac{1-i}{2}|1>", 1)) - 1) < 1e-12
    )


@pytest.mark.parametrize(
    "bad", ["", "hello", "|0>", "|000>", "|0>|1>", "|00>*|00>", "1+|00>", "0|00>", "(|00>+|11>)^2"]
)
def test_invalid_expected_states_are_rejected_with_a_message(bad: str) -> None:
    with pytest.raises(ValueError):
        checks.parse_state(bad, 2)


def test_expected_state_never_executes_code() -> None:
    for evil in ("__import__('os').system('echo hi')|00>", "|00>+open('x')", "|00>*(lambda:1)()"):
        with pytest.raises(ValueError):
            checks.parse_state(evil, 2)


# ── 條件 ───────────────────────────────────────────────
@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("P(|11>) > 0.4", checks.Condition(checks.PROB, ">", 0.4, bits="11")),
        (r"P(|11\rangle)\ge\frac{2}{5}", checks.Condition(checks.PROB, ">=", 0.4, bits="11")),
        ("P(01) <= 1", checks.Condition(checks.PROB, "<=", 1.0, bits="01")),
        ("|r_0| < 0.5", checks.Condition(checks.RADIUS, "<", 0.5, qubit=0)),
        ("|r(q1)| ≤ 0.5", checks.Condition(checks.RADIUS, "<=", 0.5, qubit=1)),
        ("S >= 0.9", checks.Condition(checks.ENTROPY, ">=", 0.9)),
        ("E_{N} > 0.5", checks.Condition(checks.NEGATIVITY, ">", 0.5)),
    ],
)
def test_conditions_parse(text: str, want: checks.Condition) -> None:
    assert checks.parse_condition(text, 2) == want


@pytest.mark.parametrize("bad", ["", "P(|1>) > 0.4", "r_5 < 1", "S", "S >", "foo > 1", "S > bar"])
def test_invalid_conditions_are_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        checks.parse_condition(bad, 2)


def test_comparison_tolerates_float_noise_at_the_threshold() -> None:
    assert not checks.holds(0.5 + 1e-13, ">", 0.5)  # 剛好等於門檻不算「大於」
    assert checks.holds(0.5 - 1e-13, ">=", 0.5)
    assert checks.holds(0.5 + 1e-3, ">", 0.5) and not checks.holds(0.5 - 1e-3, ">=", 0.5)
    assert checks.holds(0.2, "<", 0.5) and checks.holds(0.5, "<=", 0.5)


def bp(text: str, state: str = IDEAL, id_: int = 1) -> checks.Breakpoint:
    return checks.Breakpoint(id_, checks.KIND_CONDITION, text, None, state)


def first_hit(tl, items, start: int = 0, partition=(0,)) -> int | None:
    for step in range(start + 1, tl.last_step + 1):
        if checks.breakpoint_hits(items, tl, step, partition):
            return step
    return None


def test_bell_probability_breakpoint_stops_exactly_at_the_cx() -> None:
    """ROADMAP 驗收：停在條件第一次成立的那一步（不多走一步）。P(|11⟩) 在 CX 之後才是 0.5。"""
    tl = build_timeline(build(2, BELL).snapshot())
    assert first_hit(tl, [bp("P(|11>) > 0.4")]) == 2
    assert first_hit(tl, [bp("P(|11>) > 0.4")], start=2) is None  # 已經在成立的那步：不會再停
    assert first_hit(tl, [bp("P(|11>) > 0.6")]) is None  # 條件一直不成立：播到最後
    assert first_hit(tl, [bp("P(|00>) < 0.9")]) == 1  # H 之後 P(|00⟩) 掉到 0.5
    assert first_hit(tl, [bp("S > 0.9")]) == 2 and first_hit(tl, [bp("E_N > 0.9")]) == 2
    assert first_hit(tl, [bp("|r_0| < 0.5")]) == 2  # 糾纏之後單一位元的布洛赫向量縮到 0


def test_disabled_and_broken_breakpoints_never_fire() -> None:
    tl = build_timeline(build(2, BELL).snapshot())
    off = bp("P(|11>) > 0.4")
    off.enabled = False
    assert first_hit(tl, [off, bp("P(|111>) > 0.1"), bp("nonsense")]) is None
    assert first_hit(tl, [bp("P(|11>) > 0.4", NOISY)]) is None  # 雜訊沒開：沒有雜訊態
    assert checks.breakpoint_problem(bp("nonsense"), tl, 2) == "invalid"
    assert checks.breakpoint_problem(bp("P(|11>) > 0.4", NOISY), tl, 2) == "no_noisy"
    assert checks.breakpoint_problem(bp("P(|11>) > 0.4"), tl, 2) is None


@pytest.mark.parametrize("seed", range(6))
def test_breakpoints_match_a_brute_force_recomputation(seed: int) -> None:
    rng = random.Random(7000 + seed)
    model = random_model(rng, 3, 14)
    tl = build_timeline(model.snapshot())
    bits = f"{rng.randrange(8):03b}"
    threshold = rng.choice([0.05, 0.2, 0.5])
    cond = checks.Condition(checks.PROB, ">", threshold, bits=bits)
    series = [
        # bits 是介面上的字串（最左邊是 q0）；倒過來才是 Qiskit 向量的索引
        float(abs(prefix_state(model, k).data[int(bits[::-1], 2)]) ** 2)
        for k in range(tl.last_step + 1)
    ]
    want = next(
        (
            k
            for k in range(1, len(series))
            if series[k] > threshold + 1e-9 >= series[k - 1] + 1e-9 - 1e-9
            and not series[k - 1] > threshold + 1e-9
        ),
        None,
    )
    item = bp(f"P(|{bits}>) > {threshold}")
    assert first_hit(tl, [item]) == want, (seed, bits, threshold, series)
    assert checks.condition_value(cond, tl, 0, IDEAL, (0,)) == pytest.approx(series[0], abs=1e-12)


def test_gate_breakpoint_follows_the_gate_not_the_step_number() -> None:
    model = build(2, BELL)
    cx_id = model.operations[1].id
    item = checks.Breakpoint(1, checks.KIND_GATE, "", cx_id)
    assert first_hit(build_timeline(model.snapshot()), [item]) == 2
    longer = build(2, [("x", (1,)), *BELL])  # 前面多一個閘：CX 變成第 3 步，編號不變
    item = checks.Breakpoint(1, checks.KIND_GATE, "", longer.operations[2].id)
    assert first_hit(build_timeline(longer.snapshot()), [item]) == 3
    gone = checks.Breakpoint(1, checks.KIND_GATE, "", 999)
    assert checks.breakpoint_problem(gone, build_timeline(model.snapshot()), 2) == "missing"


# ── 斷言 ───────────────────────────────────────────────
def assertion(step_op: int | None, text: str, **kw) -> checks.Assertion:
    return checks.Assertion(1, step_op, checks.EXPECTED_TEXT, text, **kw)


def test_bell_assertion_passes_after_cx_and_fails_after_h() -> None:
    """ROADMAP 驗收：Bell 範本在 CX 之後對 |Φ⁺⟩ 的保真度 = 1（< 1e-10）。"""
    model = build(2, BELL)
    tl = build_timeline(model.snapshot())
    bell = r"\frac{1}{\sqrt{2}}(|00\rangle+|11\rangle)"
    after_cx = checks.check_assertion(assertion(model.operations[1].id, bell), tl)
    assert after_cx.passed and after_cx.step == 2 and abs(after_cx.fidelity - 1) < 1e-10
    after_h = checks.check_assertion(assertion(model.operations[0].id, bell), tl)
    assert after_h.passed is False and after_h.step == 1  # 在 H 之後：F = 1/4，低於 0.99
    assert after_h.fidelity == pytest.approx(0.25, abs=1e-10)  # |⟨Φ⁺|ψ⟩|² = (1/2)²
    start = checks.check_assertion(assertion(None, "|00>"), tl)  # 初始態
    assert start.passed and start.step == 0


def test_assertion_fidelity_matches_qiskit_for_random_states() -> None:
    rng = random.Random(31)
    model = random_model(rng, 3, 12)
    tl = build_timeline(model.snapshot())
    expected = checks.parse_state("(|000>+|101>+i|110>)/sqrt(3)", 3)
    for k in range(1, tl.last_step + 1):
        op_id = tl.steps[k - 1].op_id
        got = checks.check_assertion(
            assertion(op_id, "(|000>+|101>+i|110>)/sqrt(3)", threshold=0.0), tl
        )
        want = state_fidelity(Statevector(expected), prefix_state(model, k))
        assert got.fidelity == pytest.approx(want, abs=1e-10), k


def test_reference_state_assertion_and_threshold() -> None:
    model = build(2, [("h", (0,)), ("h", (1,))])
    tl = build_timeline(model.snapshot())
    item = checks.Assertion(1, model.operations[1].id, checks.EXPECTED_REF, "plus")
    result = checks.check_assertion(item, tl)
    assert result.passed and result.fidelity == pytest.approx(1, abs=1e-10)
    strict = checks.Assertion(2, model.operations[0].id, checks.EXPECTED_REF, "plus", threshold=0.4)
    assert checks.check_assertion(strict, tl).passed  # H 一個位元之後對 |++⟩ 的保真度是 0.5 ≥ 0.4
    assert (
        checks.check_assertion(checks.Assertion(3, 77, checks.EXPECTED_REF, "plus"), tl).reason
        == "missing"
    )
    bad = checks.Assertion(4, None, checks.EXPECTED_TEXT, "|0>")  # 位元數不對
    assert checks.check_assertion(bad, tl).reason == "bad_state"


def test_noisy_assertion_uses_the_density_matrix() -> None:
    model = build(2, BELL)
    noise = NoiseProfile(enabled=True, p1=0.01, p2=0.05, readout=0.03)
    tl = build_timeline(model.snapshot(), noise)
    cx = model.operations[1].id
    ideal = checks.check_assertion(assertion(cx, "(|00>+|11>)/sqrt(2)"), tl)
    noisy = checks.check_assertion(assertion(cx, "(|00>+|11>)/sqrt(2)", state=NOISY), tl)
    want = state_fidelity(
        Statevector(checks.parse_state("(|00>+|11>)/sqrt(2)", 2)), DensityMatrix(tl.state(2, NOISY))
    )
    assert noisy.fidelity == pytest.approx(want, abs=1e-9) and noisy.fidelity < ideal.fidelity
    assert noisy.passed is False  # 雜訊讓保真度掉到 0.99 以下
    off = build_timeline(model.snapshot())
    assert checks.check_assertion(assertion(cx, "|00>", state=NOISY), off).reason == "no_noisy"


# ── 存檔 ───────────────────────────────────────────────
def sample() -> checks.InspectorData:
    return checks.InspectorData(
        breakpoints=[
            checks.Breakpoint(1, checks.KIND_CONDITION, "P(|11>) > 0.4", None, NOISY, False),
            checks.Breakpoint(2, checks.KIND_GATE, "", 2),
        ],
        assertions=[
            checks.Assertion(
                3, 2, checks.EXPECTED_TEXT, r"\frac{1}{\sqrt{2}}(|00\rangle+|11\rangle)", 0.95
            ),
            checks.Assertion(4, None, checks.EXPECTED_REF, "zero", state=NOISY),
        ],
        next_id=5,
        partition=[0, 2],
        base_op=1,
        base_pinned=True,
        pinned_kind=NOISY,
    )


def test_inspector_data_round_trips() -> None:
    data = sample()
    assert checks.from_dict(json.loads(json.dumps(checks.to_dict(data)))) == data
    assert checks.InspectorData().is_empty() and checks.to_dict(checks.InspectorData()) == {}
    assert not data.is_empty()


@pytest.mark.parametrize(
    "raw",
    [
        [],
        {"breakpoints": "x"},
        {"breakpoints": [{"id": 1, "kind": "nope"}]},
        {"breakpoints": [{"id": "1", "kind": "gate"}]},
        {"breakpoints": [{"id": 1, "kind": "gate", "state": "weird"}]},
        {"breakpoints": [{"id": 1, "kind": "gate"}, {"id": 1, "kind": "gate"}]},
        {"assertions": [{"id": 1, "expected_kind": "text", "expected": "|0>", "threshold": 2}]},
        {"assertions": [{"id": 1, "expected_kind": "text", "expected": 5}]},
        {"partition": [0, "a"]},
        {"pinned_kind": "both"},
        {"breakpoints": [{"id": i, "kind": "gate"} for i in range(checks.MAX_ITEMS + 1)]},
    ],
)
def test_broken_inspector_data_is_refused(raw) -> None:
    with pytest.raises(ValueError):
        checks.from_dict(raw)


def test_project_file_v6_keeps_checks_and_stays_small_when_unused(tmp_path) -> None:
    path = tmp_path / "a.qcs"
    model = build(2, BELL)
    save_project(path, Project(model, Experiment(), sample()))
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["format_version"] == CURRENT_VERSION and "inspector" in saved
    assert load_project(path).inspector == sample()
    save_project(path, Project(model, Experiment()))
    assert "inspector" not in json.loads(path.read_text(encoding="utf-8"))  # 沒用到：和第 5 版一樣


def test_historical_v5_project_opens_with_empty_inspector_data() -> None:
    project = load_project(DATA / "v5_noise_rules.qcs")
    assert project.inspector.is_empty() and project.experiment.shots == 1024
    assert project.model.num_qubits == 2 and len(project.model.operations) == 2
    assert to_dict(project)["format_version"] == CURRENT_VERSION  # 存回去就是目前版本


def test_broken_inspector_field_fails_to_open_with_a_clear_message() -> None:
    data = json.loads((DATA / "v5_noise_rules.qcs").read_text(encoding="utf-8"))
    data["inspector"] = {"assertions": [{"id": 1, "expected_kind": "text", "expected": 5}]}
    with pytest.raises(FormatError, match="逐步檢視"):
        from_dict(data)
