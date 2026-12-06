"""第二輪外部檢查回報、經核對確實存在的問題：科學記號、條件閘的行對應、外掛模組名稱。"""

from __future__ import annotations

import math

import pytest

from qcs.core.expr import evaluate
from qcs.core.io.qasm import operation_lines, to_qasm3
from qcs.core.model.circuit import CircuitModel


# ── 算式：科學記號後面接 LaTeX 常數 ────────────────────────────
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (r"1e-3\pi", 1e-3 * math.pi),
        (r"2E5\pi", 2e5 * math.pi),
        (r"1.5e2\pi", 150 * math.pi),
        (r"2\pi", 2 * math.pi),  # 原本的隱式乘法不能壞
        (r"\frac{1}{2}\pi", math.pi / 2),
        (r"3\sqrt{2}", 3 * math.sqrt(2)),
    ],
)
def test_scientific_notation_survives_latex_implicit_multiplication(text, expected) -> None:
    assert evaluate(text) == pytest.approx(expected)


def test_a_variable_named_e_still_multiplies_after_a_number_without_digits() -> None:
    assert evaluate(r"2\theta", {"theta": 3.0}) == pytest.approx(6.0)


# ── OpenQASM 3 條件閘：一個閘佔三行，仍要能對應到行 ────────────────
def conditional_model() -> CircuitModel:
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("h", (0,)))
    model.operations.append(model.new_operation("measure", (0,), None, clbits=(0,)))
    model.operations.append(model.new_operation("x", (1,), None, condition=(0, 1)))
    model.operations.append(model.new_operation("h", (1,)))
    return model


def test_operation_lines_handle_an_if_block_in_qasm3() -> None:
    model = conditional_model()
    text = to_qasm3(model)
    assert "if (" in text
    mapping = operation_lines(model, text)
    assert mapping is not None, "有 if 區塊時行對應整個失效"
    lines = text.split("\n")
    ops = model.operations
    assert lines[mapping[ops[0].id]].startswith("h q[0]")
    assert "measure" in lines[mapping[ops[1].id]]
    assert lines[mapping[ops[2].id]].startswith("if (")  # 條件閘高亮 if 那一行
    assert lines[mapping[ops[3].id]].startswith("h q[1]")  # 條件閘後面的閘沒有錯位
