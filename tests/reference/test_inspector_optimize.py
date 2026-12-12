"""階段 5f 第 3 批：電路最佳化提示。

保證：每一筆提示套用之後，電路的 Operator 和原本**完全相同**（Qiskit 驗證）；
不該提示的（被隔開、帶條件、不同位元）不能誤標。
"""

from __future__ import annotations

import math
import random

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from qiskit.quantum_info import Operator

from qcs.app.edits import ApplyOptimization
from qcs.core.convert import to_qiskit
from qcs.core.inspector.optimize import CANCEL, MERGE, apply_hint, apply_hints, describe, find_hints
from qcs.core.model import CircuitModel
from tests.reference.test_inspector_core import build

pytestmark = pytest.mark.reference


def operator(model: CircuitModel) -> np.ndarray:
    return Operator(to_qiskit(model, for_state=True)).data


def kinds(model: CircuitModel) -> list[tuple[str, str]]:
    return [(h.kind, h.gate) for h in find_hints(model)]


@pytest.mark.parametrize(
    ("ops", "want"),
    [
        ([("h", (0,)), ("h", (0,))], [(CANCEL, "h")]),
        ([("x", (1,)), ("x", (1,))], [(CANCEL, "x")]),
        ([("cx", (0, 1)), ("cx", (0, 1))], [(CANCEL, "cx")]),
        ([("s", (0,)), ("sdg", (0,))], [(CANCEL, "s")]),
        ([("sdg", (0,)), ("s", (0,))], [(CANCEL, "sdg")]),
        ([("t", (0,)), ("tdg", (0,))], [(CANCEL, "t")]),
        ([("sx", (0,)), ("sxdg", (0,))], [(CANCEL, "sx")]),
        ([("cz", (0, 1)), ("cz", (1, 0))], [(CANCEL, "cz")]),  # CZ 對調位元還是同一個閘
        ([("swap", (0, 1)), ("swap", (1, 0))], [(CANCEL, "swap")]),
        ([("ccx", (0, 1, 2)), ("ccx", (0, 1, 2))], [(CANCEL, "ccx")]),
        ([("rz", (0,), ["0.3"]), ("rz", (0,), ["0.5"])], [(MERGE, "rz")]),
        ([("rx", (1,), ["pi/4"]), ("rx", (1,), ["pi/2"])], [(MERGE, "rx")]),
        ([("cp", (0, 1), ["0.3"]), ("cp", (1, 0), ["0.2"])], [(MERGE, "cp")]),
        ([("rzz", (0, 1), ["0.3"]), ("rzz", (1, 0), ["0.2"])], [(MERGE, "rzz")]),
        ([("crz", (0, 1), ["0.3"]), ("crz", (0, 1), ["0.2"])], [(MERGE, "crz")]),
    ],
)
def test_expected_hints_and_the_operator_is_unchanged(ops, want) -> None:
    model = build(3, ops)
    assert kinds(model) == want
    before = operator(model)
    apply_hint(model, find_hints(model)[0])
    assert np.allclose(operator(model), before, atol=1e-12)
    assert len(model.operations) == (0 if want[0][0] == CANCEL else 1)


@pytest.mark.parametrize(
    "ops",
    [
        [("h", (0,)), ("x", (0,))],  # 不同的閘
        [("h", (0,)), ("h", (1,))],  # 不同位元
        [("h", (0,)), ("cx", (0, 1)), ("h", (0,))],  # 中間隔著碰到 q0 的閘
        [("h", (0,)), ("barrier", (0,)), ("h", (0,))],  # 隔板擋住
        [("h", (0,)), ("measure", (0,)), ("h", (0,))],
        [("cx", (0, 1)), ("cx", (1, 0))],  # CX 反過來不是同一個閘
        [("cx", (0, 1)), ("h", (1,)), ("cx", (0, 1))],
        [("s", (0,)), ("s", (0,))],  # S·S = Z，不是抵消
        [("t", (0,)), ("t", (0,))],
        [("rx", (0,), ["0.3"]), ("ry", (0,), ["0.5"])],  # 不同軸不能合併
        [("crz", (0, 1), ["0.3"]), ("crz", (1, 0), ["0.2"])],  # 控制與目標不同
        [("cx", (0, 1)), ("cx", (0, 2))],
        [("ccx", (0, 1, 2)), ("ccx", (1, 0, 2))],  # 保守：控制位元順序不同不提示
    ],
)
def test_things_that_must_not_be_flagged(ops) -> None:
    assert find_hints(build(3, ops)) == []


def test_gates_on_other_qubits_do_not_block() -> None:
    model = build(3, [("h", (0,)), ("x", (1,)), ("cx", (1, 2)), ("h", (0,))])
    assert [h.gate for h in find_hints(model)] == ["h"]


def test_conditioned_gates_are_never_flagged() -> None:
    model = build(2, [("h", (0,)), ("h", (0,))])
    model.operations[1] = model.operations[1].__class__(
        *(model.operations[1].id, "h", (0,), (), (), (0, 1))
    )
    assert find_hints(model) == []


def test_hints_are_disjoint_and_a_triple_flags_one_pair() -> None:
    model = build(1, [("h", (0,))] * 3 + [("h", (0,))] * 2)
    hints = find_hints(model)
    ids = [i for h in hints for i in h.op_ids]
    assert len(ids) == len(set(ids)) == 4  # 五個 H：兩組抵消，剩一個


def test_merge_keeps_symbolic_parameters_and_sums_numbers() -> None:
    model = CircuitModel(num_qubits=1, variables={"theta": 0.7})
    for params in (["theta"], ["pi/2"]):
        model.operations.append(model.new_operation("rz", (0,), tuple(params)))
    (hint,) = find_hints(model)
    assert hint.merged == "(theta)+(pi/2)"
    before = operator(model)
    apply_hint(model, hint)
    assert np.allclose(operator(model), before, atol=1e-12)
    numeric = build(1, [("rz", (0,), ["0.25"]), ("rz", (0,), ["0.5"])])
    assert find_hints(numeric)[0].merged == "0.75"


def test_apply_refuses_a_stale_hint() -> None:
    model = build(1, [("h", (0,)), ("h", (0,))])
    (hint,) = find_hints(model)
    model.operations.append(model.new_operation("x", (0,)))
    model.operations.insert(1, model.new_operation("z", (0,)))  # 兩個 H 被隔開了
    with pytest.raises(ValueError):
        apply_hint(model, hint)


def test_edit_applies_everything_and_undo_restores_exactly() -> None:
    model = build(
        2,
        [("h", (0,)), ("h", (0,)), ("rz", (1,), ["0.1"]), ("rz", (1,), ["0.2"]), ("cx", (0, 1))],
    )
    snapshot = model.snapshot()
    before = operator(model)
    edit = ApplyOptimization(find_hints(model))
    edit.apply(model)
    assert [op.gate for op in model.operations] == ["rz", "cx"]
    assert np.allclose(operator(model), before, atol=1e-12)
    edit.revert(model)
    assert model.snapshot() == snapshot
    with pytest.raises(ValueError):
        ApplyOptimization([]).apply(model)


def test_descriptions_name_the_gates_and_qubits() -> None:
    model = build(2, [("s", (1,)), ("sdg", (1,))])
    text = describe(find_hints(model)[0], model)
    assert "S" in text and "S†" in text and "q[1]" in text


# ── 隨機電路：每一筆提示都保證 Operator 不變 ────────────────
ONE = ["h", "x", "y", "z", "s", "sdg", "t", "tdg", "sx", "sxdg"]
ROT = ["rx", "ry", "rz", "p"]
TWO = ["cx", "cz", "swap", "cy", "ch"]
ROT2 = ["crx", "cry", "crz", "cp", "rxx", "ryy", "rzz"]


@st.composite
def circuits(draw):
    n = draw(st.integers(2, 3))
    rng = random.Random(draw(st.integers(0, 2**31)))
    model = CircuitModel(num_qubits=n)
    for _ in range(draw(st.integers(2, 16))):
        pick = rng.random()
        qs = tuple(rng.sample(range(n), 2))
        if pick < 0.3:
            gate, qubits, params = rng.choice(ONE), (rng.randrange(n),), None
        elif pick < 0.5:
            gate, qubits, params = (
                rng.choice(ROT),
                (rng.randrange(n),),
                (f"{rng.uniform(-3, 3):.3f}",),
            )
        elif pick < 0.75:
            gate, qubits, params = rng.choice(TWO), qs, None
        elif pick < 0.9:
            gate, qubits, params = rng.choice(ROT2), qs, (f"{rng.uniform(-3, 3):.3f}",)
        else:
            gate, qubits, params = (
                "ccx",
                tuple(rng.sample(range(n), 3)) if n == 3 else qs[:1] * 0,
                None,
            )
            if n < 3:
                continue
        model.operations.append(model.new_operation(gate, qubits, params))
        if (
            rng.random() < 0.6 and gate != "ccx"
        ):  # 常常重複上一個閘（甚至對調位元、換成逆閘），好製造提示
            again = {
                "s": "sdg",
                "sdg": "s",
                "t": "tdg",
                "tdg": "t",
                "sx": "sxdg",
                "sxdg": "sx",
            }.get(gate, gate)
            q2 = qubits[::-1] if len(qubits) == 2 and rng.random() < 0.5 else qubits
            model.operations.append(
                model.new_operation(again, q2, (f"{rng.uniform(-3, 3):.3f}",) if params else None)
            )
    return model


@settings(max_examples=150, deadline=None)
@given(circuits())
def test_every_flagged_pair_keeps_the_operator_exactly(model) -> None:
    before = operator(model)
    hints = find_hints(model)
    ids = [i for h in hints for i in h.op_ids]
    assert len(ids) == len(set(ids))  # 互不重疊
    for hint in hints:  # 每一筆單獨套用都成立
        trial = CircuitModel(
            num_qubits=model.num_qubits, operations=list(model.operations), next_id=model.next_id
        )
        apply_hint(trial, hint)
        assert np.allclose(operator(trial), before, atol=1e-9), hint
    everything = CircuitModel(
        num_qubits=model.num_qubits, operations=list(model.operations), next_id=model.next_id
    )
    if hints:
        apply_hints(everything, hints)
        assert np.allclose(operator(everything), before, atol=1e-9)
        assert len(everything.operations) < len(model.operations)


def test_merged_rotation_angle_is_the_numeric_sum() -> None:
    model = build(1, [("rz", (0,), ["1.1"]), ("rz", (0,), ["2.3"])])
    apply_hint(model, find_hints(model)[0])
    assert math.isclose(float(model.operations[0].params[0]), 3.4, rel_tol=1e-12)


def test_applying_all_survives_new_adjacencies_created_by_earlier_ones() -> None:
    """X [H H] X X：先抵消 H·H 之後 X 會和別的 X 相鄰，原本的 X·X 提示仍要有效。"""
    model = build(1, [("x", (0,)), ("h", (0,)), ("h", (0,)), ("x", (0,)), ("x", (0,))])
    before = operator(model)
    hints = find_hints(model)
    assert len(hints) == 2
    apply_hints(model, hints)
    assert np.allclose(operator(model), before, atol=1e-12) and len(model.operations) == 1
