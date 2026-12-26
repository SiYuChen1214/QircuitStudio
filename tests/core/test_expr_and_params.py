"""參數算式（白名單、不用 eval）、含參數的閘、所有閘的程式碼與雜訊。"""

from __future__ import annotations

import contextlib
import math

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from qiskit.quantum_info import Operator

from qcs.core.convert import to_qiskit
from qcs.core.expr import (
    ExprError,
    evaluate,
    evaluate_complex,
    free_names,
    validate_variable_name,
)
from qcs.core.gates import GATES
from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.model import CircuitModel
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.sim import SimRequest, run_simulation


# ── 算式 ─────────────────────────────────────────────
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("pi/4", math.pi / 4),
        ("2*pi/3", 2 * math.pi / 3),
        ("-pi", -math.pi),
        ("π/2", math.pi / 2),
        ("2^3", 8.0),
        ("sqrt(2)/2", math.sqrt(2) / 2),
        ("sin(pi/2) + cos(0)", 2.0),
        ("tau", math.tau),
        ("(1+2)*3 - 4/8", 8.5),
    ],
)
def test_expressions_evaluate(text, expected) -> None:
    assert evaluate(text) == pytest.approx(expected, abs=1e-12)


def test_variables_are_substituted_and_listed() -> None:
    assert evaluate("theta*2", {"theta": 0.25}) == pytest.approx(0.5)
    assert free_names("a*sin(b)+pi") == {"a", "b"}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "__import__('os').system('echo hi')",  # 不能呼叫任意函式
        "open('x')",
        "pi.real",  # 不能取屬性
        "[1, 2][0]",  # 不能用清單
        "'abc'",
        "1 if 1 else 2",
        "lambda: 1",
        "9**9**9",  # 次方太大
        "1/0",
        "sqrt(-1)",
        "log(0)",
        "unknown_name",
        "pi +",
        "1" * 300,
        "True",
        "1e999*1e999",
    ],
)
def test_dangerous_or_invalid_expressions_are_rejected_with_friendly_errors(text) -> None:
    with pytest.raises(ExprError):
        evaluate(text)


def test_evaluate_never_uses_eval() -> None:
    import inspect

    import qcs.core.expr as module

    source = inspect.getsource(module)
    assert "eval(" not in source.replace("evaluate(", "").replace("ast.parse", "")
    assert "exec(" not in source


@settings(max_examples=100, deadline=None)
@given(st.text(max_size=40))
def test_random_text_never_crashes_only_raises_expr_error(text) -> None:
    with contextlib.suppress(ExprError):
        evaluate(text)


@pytest.mark.parametrize("name", ["theta", "θ", "τ_1", "a1", "_x"])
def test_valid_variable_names(name) -> None:
    validate_variable_name(name)


@pytest.mark.parametrize("name", ["", "1a", "a b", "pi", "qc", "for", "__x", "sin", "SHOTS"])
def test_invalid_variable_names(name) -> None:
    with pytest.raises(ExprError):
        validate_variable_name(name)


@pytest.mark.parametrize(
    ("name", "read_as"),
    [
        ("ｔａｕ", "tau"),  # 會變成常數
        ("ｔｈｅｔａ", "theta"),
        ("θ１", "θ1"),
        ("\u03d5", "\u03c6"),  # 不是全形也會變：ϕ → φ
    ],
)
def test_names_that_become_another_name_in_expressions_are_rejected(name, read_as) -> None:
    """解析算式時 ｔｈｅｔａ 會變成 theta。照原樣存的參數就找不到，或對到別的參數、常數。"""
    with pytest.raises(ExprError, match=f"「{name}」.*「{read_as}」.*半形字母"):
        validate_variable_name(name)


# ── 含參數的閘 ───────────────────────────────────────
def test_parameter_count_and_defaults() -> None:
    model = CircuitModel(num_qubits=2)
    op = model.new_operation("rx", (0,))
    assert op.params == ("pi/2",)
    assert model.new_operation("u", (0,)).params == ("pi/2", "0", "pi")
    assert model.new_operation("h", (0,)).params == ()
    with pytest.raises(ValueError, match="參數"):
        model.new_operation("rx", (0,), ("1", "2"))
    with pytest.raises(ValueError, match="沒有定義"):
        model.new_operation("rx", (0,), ("theta",))


def test_named_parameter_drives_the_circuit_and_snapshot_roundtrips() -> None:
    model = CircuitModel(num_qubits=1)
    model.set_variable("theta", 0.9)
    model.operations.append(model.new_operation("ry", (0,), ("theta*2",)))
    expected = Operator.from_label("X").data * 0  # 佔位，下面直接比對 RY(1.8)
    from qiskit import QuantumCircuit

    native = QuantumCircuit(1)
    native.ry(1.8, 0)
    assert np.allclose(Operator(to_qiskit(model)).data, Operator(native).data)
    assert expected.shape == (2, 2)
    clone = CircuitModel.from_snapshot(model.snapshot())
    assert clone.snapshot() == model.snapshot()
    assert clone.variables == {"theta": 0.9}
    assert clone.operations[0].params == ("theta*2",)
    assert model.variable_in_use("theta")
    assert not model.variable_in_use("phi")


def test_old_snapshots_without_params_or_variables_still_load() -> None:
    old = {
        "num_qubits": 2,
        "operations": [{"id": 1, "gate": "h", "qubits": [0]}],
        "next_id": 2,
    }
    model = CircuitModel.from_snapshot(old)
    assert model.operations[0].params == ()
    assert model.variables == {}


# ── 程式碼：每一種閘都能獨立執行，Operator 一致 ─────────
UNITARY = [s for s in GATES if s.category != "measure"]  # 測量、重置、隔板另外測


@pytest.mark.parametrize("spec", UNITARY, ids=lambda s: s.id)
def test_generated_code_line_for_every_gate_runs_and_matches(spec) -> None:
    from qiskit import QuantumCircuit

    n = spec.num_qubits + 1
    qubits = tuple(reversed(range(spec.num_qubits)))
    model = CircuitModel(num_qubits=n)
    model.set_variable("theta", 0.3)
    exprs = ("theta*2", "pi/3", "-0.5")[: spec.num_params]
    model.operations.append(model.new_operation(spec.id, qubits, exprs))
    code = generate_qiskit_code(model, Experiment(bases=("Z",), shots=8))
    scope: dict = {}
    header = code.split("psi = Statevector")[0]  # 到「建立電路」為止
    exec(compile(header, "<generated>", "exec"), scope)
    assert np.allclose(Operator(scope["qc"]).data, Operator(to_qiskit(model)).data, atol=1e-12)
    assert isinstance(scope["qc"], QuantumCircuit)


# ── 雜訊真的套在每一種閘上（包含被拆開的 3 位元以上閘）──
@pytest.mark.parametrize("spec", [s for s in UNITARY if s.id != "id"], ids=lambda s: s.id)
def test_noise_is_actually_applied_to_every_gate(spec) -> None:
    n = spec.num_qubits
    model = CircuitModel(num_qubits=n)
    # 先把位元帶到非平凡的狀態，再放上要測的閘
    for q in range(n):
        model.operations.append(model.new_operation("h", (q,)))
    model.operations.append(model.new_operation(spec.id, tuple(range(n))))
    exp = Experiment(bases=("Z",), shots=64, noise=NoiseProfile(True, 0.1, 0.1, 0.0))
    result = run_simulation(SimRequest(model.snapshot(), exp))
    assert result.fidelity is not None
    assert result.fidelity < 0.999, f"{spec.id} 的雜訊似乎沒有套上"


# ── LaTeX 寫法 ───────────────────────────────────────
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (r"\frac{\pi}{4}", math.pi / 4),
        (r"2\pi", 2 * math.pi),
        (r"\frac{1}{2}\pi", math.pi / 2),
        (r"\sqrt{2}/2", math.sqrt(2) / 2),
        (r"\frac{\sqrt{3}}{2}", math.sqrt(3) / 2),
        (r"-\pi/3", -math.pi / 3),
        (r"\cos(\pi/3)", 0.5),
        (r"2\cdot\pi", 2 * math.pi),
        (r"\left(1+2\right)\pi", 3 * math.pi),
        (r"\theta^{2}", 4.0),
        (r"\frac{\theta}{2}", 1.0),
        (r"2^{3}", 8.0),
    ],
)
def test_latex_expressions_evaluate(text, expected) -> None:
    assert evaluate(text, {"theta": 2.0}) == pytest.approx(expected, abs=1e-12)


def test_latex_greek_names_map_to_variable_names() -> None:
    assert evaluate(r"\lambda + \phi", {"lam": 0.5, "phi": 0.25}) == pytest.approx(0.75)
    assert free_names(r"\theta + \lambda") == {"theta", "lam"}


@pytest.mark.parametrize(
    "text",
    [r"\frac12", r"\foo", r"\frac{1}{", "}", r"\input{x}", "\\", r"\frac{1}{0}", r"\write18{x}"],
)
def test_bad_latex_is_rejected_with_friendly_errors(text) -> None:
    with pytest.raises(ExprError):
        evaluate(text)


@pytest.mark.parametrize(
    ("latex", "plain"),
    [
        (r"\frac{\pi}{4}", "((pi)/(4))"),
        (r"\dfrac {1} {2}\pi", "((1)/(2))*pi"),
        (r"\sqrt{\tfrac{1}{2}} x", "sqrt(((1)/(2)))*x"),
        (r"\left( 1 \cdot 2 \right) \times 3 \div 4", "( 1 * 2 ) * 3 / 4"),
        (r"\theta^{2} + {x}^2", "theta**(2) + (x)**2"),
        (r"i\pi", "i*pi"),
        (r"\mathrm{i}\pi\,\lambda", "i*pi*lam"),
        (r"\pi\mathrm{}\pi", "pipi"),
        (r"\mathrm{a\mathrm{}}\pi", "a*pi"),
        (r"1e-3\pi", "1e-3*pi"),
        (r" {2π × 3} ÷ 4^2 ", "(2*pi * 3) / 4**2"),
        (r"2\theta_1\pi", "2*theta_1*pi"),
    ],
)
def test_latex_is_rewritten_exactly_like_this(latex, plain) -> None:
    from qcs.core.expr import to_plain
    from qcs.core.traced_text import TracedText

    assert to_plain(TracedText(latex)).text == plain


def test_rewritten_latex_knows_where_every_symbol_came_from() -> None:
    from qcs.core.expr import to_plain
    from qcs.core.traced_text import TracedText

    typed = r" \frac{ab}{\sqrt{2}}\pi^3"
    text = to_plain(TracedText(typed))
    assert text.text == "((ab)/(sqrt(2)))*pi**3"
    came_from = "".join(typed[text.source(i)] for i in range(len(text.text)))
    assert came_from == r"\\ab}}}\\\\\2}}}\\\^^3"


def test_added_multiplication_sign_does_not_move_the_number_before_it() -> None:
    from qcs.core.expr import to_plain
    from qcs.core.traced_text import TracedText

    typed = "12.5 ab + (10)c"
    text = to_plain(TracedText(typed))
    assert text.text == "12.5*ab + (10)*c"
    came_from = "".join(typed[text.source(i)] for i in range(len(text.text)))
    assert came_from == "12.5 ab + (10)cc"


def test_plain_text_with_positions_is_the_same_as_without() -> None:
    """兩條路各有一份步驟：參數算式很常算，不追蹤位置。"""
    from qcs.core.expr import to_plain, to_python
    from qcs.core.traced_text import TracedText

    for text in (
        " 2*pi ",
        "2*π×3÷4^2",
        "2π/3 + 1e-3x",
        "theta1a*2(theta1+.5 pi)",
        r"\frac{1}{2}\pi",
        r" \sqrt{2}(1+2)\theta × 3^{2} ",
        r"2\theta_1 + (1+1)theta1a",
    ):
        assert to_plain(TracedText(text)).text == to_python(text)


def test_pretty_display_is_compact() -> None:
    from qcs.core.expr import pretty

    assert pretty(r"\frac{\pi}{4}") == "π/4"
    assert pretty("pi/2") == "π/2"
    assert pretty(r"2\pi") == "2π"
    assert pretty("theta*2") == "theta*2"
    assert pretty(r"\theta^{2}") == "theta^2"
    assert pretty("sqrt(2)") == "sqrt(2)"


ANGLES = {"theta": 0.7, "phi": 0.3, "e": 1.7, "e1": 2.3, "x1": 1.1}


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (r"\frac{\pi}{3+3}", "π/(3+3)"),
        (r"\frac{\pi+1}{2}", "(π+1)/2"),
        (r"\frac{2}{3\phi}", "2/(3phi)"),
        (r"\frac{\pi}{2\theta}", "π/(2theta)"),
        (r"2-\frac{1+\theta}{2}", "2-(1+theta)/2"),
        (r"\theta/\frac{1}{2}", "theta/(1/2)"),
        (r"\frac{\pi}{2}^2", "(π/2)^2"),
        (r"2^\frac{1}{2}", "2^(1/2)"),
        (r"-\frac{\pi+1}{2}", "-(π+1)/2"),
        (r"\frac{\pi}{-\frac{3}{2}}", "π/(-3/2)"),
        # 少了乘號會併成另一個數字：2e1 是 20，0x1 是十六進位的 1
        ("2*e1", "2*e1"),
        ("2*e+1", "2*e+1"),
        ("0*x1", "0*x1"),
    ],
)
def test_brackets_and_signs_that_change_the_angle_are_shown(text, shown) -> None:
    from qcs.core.expr import pretty

    assert pretty(text) == shown
    assert evaluate(shown, ANGLES) == pytest.approx(evaluate(text, ANGLES))


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (r"\frac{\pi}{4}", "π/4"),
        (r"\frac{2\pi}{3}", "2π/3"),
        (r"\frac{-\theta}{2}", "-theta/2"),
        (r"\pi-\frac{\pi}{4}", "π-π/4"),
        (r"\left(\frac{\pi}{2}\right)^2", "(π/2)^2"),
        (r"\sqrt{\frac{10}{2}}", "sqrt(10/2)"),
        # 語法樹和原式不同，數值卻相同，所以也不用括號
        (r"-\frac{3\pi}{4}", "-3π/4"),
        (r"2\frac{\pi}{4}", "2π/4"),
        (r"\frac{\pi}{2}\frac{2\theta}{3}", "π/2*2theta/3"),
        (r"2-\frac{-\pi}{4}", "2--π/4"),
        # 數字照使用者打的寫，不換成 0.001、1000.0
        (r"\frac{1e-3\pi}{.5}", "1e-3π/.5"),
        (r"\frac{\pi}{1e3}", "π/1e3"),
    ],
)
def test_brackets_that_do_not_change_the_angle_are_left_out(text, shown) -> None:
    from qcs.core.expr import pretty

    assert pretty(text) == shown
    assert evaluate(shown, ANGLES) == pytest.approx(evaluate(text, ANGLES))


@pytest.mark.parametrize(
    "text",
    [
        r"\foo",
        r"\frac{1}{",
        "pi +",
        "theta max",
        "log2(8)",
        "[1, 2][0]",
        "1 if 1 else 2",
        "True",
        "1" * 300,
        "\ud800",  # 半個字元，ast 讀不了
    ],
)
def test_text_we_cannot_read_is_shown_as_typed(text) -> None:
    from qcs.core.expr import pretty

    assert pretty(f" {text} ") == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2π/3", 2 * math.pi / 3),
        ("-3pi/4", -3 * math.pi / 4),
        ("0.5π", math.pi / 2),
        ("1e-3π", 1e-3 * math.pi),
        ("2theta", 1.0),
        ("2(theta+1)", 3.0),
        ("(1+1)π", 2 * math.pi),
        ("2sqrt(4)", 4.0),
    ],
)
def test_the_multiplication_sign_can_be_omitted_without_latex(text, expected) -> None:
    """閘上面顯示的就是「2π/3」；照著打進輸入框也要讀得懂。"""
    assert evaluate(text, {"theta": 0.5}) == pytest.approx(expected)


@pytest.mark.parametrize(
    "text",
    ["2*pi/3", "-3*pi/4", "2*theta1", "theta1*phi", "2*(theta1+pi)", "tau/2", "2*tau/3"],
)
def test_the_text_shown_on_a_gate_can_be_typed_back(text) -> None:
    from qcs.core.expr import pretty

    values = {"theta1": 0.7, "phi": 0.3}
    assert evaluate(pretty(text), values) == pytest.approx(evaluate(text, values))


# 隨機組出算式，一般寫法和 LaTeX 混用。不替使用者補括號，打成什麼樣子就是什麼樣子
PLAIN_SHAPES = ["%s+%s", "%s-%s", "%s*%s", "%s/%s", "-%s", "(%s)", "%s^2", "sqrt(%s)"]
LATEX_SHAPES = [r"\frac{%s}{%s}", r"2\frac{%s}{%s}", r"%s^\frac{%s}{2}", r"%s^{-%s}"]
FORMULAS = st.recursive(
    st.sampled_from(
        ["2", "3.", ".5", "1e-3", "0", r"\pi", r"\tau", "τ", "theta", r"\phi", "e", "e1", "x1"]
    ),
    lambda part: st.sampled_from(PLAIN_SHAPES + LATEX_SHAPES).flatmap(
        lambda shape: st.tuples(*[part] * shape.count("%s")).map(lambda parts: shape % parts)
    ),
    max_leaves=8,
)


@settings(max_examples=300, deadline=None)
@given(FORMULAS, st.sampled_from([ANGLES, {**ANGLES, "τ": 0.9}]))
def test_any_angle_shown_on_a_gate_or_saved_can_be_read_back(text, variables) -> None:
    from qcs.core.expr import for_old_versions, pretty

    def value(formula: str) -> float | None:
        try:
            return evaluate(formula, variables)
        except ExprError:  # 除以 0、負數開根號：顯示的字也要一樣算不出來
            return None

    assert value(pretty(text, variables)) == pytest.approx(value(text))
    saved = for_old_versions(text, variables)
    assert value(saved) == pytest.approx(value(text))
    assert "τ" in variables or "τ" not in saved  # v1.0.3 沒有 τ 這個常數


@settings(max_examples=200, deadline=None)
@given(
    st.lists(st.sampled_from([*r"\{}()+-*/^.,=2eπ '", "\n", r"\frac", "sqrt", "if "])).map("".join)
)
def test_random_text_can_always_be_shown(text) -> None:
    from qcs.core.expr import pretty

    pretty(text)


@pytest.mark.parametrize(
    ("text", "plain", "expected"),
    [
        ("τ", "tau", 2 * math.pi),
        ("τ/4", "tau/4", math.pi / 2),
        ("-2τ/3", "-2*tau/3", -4 * math.pi / 3),
        ("2(τ+π)", "2*(tau+pi)", 6 * math.pi),
        ("τ^2", "tau**2", 4 * math.pi**2),
        ("sqrt(τ)", "sqrt(tau)", math.sqrt(2 * math.pi)),
        (r"\frac{τ}{2}", "((tau)/(2))", math.pi),
    ],
)
def test_the_tau_symbol_is_two_pi(text, plain, expected) -> None:
    """閘上把 tau 畫成 τ，照著打進輸入框也要讀得懂。"""
    from qcs.core.expr import to_python

    assert evaluate(text) == pytest.approx(expected)
    assert evaluate_complex(text) == pytest.approx(expected)
    assert to_python(text) == plain
    assert free_names(text) == set()


@pytest.mark.parametrize("name", ["τ_1", "τ2", "Δτ", "τ\u0302"])  # 最後一個是 τ 上面加 ^
def test_longer_names_with_the_tau_symbol_are_still_parameters(name) -> None:
    assert evaluate(f"2*{name}+{name}/2", {name: 0.5}) == pytest.approx(1.25)
    assert free_names(name) == {name}


def test_a_parameter_called_the_tau_symbol_is_still_that_parameter() -> None:
    """以前存的專案可能有參數就叫 τ。τ 在那裡仍是參數，tau 才是 2π，兩個要分得出來。"""
    from qcs.core.expr import evaluate_symbolic, for_old_versions, is_linear, pretty, to_python

    variables = {"τ": 0.5, "theta": 3.0}
    assert evaluate("2τ + tau", variables) == pytest.approx(1 + 2 * math.pi)
    assert evaluate_symbolic("2τ + tau", variables) == pytest.approx(1 + 2 * math.pi)
    assert free_names("2τ + tau", variables) == {"τ"}
    assert to_python("2τ + tau", variables) == "2*τ + tau"
    assert is_linear("τ*theta") and not is_linear("τ*theta", variables)
    assert for_old_versions("τ/2", variables) == "τ/2"
    assert pretty("τ/2 - tau/4", variables) == "τ/2-tau/4"


def test_a_new_parameter_cannot_take_over_the_tau_symbol_in_use() -> None:
    """閘已經用 τ 表示 2π 時，多一個叫 τ 的參數會讓角度悄悄變成另一個數值。"""
    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("rx", (0,), ("τ/2",)))
    with pytest.raises(ValueError, match="保留"):
        model.set_variable("τ", 0.5)
    assert model.variables == {}
    assert model.param_values(model.operations[0]) == [pytest.approx(math.pi)]


@pytest.mark.parametrize("text", ["theta1a*2", r"\frac{theta1a}{0.5}"])
def test_a_digit_inside_a_name_does_not_split_the_name(text) -> None:
    assert evaluate(text, {"theta1a": 3.0}) == pytest.approx(6.0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1_000", 1000.0),
        ("1_0.5*2", 21.0),
        ("1e1_0", 1e10),
        ("0x1f", 31.0),
        ("0b11", 3.0),
        ("0o17", 15.0),
        ("0x_1f", 31.0),
        (r"\frac{1_000}{2}", 500.0),
        (r"1_0 \pi", 10 * math.pi),
        ("1_0.2_5π", 10.25 * math.pi),
    ],
)
def test_other_ways_to_write_a_number_are_not_split(text, expected) -> None:
    """這些寫法本來就能用。省略乘號的規則不能把 1_000 讀成「1 乘上參數 _000」。"""
    assert evaluate(text) == expected


@pytest.mark.parametrize(
    ("typed", "saved"),
    [
        ("2pi/3", "2*pi/3"),
        ("0.5π", "0.5*pi"),
        ("2(theta+pi)", "2*(theta+pi)"),
        (r"\frac{3.\pi}{2}", "((3.*pi)/(2))"),
        (r"\frac{2π}{3}", "((2*pi)/(3))"),
        (r"\frac{theta1a}{2}", "((theta1a)/(2))"),
        ("τ / 2", "tau / 2"),
        ("2τ/3", "2*tau/3"),
        (r"\frac{τ}{2}", "((tau)/(2))"),
        # 這些它讀得懂
        ("2*π/3", "2*π/3"),
        (r"\frac{2\pi}{3}", r"\frac{2\pi}{3}"),
        (r"\theta_1 \phi", r"\theta_1 \phi"),
        (r"\sqrt{2}/2", r"\sqrt{2}/2"),
    ],
)
def test_only_what_v1_0_3_cannot_read_is_rewritten_for_files(typed, saved) -> None:
    """v1.0.3 讀到看不懂的角度，就拒絕開啟整個專案。它讀得懂的，照使用者打的存。"""
    from qcs.core.expr import for_old_versions

    assert for_old_versions(typed) == saved


def test_matrix_elements_also_accept_digits_grouped_with_underscores() -> None:
    assert evaluate_complex("1_000i + 1_0") == 10 + 1000j


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        (r"\theta_1 \phi", "theta_1*phi"),
        (r"\theta_1 \frac{1}{2}", "theta_1*((1)/(2))"),
        (r"\theta_1\sqrt{2}", "theta_1*sqrt(2)"),
        (r"2\theta_1\left(\phi+1\right)", "2*theta_1*(phi+1)"),
        (r"\frac{theta_1 phi}{2}", "((theta_1*phi)/(2))"),
        (r"\theta_1phi", "theta_1*phi"),
        (r"\theta_1\,phi", "theta_1*phi"),
        (r"\theta_1\mathrm{phi}", "theta_1*phi"),
    ],
)
def test_latex_multiplies_a_name_that_ends_in_a_digit(text, plain) -> None:
    """這些寫法本來就能用。不拆開 theta1a 的規則，不能連這些也擋下來。"""
    from qcs.core.expr import to_plain, to_python
    from qcs.core.traced_text import TracedText

    assert to_python(text) == plain
    assert to_plain(TracedText(text)).text == plain
    assert free_names(text) <= {"theta_1", "phi"}


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        (r"\phi_\lambda", "phi_lam"),
        (r"\theta_\mathrm{max}", "theta_max"),
        (r"\frac{theta1a}{2}", "((theta1a)/(2))"),
        (r"\theta_1 x2y", "theta_1*x2y"),
        (r"1\mathrm{e}-3", "1e-3"),
        (r"2\mathrm{e}^{x}", "2*e**(x)"),
    ],
)
def test_latex_only_multiplies_where_one_symbol_ends(text, plain) -> None:
    from qcs.core.expr import to_plain, to_python
    from qcs.core.traced_text import TracedText

    assert to_python(text) == plain
    assert to_plain(TracedText(text)).text == plain


def test_a_function_we_do_not_have_is_not_mistaken_for_a_parameter() -> None:
    with pytest.raises(ExprError, match="不支援的寫法"):
        evaluate("log2(8)")


def test_names_that_look_like_part_of_a_number_can_still_be_multiplied() -> None:
    assert evaluate("2x1 + 2b1 + 0beta", {"x1": 3.0, "b1": 5.0, "beta": 7.0}) == 16.0


def test_latex_param_generates_plain_python_in_code_and_matches_circuit() -> None:
    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("rx", (0,), (r"\frac{\pi}{4}",)))
    code = generate_qiskit_code(model, Experiment(bases=("Z",), shots=8))
    assert "qc.rx(((pi)/(4)), 0)" in code
    assert "\\" not in code.split("qc = QuantumCircuit")[1].split("psi")[0]
