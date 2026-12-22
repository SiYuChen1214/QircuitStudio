"""閘 → QASM 行號對照。"""

from __future__ import annotations

import pytest

from qcs.core.io.qasm import operation_lines, to_qasm2, to_qasm3
from qcs.core.model.circuit import CircuitModel, Operation


def bell() -> CircuitModel:
    m = CircuitModel(num_qubits=2)
    m.operations = [Operation(1, "h", (0,), ()), Operation(2, "cx", (0, 1), ())]
    return m


def test_each_gate_maps_to_its_own_line_in_qasm3_and_qasm2() -> None:
    model = bell()
    for text in (to_qasm3(model), to_qasm2(model)):
        lines = text.split("\n")
        mapping = operation_lines(model, text)
        assert mapping is not None
        assert lines[mapping[1]].strip().startswith("h ")
        assert lines[mapping[2]].strip().startswith("cx ")


def test_mapping_is_dropped_when_line_count_does_not_match() -> None:
    assert operation_lines(bell(), "OPENQASM 3.0;\nqubit[2] q;\nh q[0];\n") is None


@pytest.mark.parametrize("name", ["bits", "output1", "input_a", "qubits", "include_x"])
def test_register_names_that_start_like_a_keyword_keep_the_mapping(name) -> None:
    """古典暫存器叫 bits 時，`bits[0] = measure q[0];` 是一個閘，不是 bit 的宣告。"""
    model = CircuitModel(num_qubits=1)
    model.cregs = [(name, 1)]
    model.operations = [Operation(1, "h", (0,), ()), Operation(2, "measure", (0,), (), (0,))]
    text = to_qasm3(model)
    mapping = operation_lines(model, text)
    assert mapping is not None
    assert text.split("\n")[mapping[2]] == f"{name}[0] = measure q[0];"
