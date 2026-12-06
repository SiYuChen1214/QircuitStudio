"""閘 → QASM 行號對照。"""

from __future__ import annotations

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
