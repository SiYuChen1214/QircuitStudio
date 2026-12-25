"""Pauli 算式的讀法：合法的算式、白話的錯誤訊息、不能用 eval 的保證。"""

from __future__ import annotations

import math
import re

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from qiskit.quantum_info import SparsePauliOp

from qcs.core import bitorder
from qcs.core.analysis.pauli_expr import (
    MAX_TEXT,
    PauliExprError,
    parse_pauli_expression,
    parse_terms,
    pauli_expectation,
)


def terms(text: str, n: int = 2) -> dict[str, float]:
    """讀出來的項，字串寫回介面順序（最左邊是 q0），和輸入的寫法一樣。"""
    return {bitorder.pauli_to_display(t.label): t.coeff for t in parse_terms(text, n)}


@pytest.mark.parametrize(
    ("text", "n", "expected"),
    [
        ("ZZ", 2, {"ZZ": 1.0}),
        ("zz".upper(), 2, {"ZZ": 1.0}),
        ("0.5*XX + YY", 2, {"XX": 0.5, "YY": 1.0}),
        ("XX*0.5", 2, {"XX": 0.5}),
        ("-ZZ", 2, {"ZZ": -1.0}),
        ("XX - YY", 2, {"XX": 1.0, "YY": -1.0}),
        ("(1/2)*XX", 2, {"XX": 0.5}),
        ("1/2*XX", 2, {"XX": 0.5}),
        ("XX/4", 2, {"XX": 0.25}),
        ("pi*ZZ", 2, {"ZZ": math.pi}),
        ("sqrt(2)*XI + IX", 2, {"XI": math.sqrt(2), "IX": 1.0}),
        ("2*(3+4)*ZZ", 2, {"ZZ": 14.0}),
        ("1e-3*ZI", 2, {"ZI": 1e-3}),
        ("2e2*ZI", 2, {"ZI": 200.0}),
        ("XXZ + ZZX", 3, {"XXZ": 1.0, "ZZX": 1.0}),
        ("--ZZ", 2, {"ZZ": 1.0}),
        ("  0.5 * XX   +   YY  ", 2, {"XX": 0.5, "YY": 1.0}),
    ],
)
def test_valid_expressions(text, n, expected) -> None:
    assert terms(text, n) == pytest.approx(expected)


def test_identical_strings_are_merged_and_cancelling_terms_stay_as_zero() -> None:
    assert terms("ZZ + ZZ + 0.5*ZZ") == pytest.approx({"ZZ": 2.5})
    assert terms("ZZ - ZZ") == pytest.approx({"ZZ": 0.0})


def test_the_result_is_a_sparse_pauli_op_with_qiskit_label_order() -> None:
    op = parse_pauli_expression("0.5*XI + 2*IZ", 2)
    assert isinstance(op, SparsePauliOp)
    expected = SparsePauliOp(["IX", "ZI"], coeffs=[0.5, 2.0])
    assert np.allclose(op.to_matrix(), expected.to_matrix())
    # 使用者寫的 XI：最左邊是 q0，所以是 q0 做 X；Qiskit 的字串是 IX
    assert op.paulis[0].to_label() == "IX"


@pytest.mark.parametrize(
    ("text", "n", "message"),
    [
        ("", 2, "還沒有輸入"),
        ("   ", 2, "還沒有輸入"),
        ("Z", 2, "電路有 2 個量子位元"),
        ("ZZZ", 2, "要寫滿 2 個字"),
        ("0.5", 2, "沒有 Pauli 字串"),
        ("0.5 + ZZ", 2, "不能直接相加"),
        ("ZZ + 1", 2, "不能直接相加"),
        ("XX*YY", 2, "不能相乘"),
        ("ZZ/XX", 2, "不能除以 Pauli"),
        ("ZZ/0", 2, "不能除以 0"),
        ("(ZZ", 2, "少了右括號"),
        ("ZZ)", 2, "多了東西"),
        ("ZZ +", 2, "突然結束"),
        ("* ZZ", 2, "不該出現"),
        ("ZZ ZZ", 2, "多了東西"),
        ("zz", 2, "看不懂「zz」"),
        ("ab*ZZ", 2, "看不懂"),
        ("ZA", 2, "看不懂"),
        ("sqrt(-1)*ZZ", 2, "負數的根號"),
        ("sqrt(ZZ)", 2, "只能放數字"),
        ("sqrt 2", 2, "需要左括號"),
        ("2$ZZ", 2, "不能用"),
        ("__import__('os')", 2, "不能用"),
        ("1.2.3*ZZ", 2, "不是正確的數字"),
        ("ZZ" + "+ZZ" * 5000, 2, "太長"),
    ],
)
def test_bad_expressions_get_plain_messages_that_point_at_the_problem(text, n, message) -> None:
    with pytest.raises(PauliExprError, match=message):
        parse_terms(text, n)


def test_an_error_message_says_where_the_problem_is() -> None:
    with pytest.raises(PauliExprError, match=r"第 6 個字"):
        parse_terms("ZZ + $", 2)


def test_zero_qubits_is_refused() -> None:
    with pytest.raises(PauliExprError, match="至少要有一個量子位元"):
        parse_terms("Z", 0)


def test_code_injection_is_just_a_syntax_error_and_nothing_runs(tmp_path) -> None:
    """絕不使用 eval／exec：想夾帶程式碼的輸入只會被當成讀不懂的算式。"""
    marker = tmp_path / "pwned"
    for text in (
        f"__import__('pathlib').Path(r'{marker}').write_text('x')",
        f"open(r'{marker}', 'w')",
        "(lambda: 0)()",
        "ZZ if 1 else XX",
    ):
        with pytest.raises(PauliExprError):
            parse_terms(text, 2)
    assert not marker.exists()


def test_the_length_limit_exists() -> None:
    assert MAX_TEXT > 100
    with pytest.raises(PauliExprError, match="太長"):
        parse_terms("Z" * (MAX_TEXT + 1), 2)


def test_a_caller_that_checked_the_typed_text_can_lift_the_length_limit() -> None:
    """模型面板先把 X_0 Y_1 展開成每個位元一個字母才送進來，展開後的長度不是使用者打的長度。"""
    words = ["I" * i + "XY" + "I" * (98 - i) for i in range(99)]
    text = "+".join(words)
    assert len(text) > MAX_TEXT
    with pytest.raises(PauliExprError, match="太長"):
        parse_terms(text, 100)
    read = parse_terms(text, 100, max_text=None)
    assert [t.label for t in read] == [word[::-1] for word in words]


@pytest.mark.parametrize(
    ("text", "message"),
    [("ZZ + $", "第 106 個字「$」不能用"), ("ZZ + ab", "（第 106 個字附近）")],
    ids=["character", "token"],
)
def test_a_caller_that_rewrote_the_text_can_translate_positions(text, message) -> None:
    with pytest.raises(PauliExprError, match=re.escape(message)):
        parse_terms(text, 2, locate=lambda i: i + 100)


READERS = pytest.mark.parametrize(
    "read",
    [parse_pauli_expression, lambda text, n: pauli_expectation(np.array([1, 0, 0, 0]), text, n)],
    ids=["operator", "expectation"],
)


@READERS
@pytest.mark.parametrize(
    ("text", "where"), [("ZZ + $", "第 6 個字「$」"), ("0.5*ZZ + ab", "（第 10 個字附近）")]
)
def test_other_callers_keep_counting_the_text_they_pass_in(read, text, where) -> None:
    with pytest.raises(PauliExprError, match=re.escape(where)):
        read(text, 2)


@READERS
def test_other_callers_keep_the_length_limit(read) -> None:
    fits = "+".join(["ZZ"] * 667)
    assert len(fits) == MAX_TEXT
    read(fits, 2)
    with pytest.raises(PauliExprError, match=f"超過 {MAX_TEXT} 個字"):
        read(f"-{fits}", 2)


# ── 性質測試：隨機組出來的算式，讀出來的矩陣和直接用 Qiskit 組的一樣 ────
LABELS = st.text(alphabet="IXYZ", min_size=3, max_size=3)
COEFFS = st.floats(min_value=-5, max_value=5, allow_nan=False, allow_infinity=False)


@settings(max_examples=60, deadline=None)
@given(st.lists(st.tuples(COEFFS, LABELS), min_size=1, max_size=5))
def test_random_sums_of_terms_equal_the_qiskit_construction(pairs) -> None:
    text = " + ".join(f"({c!r})*{label}" for c, label in pairs)
    ours = parse_pauli_expression(text, 3)
    # 使用者的字串最左邊是 q0；Qiskit 的字串最右邊是 q0
    theirs = SparsePauliOp([label[::-1] for _c, label in pairs], coeffs=[c for c, _l in pairs])
    assert np.allclose(ours.to_matrix(), theirs.to_matrix(), atol=1e-12)
