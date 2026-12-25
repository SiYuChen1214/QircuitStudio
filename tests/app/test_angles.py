"""角度單位：度 ↔ 弧度算式的換算。電路裡一律存弧度。"""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from qcs.app.angles import DEG, RAD, format_degrees, from_radian_text, to_radian_text
from qcs.core.expr import ExprError, evaluate


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        ("90", "pi/2"),
        ("45", "pi/4"),
        ("180", "pi"),
        ("360", "2*pi"),
        ("30", "pi/6"),
        ("120", "2*pi/3"),
        ("-90", "-pi/2"),
        ("-180", "-pi"),
        ("0", "0"),
        ("22.5", "pi/8"),
        ("180/3", "pi/3"),
        ("45+45", "pi/2"),
        ("90°", "pi/2"),
        (" 90 ", "pi/2"),
        ("37.3", "37.3*pi/180"),
    ],
)
def test_degrees_are_stored_as_radian_expressions(typed, stored) -> None:
    assert to_radian_text(typed, DEG) == stored
    # 存起來的算式算出來要等於輸入的度數換算成弧度
    assert evaluate(stored) == pytest.approx(
        evaluate(typed.replace("°", "").strip()) * math.pi / 180, abs=1e-12
    )


def test_radians_are_left_exactly_as_typed() -> None:
    for text in ("pi/2", "  pi/4 ", "0.5", "theta*2", r"\frac{\pi}{3}"):
        assert to_radian_text(text, RAD) == text.strip()


def test_named_parameters_are_wrapped_not_evaluated() -> None:
    assert to_radian_text("theta", DEG) == "(theta)*pi/180"
    assert to_radian_text("2*theta+10", DEG) == "(2*theta+10)*pi/180"
    assert from_radian_text("(theta)*pi/180", DEG) == "theta"  # 還原成使用者寫的樣子
    assert from_radian_text("theta", DEG) == "(theta)*180/pi"  # 弧度寫的含參數算式：換成度的寫法


def test_the_tau_symbol_is_a_number_unless_the_circuit_has_that_parameter() -> None:
    assert to_radian_text("τ", DEG) == to_radian_text("tau", DEG)
    assert from_radian_text("τ/2", DEG) == "180"
    assert to_radian_text("τ", DEG, {"τ": 30.0}) == "(τ)*pi/180"
    assert from_radian_text("τ/2", DEG, {"τ": 30.0}) == "(τ/2)*180/pi"


def test_two_wrapped_terms_are_not_unwrapped_as_one() -> None:
    """頭尾剛好像 (…)*pi/180、但括號不是同一對：不能拆成「theta)*pi/180+(phi」。"""
    values = {"theta": 30.0, "phi": 60.0}
    stored = "(theta)*pi/180+(phi)*pi/180"
    typed_back = to_radian_text(from_radian_text(stored, DEG), DEG)
    assert evaluate(typed_back, values) == pytest.approx(evaluate(stored, values))


@pytest.mark.parametrize("text", ["90/theta", "log(theta)", "sqrt(theta-2)"])
def test_the_syntax_check_does_not_guess_parameter_values(text) -> None:
    """參數的實際值由電路檢查；換單位時不能假設它是 0，否則 90/theta 會被說成「不能除以 0」。"""
    assert to_radian_text(text, DEG) == f"({text})*pi/180"


@pytest.mark.parametrize("text", ["theta.real", "f(theta)", "theta if theta else 1", "[theta]"])
def test_unsupported_syntax_with_a_parameter_is_still_refused(text) -> None:
    with pytest.raises(ExprError):
        to_radian_text(text, DEG)


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("pi/2", "90"),
        ("pi", "180"),
        ("2*pi", "360"),
        ("-pi/4", "-45"),
        ("0", "0"),
        ("pi/8", "22.5"),
        ("1", "57.29577951"),  # 1 rad
        ("1.5707963267948966", "90"),
        (r"\frac{\pi}{3}", "60"),  # LaTeX 寫的弧度也讀得懂
    ],
)
def test_radian_expressions_are_shown_as_degrees(stored, shown) -> None:
    assert from_radian_text(stored, DEG) == shown


def test_the_radian_unit_shows_the_stored_text_unchanged() -> None:
    assert from_radian_text("pi/2", RAD) == "pi/2"
    assert from_radian_text("theta*2", RAD) == "theta*2"


def test_bad_input_gets_the_plain_expression_error() -> None:
    for text in ("abc(", "1/0", "", "foo"):
        if text in ("foo",):  # 沒有這個具名參數：語法上合法（會在電路層檢查）
            continue
        with pytest.raises(ExprError):
            to_radian_text(text, DEG)


def test_degree_formatting() -> None:
    assert format_degrees(90.0) == "90" and format_degrees(89.99999999999) == "90"
    assert format_degrees(22.5) == "22.5" and format_degrees(-0.0) == "0"


@settings(max_examples=100, deadline=None)
@given(st.integers(min_value=-720, max_value=720))
def test_integer_degrees_round_trip_through_the_stored_expression(d) -> None:
    stored = to_radian_text(str(d), DEG)
    assert evaluate(stored) == pytest.approx(math.radians(d), abs=1e-12)
    assert from_radian_text(stored, DEG) == str(d)


@settings(max_examples=100, deadline=None)
@given(st.floats(min_value=-720, max_value=720, allow_nan=False, allow_infinity=False))
def test_any_degree_value_round_trips_to_the_same_radians(d) -> None:
    stored = to_radian_text(repr(d), DEG)
    assert evaluate(stored) == pytest.approx(math.radians(d), abs=1e-9)
