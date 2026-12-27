"""OpenQASM 往返、Qiskit → 模型轉換、專案檔與格式升級。"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, replace
from itertools import combinations, permutations, zip_longest
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from qiskit import QuantumCircuit
from qiskit.quantum_info import Operator

from qcs.core.convert import to_qiskit
from qcs.core.convert.from_qiskit import angle_to_expression, from_qiskit
from qcs.core.expr import ExprError, validate_variable_name
from qcs.core.gates import GATES
from qcs.core.io.migrations import CURRENT_VERSION, FormatError, migrate
from qcs.core.io.project import Project, from_dict, load_project, save_project, to_dict
from qcs.core.io.qasm import (
    QasmError,
    from_qasm,
    qasm_version,
    renamed_parameters,
    renamed_registers,
    to_qasm2,
    to_qasm3,
)
from qcs.core.model import CircuitModel
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.core.physics.hamiltonian import HamiltonianSpec, spec_from_dict

DATA = Path(__file__).resolve().parents[1] / "data" / "projects"
PARAM_VALUES = ("0.7", "-0.4", "1.3")
UNITARY = [s for s in GATES if s.category != "measure"]  # 測量、重置、隔板另有測試


def model_with_every_gate() -> CircuitModel:
    n = 5
    model = CircuitModel(num_qubits=n)
    for spec in UNITARY:
        qubits = tuple(reversed(range(spec.num_qubits)))
        params = PARAM_VALUES[: spec.num_params]
        model.operations.append(model.new_operation(spec.id, qubits, params))
    return model


def assert_same_operator(a: CircuitModel, b: CircuitModel) -> None:
    assert a.num_qubits == b.num_qubits
    assert np.allclose(Operator(to_qiskit(a)).data, Operator(to_qiskit(b)).data, atol=1e-9)


# ── 角度寫法 ─────────────────────────────────────────
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.0, "0"),
        (math.pi, "pi"),
        (-math.pi, "-pi"),
        (math.pi / 2, "pi/2"),
        (math.pi / 4, "pi/4"),
        (3 * math.pi / 4, "3*pi/4"),
        (-2 * math.pi / 3, "-2*pi/3"),
        (2 * math.pi, "2*pi"),
        (0.7, "0.7"),
        (1.2345678901234567, "1.2345678901234567"),
    ],
)
def test_angle_to_expression(value, expected) -> None:
    assert angle_to_expression(value) == expected


@given(st.floats(min_value=-20, max_value=20, allow_nan=False))
def test_angle_expression_roundtrips_numerically(value) -> None:
    from qcs.core.expr import evaluate

    assert evaluate(angle_to_expression(value)) == pytest.approx(value, abs=1e-11)


# ── QASM 往返：每一種閘 ──────────────────────────────
@pytest.mark.parametrize("version", [2, 3])
def test_every_gate_survives_a_qasm_roundtrip(version) -> None:
    model = model_with_every_gate()
    text = to_qasm2(model) if version == 2 else to_qasm3(model)
    result = from_qasm(text)
    assert_same_operator(model, result.model)
    assert not result.warnings


@pytest.mark.parametrize("spec", UNITARY, ids=lambda s: s.id)
@pytest.mark.parametrize("version", [2, 3])
def test_each_gate_alone_roundtrips(spec, version) -> None:
    n = spec.num_qubits + 1
    model = CircuitModel(num_qubits=n)
    qubits = tuple(reversed(range(spec.num_qubits)))
    model.operations.append(model.new_operation(spec.id, qubits, PARAM_VALUES[: spec.num_params]))
    text = to_qasm2(model) if version == 2 else to_qasm3(model)
    back = from_qasm(text).model
    assert len(back.operations) == 1, f"{spec.id} 往返後閘的個數變了"
    got = back.operations[0]
    if spec.id == "id" and version == 3:  # Qiskit 的 QASM 3 輸出把 I 寫成 U(0,0,0)，數學上相同
        assert got.gate == "u" and all(float(p) == 0 for p in got.params)
    elif spec.id == "mcx":  # 只有 2 個控制位元的 MCX 就是 CCX，Qiskit 會直接叫它 ccx
        assert got.gate in ("mcx", "ccx")
    else:
        assert got.gate == spec.id
    assert_same_operator(model, back)


# ── QASM 往返：c3x 和 4 個位元的 mcx 在同一個電路 ────
# 兩者在 Qiskit 都叫 mcx，卻是不同的類別，匯出器會把其中一個改名，本程式就讀不回來。
# 每個閘的目標都是另外兩個的控制，先後對調 Operator 就不同。
C3X = ("c3x", (3, 1, 0, 2))
MCX4 = ("mcx", (0, 2, 3, 1))
MCX5 = ("mcx", (4, 0, 2, 1, 3))


def model_of(gates, conditions=()) -> CircuitModel:
    model = CircuitModel(num_qubits=5)
    for (gate, qubits), condition in zip_longest(gates, conditions):
        model.operations.append(model.new_operation(gate, qubits, condition=condition))
    return model


def read_back(model: CircuitModel, export) -> CircuitModel:
    """匯出再讀回來。順便確認每次匯出的文字相同，使用者的電路也沒有被改到。"""
    before = model.snapshot()
    text = export(model)
    assert export(model) == text
    # 兩次匯出的記憶體位址可能剛好一樣，只比文字不一定抓得到
    assert not re.search(r"mcx\w*_\d{6,}", text)
    assert model.snapshot() == before
    return from_qasm(text).model


def executed(model: CircuitModel, c0: int) -> CircuitModel:
    """古典位元 c0 是這個值時會執行的閘。Operator 不收條件區塊，所以兩種值分開比對。"""
    return model_of(
        [(o.gate, o.qubits) for o in model.operations if o.condition in (None, (0, c0))]
    )


@pytest.mark.parametrize("export", [to_qasm2, to_qasm3])
@pytest.mark.parametrize(
    "gates",
    [*permutations((C3X, MCX4)), *permutations((C3X, MCX4, MCX5))],
    ids=lambda gates: "-".join(f"{gate}{len(qubits)}" for gate, qubits in gates),
)
def test_c3x_and_four_qubit_mcx_in_one_circuit_can_be_read_back(gates, export) -> None:
    model = model_of(gates)
    back = read_back(model, export)
    assert [(o.gate, o.qubits) for o in back.operations] == [
        ("c3x" if len(qubits) == 4 else "mcx", qubits) for _, qubits in gates
    ]
    assert_same_operator(model, back)


@pytest.mark.parametrize("conditions", [((0, 1), None), (None, (0, 1)), ((0, 1), (0, 0))])
@pytest.mark.parametrize("gates", [(C3X, MCX4), (MCX4, C3X)], ids=["c3x-mcx", "mcx-c3x"])
def test_conditional_c3x_and_four_qubit_mcx_can_be_read_back(gates, conditions) -> None:
    model = model_of(gates, conditions)
    back = read_back(model, to_qasm3)
    assert tuple(o.condition for o in back.operations) == conditions
    for c0 in (0, 1):
        assert_same_operator(executed(model, c0), executed(back, c0))
    with pytest.raises(QasmError, match="OpenQASM 2"):  # 單一位元的條件，OpenQASM 2 本來就寫不出來
        to_qasm2(model)


@pytest.mark.parametrize("export", [to_qasm2, to_qasm3])
def test_mcx_without_a_c3x_keeps_its_names(export) -> None:
    """沒有 c3x 就沒有衝突，不必換閘：只有一種大小時叫 mcx，大小不同才帶位元數。"""
    for gates, names in (
        ([MCX4], ["mcx"]),
        ([MCX5], ["mcx"]),
        ([MCX4, MCX5], ["mcx_4", "mcx_5"]),
    ):
        assert re.findall(r"^gate (\w+)", export(model_of(gates)), flags=re.M) == names


# ── 隨機電路：模型 → Qiskit → 模型 → Qiskit，Operator 相等 ──
GATE_POOL = [s for s in UNITARY if s.id != "mcx"]  # mcx 另有測試


@settings(max_examples=200, deadline=None)
@given(st.data())
def test_random_circuits_roundtrip_through_qiskit_unchanged(data) -> None:
    n = data.draw(st.integers(4, 5))
    model = CircuitModel(num_qubits=n)
    for _ in range(data.draw(st.integers(1, 10))):
        spec = data.draw(st.sampled_from(GATE_POOL))
        qubits = tuple(data.draw(st.permutations(range(n)))[: spec.num_qubits])
        params = tuple(
            repr(data.draw(st.floats(-7, 7, allow_nan=False))) for _ in range(spec.num_params)
        )
        model.operations.append(model.new_operation(spec.id, qubits, params))
    back = from_qiskit(to_qiskit(model)).model
    assert [(o.gate, o.qubits) for o in back.operations] == [
        (o.gate, o.qubits) for o in model.operations
    ]
    assert_same_operator(model, back)


# ── 匯入的細節與錯誤 ─────────────────────────────────
def test_measure_and_barrier_are_kept_as_components() -> None:
    text = (
        'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\ncreg c[2];\n'
        "h q[0];\nbarrier q;\ncx q[0],q[1];\nmeasure q -> c;\n"
    )
    result = from_qasm(text)
    assert [o.gate for o in result.model.operations] == [
        "h", "barrier", "cx", "measure", "measure",
    ]  # fmt: skip
    assert result.model.operations[3].clbits == (0,)
    assert result.model.operations[4].clbits == (1,)
    assert not result.warnings


def test_legacy_u_gates_map_to_u_and_p() -> None:
    text = (
        'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\n'
        "u1(0.5) q[0];\nu2(0.1,0.2) q[0];\nu3(0.3,0.4,0.5) q[0];\n"
    )
    model = from_qasm(text).model
    assert [o.gate for o in model.operations] == ["p", "u", "u"]
    native = (
        QuantumCircuit.from_qasm_str(text) if hasattr(QuantumCircuit, "from_qasm_str") else None
    )
    from qiskit import qasm2

    native = qasm2.loads(text)
    assert np.allclose(Operator(to_qiskit(model)).data, Operator(native).data, atol=1e-12)


def test_unsupported_gate_is_reported_by_name_not_silently_dropped() -> None:
    text = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\nh q[0];\nrccx q[0],q[1],q[2];\n'
    with pytest.raises(QasmError, match="rccx"):
        from_qasm(text)


@pytest.mark.parametrize(
    "text",
    [
        'OPENQASM 2.0;\ninclude "qelib1.inc";\ngate iswap a,b { h a; }\n'
        "qreg q[2];\niswap q[0],q[1];\n",
        'OPENQASM 2.0;\ninclude "qelib1.inc";\ngate ryy(t) a,b { rx(t) a; }\n'
        "qreg q[2];\nryy(0.3) q[0],q[1];\n",
        'OPENQASM 3.0;\ninclude "stdgates.inc";\ngate iswap a,b { h a; }\n'
        "qubit[2] q;\niswap q[0],q[1];\n",
        'OPENQASM 3.0;\ninclude "stdgates.inc";\ninput float amount;\n'
        "gate ryy(w) a,b { rx(w) a; }\nqubit[2] q;\nryy(amount) q[0],q[1];\n",
    ],
)
def test_a_gate_defined_in_the_file_is_not_swapped_for_a_builtin_with_the_same_name(text) -> None:
    """同名不同內容：照名稱換成內建的閘，電路的物理會默默變掉。"""
    with pytest.raises(QasmError, match="自己定義"):
        from_qasm(text)


def test_a_file_definition_equal_to_the_builtin_gate_is_accepted() -> None:
    text = (
        'OPENQASM 2.0;\ninclude "qelib1.inc";\n'
        "gate iswap a,b { s a; s b; h a; cx a,b; cx b,a; h b; }\n"
        "qreg q[2];\niswap q[0],q[1];\n"
    )
    assert [o.gate for o in from_qasm(text).model.operations] == ["iswap"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("h q[0];", "檔頭"),
        ("OPENQASM 4.0;", "不支援"),
        ("OPENQASM 2.0;\nqreg q[1];\nnonsense q[0];", "讀不懂"),
        ("OPENQASM 3.0;\nqubit[1] q;\nh q[5];", "讀不懂"),
        ("", "檔頭"),
    ],
)
def test_bad_qasm_gives_friendly_errors(text, message) -> None:
    with pytest.raises(QasmError, match=message):
        from_qasm(text)


def test_version_detection_ignores_comments() -> None:
    assert qasm_version("// hello\nOPENQASM 3.0;") == 3
    assert qasm_version("/* x */ OPENQASM 2.0;") == 2


def test_free_parameter_becomes_a_named_parameter_with_a_warning() -> None:
    from qiskit.circuit import Parameter

    qc = QuantumCircuit(1)
    qc.rx(Parameter("t") * 2, 0)
    result = from_qiskit(qc)
    assert result.model.operations[0].params == ("2*t",)
    assert result.model.variables == {"t": 0.0}
    assert "t" in result.warnings[0]


def test_named_parameters_become_input_in_qasm3_and_come_back_as_names() -> None:
    model = CircuitModel(num_qubits=1)
    model.set_variable("theta", 0.5)
    model.operations.append(model.new_operation("rz", (0,), ("theta*2",)))
    text = to_qasm3(model)
    assert "input float[64] theta;" in text and "rz(2*theta)" in text
    back = from_qasm(text).model
    assert back.operations[0].params == ("2*theta",)
    assert "theta" in back.variables


def model_with_parameters(values: dict[str, float]) -> CircuitModel:
    """每個參數用在 q0 的 RX，以及 q1 控制 q0 的 CRZ。兩個閘不能對調，參數弄混或位元反過來，Operator 就不同。"""
    model = CircuitModel(num_qubits=2)
    for name, value in values.items():
        model.set_variable(name, value)
        model.operations.append(model.new_operation("rx", (0,), (f"{name}/2",)))
        model.operations.append(model.new_operation("crz", (1, 0), (f"pi/3-{name}",)))
    return model


def angles(model: CircuitModel) -> list[float]:
    return [value for op in model.operations for value in model.param_values(op)]


@pytest.mark.parametrize(
    "names", [["角度"], ["角度", "相位"], ["é", "ħ"], ["θ角", "角1_", "𠮷〇"]], ids="-".join
)
def test_parameter_names_in_any_script_survive_a_qasm3_roundtrip(names) -> None:
    """Qiskit 只寫英文和希臘字母，其他字母逐字換成底線：以前角度、相位變成 ___、____0，讀不回來。"""
    from qiskit import qasm3

    values = {name: 0.7 + 0.4 * k for k, name in enumerate(names)}
    native = QuantumCircuit(2)
    for value in values.values():
        native.rx(value / 2, 0)
        native.crz(math.pi / 3 - value, 1, 0)
    model = model_with_parameters(values)
    text = to_qasm3(model)

    back = from_qasm(text).model  # 沒有對照表，和在別的專案匯入一樣
    assert set(back.variables) == set(names)
    back.variables.update(values)  # QASM 不帶數值
    assert angles(back) == pytest.approx(angles(model), abs=1e-12)
    assert np.allclose(Operator(to_qiskit(back)).data, Operator(native).data, atol=1e-10)

    loaded = qasm3.loads(text)  # 原生 Qiskit 讀到的也是原名
    assert {p.name for p in loaded.parameters} == set(names)
    loaded = loaded.assign_parameters(values)
    assert np.allclose(Operator(loaded).data, Operator(native).data, atol=1e-10)


def can_name_a_parameter(text: str) -> bool:
    try:
        validate_variable_name(text)
    except ExprError:
        return False
    return True


# t、h 是保留的名稱，會寫成 t_0，和真的叫 t_0 的參數互相讓位；\u0663 是阿拉伯文的 3，QASM 3 的名稱不能用
PARAMETER_NAMES = st.text("th_01角\u0663", min_size=1, max_size=4).filter(can_name_a_parameter)


@settings(max_examples=150, deadline=None)
@given(st.lists(PARAMETER_NAMES, min_size=1, max_size=4, unique=True))
def test_renamed_parameters_finds_every_original_name(names) -> None:
    model = model_with_parameters({name: 0.3 + 0.4 * k for k, name in enumerate(names)})
    back = from_qasm(to_qasm3(model), renamed_parameters(model)).model
    assert set(back.variables) == set(names)
    back.variables.update(model.variables)
    assert angles(back) == pytest.approx(angles(model), abs=1e-12)


@pytest.mark.parametrize("name", ["switch", "true", "iswap", "rzz"])
def test_a_parameter_named_like_a_keyword_or_a_gate_matches_qiskit_after_qasm3(name) -> None:
    """參數和電路用到的閘同名時，Qiskit 改的是閘的名稱（iswap_0），本程式就認不出是哪個閘。"""
    from qiskit import qasm3

    native = QuantumCircuit(2)
    native.rx(0.7 / 2, 0)
    native.crz(math.pi / 3 - 0.7, 1, 0)
    native.iswap(1, 0)
    native.rzz(0.7, 0, 1)
    native.rx(0.7, 1)
    model = model_with_parameters({name: 0.7})
    model.operations.append(model.new_operation("iswap", (1, 0)))
    model.operations.append(model.new_operation("rzz", (0, 1), (name,)))
    model.operations.append(model.new_operation("rx", (1,), (name,)))
    text = to_qasm3(model)

    back = from_qasm(text, renamed_parameters(model)).model
    assert back.variables == {name: 0.0}  # QASM 不帶數值
    back.variables[name] = 0.7
    assert angles(back) == pytest.approx(angles(model), abs=1e-12)
    assert np.allclose(Operator(to_qiskit(back)).data, Operator(native).data, atol=1e-10)

    loaded = qasm3.loads(text).assign_parameters([0.7])  # 匯出的檔案，原生 Qiskit 也要讀得懂
    assert np.allclose(Operator(loaded).data, Operator(native).data, atol=1e-10)


@pytest.mark.parametrize("name", ["ｔａｕ", "ｔｈｅｔａ"])
def test_a_fullwidth_parameter_name_in_qasm_is_refused_with_the_reason(name) -> None:
    """以前 ｔａｕ 讀得進來，參數的值是 0，用到它的角度卻照常數 tau 計算。"""
    text = f'OPENQASM 3.0;\ninclude "stdgates.inc";\ninput float[64] {name};\nqubit[1] q;\n'
    with pytest.raises(QasmError, match=f"「{name}」.*半形字母"):
        from_qasm(text + f"rx({name}/2) q[0];\n")


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        # 匯入時 theta 先設為 0
        ("input float[64] theta;\nqubit[1] q;\nrx(pi/theta) q[0];\n", "不能除以 0"),
        ("bit[65] c;\nqubit[1] q;\nc[64] = measure q[0];\n", "古典位元編號超出範圍"),
    ],
)
def test_what_the_circuit_model_refuses_is_reported_as_a_qasm_error(body, reason) -> None:
    """介面只接 QasmError：漏出別的例外，「程式碼」面板就不會顯示原因。"""
    with pytest.raises(QasmError, match=reason):
        from_qasm('OPENQASM 3.0;\ninclude "stdgates.inc";\n' + body)


# ── QASM 往返：暫存器的名稱 ──────────────────────────
EXPORTS = {2: to_qasm2, 3: to_qasm3}


def model_with_registers(first: str, second: str, classical: str) -> CircuitModel:
    """first 有 q0、q1，second 有 q2。三個位元怎麼對調，Operator 都不同。"""
    model = CircuitModel(num_qubits=3)
    model.qregs = [(first, 2), (second, 1)]
    model.cregs = [(classical, 2)]
    for gate, qubits, params in (
        ("h", (0,), ()),
        ("crz", (2, 0), ("0.7",)),
        ("iswap", (1, 2), ()),
        ("rx", (1,), ("-0.4",)),
    ):
        model.operations.append(model.new_operation(gate, qubits, params))
    return model


def same_registers_in_qiskit() -> Operator:
    native = QuantumCircuit(3)
    native.h(0)
    native.crz(0.7, 2, 0)
    native.iswap(1, 2)
    native.rx(-0.4, 1)
    return Operator(native)


def layout(model: CircuitModel) -> tuple:
    operations = [(o.gate, o.qubits, o.clbits, o.condition) for o in model.operations]
    return model.qregs, model.cregs, operations


def reread(model: CircuitModel, version: int = 3) -> CircuitModel:
    text = EXPORTS[version](model)
    return from_qasm(text, renamed_parameters(model), renamed_registers(model, version)).model


@pytest.mark.parametrize("version", [2, 3])
@pytest.mark.parametrize(
    "names",
    [
        ("Data", "esc_Data", "_a"),  # 讀 QASM 3 時會加上 esc_，兩個就變成同名
        ("esc_data", "reg_Data", "Data"),  # 真的這樣取名的不能被改掉
        ("t", "h", "t_0"),  # 閘的名稱：t 寫成 t_0，真的叫 t_0 的要再讓開
        ("true", "im", "true_0"),
        ("false", "nop", "void"),
        ("readonly", "sin", "ln"),
        ("iswap", "iswap_0", "crz"),
        ("c", "q", "c"),  # 量子暫存器先改名成 c，之後才加測量：預設的古典暫存器也叫 c
    ],
    ids="-".join,
)
def test_register_names_survive_a_qasm_roundtrip(names, version) -> None:
    model = model_with_registers(*names)
    back = reread(model, version)
    assert layout(back) == layout(model)
    assert np.allclose(Operator(to_qiskit(back)).data, same_registers_in_qiskit().data, atol=1e-10)


@pytest.mark.parametrize(
    ("name", "version"),
    [("true", 3), ("im", 3), ("t", 3), ("t", 2), ("sin", 2), ("iswap", 2)],
)
def test_a_register_name_qasm_cannot_use_is_numbered_in_the_file(name, version) -> None:
    """關鍵字、函式和閘的名稱不能拿來宣告。寫法和 Qiskit 一樣是加上編號，原生 Qiskit 也讀得懂。"""
    from qiskit import qasm2, qasm3

    text = EXPORTS[version](model_with_registers(name, "work", "out"))
    if version == 2:
        native = qasm2.loads(text, custom_instructions=qasm2.LEGACY_CUSTOM_INSTRUCTIONS)
    else:
        native = qasm3.loads(text)
    assert [r.name for r in (*native.qregs, *native.cregs)] == [f"{name}_0", "work", "out"]
    assert np.allclose(Operator(native).data, same_registers_in_qiskit().data, atol=1e-10)


@pytest.mark.parametrize("names", [("Data", "esc_Data", "_a"), ("t", "h", "t_0"), ("a", "b", "c")])
def test_register_names_qasm3_can_use_are_written_exactly_as_qiskit_does(names) -> None:
    from qiskit import qasm3

    model = model_with_registers(*names)
    assert to_qasm3(model) == qasm3.dumps(to_qiskit(model, named_cregs=True))


def test_measurements_and_conditions_follow_the_renamed_registers() -> None:
    model = CircuitModel(num_qubits=3)
    model.qregs = [("Data", 2), ("true", 1)]
    model.cregs = [("_out", 1), ("false", 2)]
    for gate, qubits, extra in (
        ("h", (1,), {}),
        ("measure", (1,), {"clbits": (2,)}),
        ("x", (2,), {"condition": (2, 0)}),
        ("barrier", (0, 2), {}),
        ("measure", (2,), {"clbits": (0,)}),
        ("reset", (0,), {}),
    ):
        model.operations.append(model.new_operation(gate, qubits, **extra))
    assert layout(reread(model)) == layout(model)


def test_register_names_in_a_file_are_read_as_written() -> None:
    """別的程式寫的檔案。閘的定義裡也有叫 Data 的位元，和暫存器無關。"""
    text = (
        'OPENQASM 3.0;\ninclude "stdgates.inc";\n'
        "gate iswap Data, b { s Data; s b; h Data; cx Data, b; cx b, Data; h b; }\n"
        "qubit[2] Data;\nqreg esc_Data[1];\nqubit[1] 資料;\nbit[2] _out;\n"
        "iswap Data[1], esc_Data[0];\ncx 資料[0], Data[0];\n"
        "_out = measure Data;\nif (_out[1]) { x 資料[0]; }\n"
    )
    model = from_qasm(text).model
    assert layout(model) == (
        [("Data", 2), ("esc_Data", 1), ("資料", 1)],
        [("_out", 2)],
        [
            ("iswap", (1, 2), (), None),
            ("cx", (3, 0), (), None),
            ("measure", (0,), (0,), None),
            ("measure", (1,), (1,), None),
            ("x", (3,), (), (1, 1)),
        ],
    )
    assert layout(reread(model)) == layout(model)


def test_an_error_about_a_register_shows_the_name_and_line_in_the_file() -> None:
    text = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[1] Data;\nData Data[0];\n'
    with pytest.raises(QasmError, match="4,0: 'Data'"):
        from_qasm(text)


def test_a_register_is_not_renamed_to_one_the_file_already_has() -> None:
    """匯出後使用者又在文字裡加了一個叫 q 的：兩個都叫 q 的話，電路就轉不成 Qiskit。"""
    text = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q_0;\nqubit[1] q;\nh q[0];\n'
    model = from_qasm(text, register_names={"q_0": "q"}).model
    assert model.qregs == [("q_0", 2), ("q", 1)]


def test_no_word_the_qasm3_grammar_reserves_is_written_as_a_name() -> None:
    """Qiskit 避開的關鍵字不完整，缺的由本程式補上。套件更新後文法多了關鍵字，這裡會失敗。"""
    from openqasm3._antlr.qasm3Lexer import qasm3Lexer

    words = {word.strip("'") for word in qasm3Lexer.literalNames} | {"true", "false", "pragma"}
    names = sorted(filter(can_name_a_parameter, words))
    assert len(names) > 40
    for k in range(0, len(names), 20):  # 最多 30 個量子位元
        some = names[k : k + 20]
        model = model_with_parameters(dict.fromkeys(some, 0.3))
        model.num_qubits = len(some)
        model.qregs = [(name, 1) for name in some]
        back = reread(model)
        assert back.qregs == model.qregs and set(back.variables) == set(some)


def test_exporting_does_not_parse_the_text(monkeypatch) -> None:
    """每次改電路，程式碼面板都會重新匯出。解析 300 個閘的文字要半秒，介面會跟著卡住。"""
    import openqasm3

    parsed = []
    for module in (openqasm3, openqasm3.parser):
        monkeypatch.setattr(module, "parse", lambda text: parsed.append(text))
    model = model_with_registers("Data", "true", "t")
    model.set_variable("switch", 0.7)
    model.operations.append(model.new_operation("rx", (0,), ("switch",)))
    for export in EXPORTS.values():
        export(model)
    assert parsed == []


# 會被改名的名稱，以及改名之後剛好撞上的名稱
NAMES = ["Data", "esc_Data", "reg_Data", "_a", "t", "t_0", "h", "switch", "true", "true_0"]
NAMES += ["iswap", "iswap_0", "q", "q_0", "c"]


@settings(max_examples=150, deadline=None)
@given(
    st.sampled_from([2, 3]),
    st.lists(st.sampled_from(NAMES), min_size=3, max_size=3, unique=True),
    st.lists(st.sampled_from(NAMES), max_size=3, unique=True),  # 參數可以和暫存器同名
)
def test_any_mix_of_names_survives_a_qasm_roundtrip(version, registers, parameters) -> None:
    model = model_with_registers(*registers)
    for k, name in enumerate(parameters):
        model.set_variable(name, 0.3 + 0.4 * k)
        model.operations.append(model.new_operation("ry", (k,), (f"pi/3-{name}",)))
    back = reread(model, version)
    assert layout(back) == layout(model)
    assert set(back.variables) == (set(parameters) if version == 3 else set())
    back.variables.update(model.variables)
    assert angles(back) == pytest.approx(angles(model), abs=1e-12)


def test_qasm2_has_no_symbols_so_names_become_numbers() -> None:
    model = CircuitModel(num_qubits=1)
    model.set_variable("theta", 0.5)
    model.operations.append(model.new_operation("rz", (0,), ("theta*2",)))
    back = from_qasm(to_qasm2(model)).model
    assert back.operations[0].params == ("1.0",)
    assert back.variables == {}


def test_nonlinear_expressions_are_exported_as_numbers_in_qasm3() -> None:
    model = CircuitModel(num_qubits=1)
    model.set_variable("theta", 0.5)
    model.operations.append(model.new_operation("rx", (0,), ("sin(theta)",)))
    model.operations.append(model.new_operation("ry", (0,), ("theta**2",)))
    model.operations.append(model.new_operation("rz", (0,), ("theta/3",)))
    text = to_qasm3(model)
    assert "sin(" not in text and "**" not in text  # Qiskit 讀不回來的寫法不輸出
    assert any(
        line.startswith("rz(") and "theta" in line for line in text.splitlines()
    )  # 線性的保留符號
    back = from_qasm(text).model
    back.variables["theta"] = 0.5  # QASM 不帶數值；設回原本的值，Operator 就要相等
    assert_same_operator(model, back)


# ── 全域相位 ─────────────────────────────────────────
def phase_qasm(statements: str) -> str:
    return (
        f'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q;\n{statements}\n'
        "h q[0];\ncx q[0], q[1];\n"
    )


@pytest.mark.parametrize(
    "statements",
    [
        "gphase(0.3);",
        "input float[64] theta; gphase(theta);",
        "input float[64] theta; gphase(theta/2);",
    ],
)
def test_global_phase_is_ignored_with_a_reminder(statements) -> None:
    """只出現在全域相位裡的參數不列出：相位忽略之後，電路裡就沒有地方用到它。"""
    from qiskit import qasm3

    text = phase_qasm(statements)
    result = from_qasm(text)
    assert [(o.gate, o.qubits) for o in result.model.operations] == [("h", (0,)), ("cx", (0, 1))]
    assert result.model.variables == {}
    assert len(result.warnings) == 1 and "全域相位" in result.warnings[0]
    native = qasm3.loads(text)
    native = native.assign_parameters(dict.fromkeys(native.parameters, 0.7))
    assert Operator(to_qiskit(result.model)).equiv(Operator(native))


def test_a_parameter_used_by_both_a_gate_and_the_global_phase_is_listed() -> None:
    result = from_qasm(phase_qasm("input float[64] theta; gphase(theta/2); rx(theta) q[1];"))
    assert [o.gate for o in result.model.operations] == ["rx", "h", "cx"]
    assert result.model.operations[0].params == ("theta",)
    assert result.model.variables == {"theta": 0.0}
    parameter, phase = result.warnings
    assert "theta" in parameter and "全域相位" in phase


@pytest.mark.parametrize("statements", ["gphase(0);", "input float[64] theta;"])
def test_no_reminder_without_a_global_phase(statements) -> None:
    """宣告了卻沒用到的 input，Qiskit 會以 theta - theta 記在全域相位裡：有參數，但相位是 0。"""
    result = from_qasm(phase_qasm(statements))
    assert result.warnings == [] and result.model.variables == {}


def conditional_qasm(block: str, outside: str = "") -> str:
    """block 寫在 if 裡，outside 寫在最外層。位元編號都不同，閘或條件接錯才看得出來。"""
    return (
        f'OPENQASM 3.0;\ninclude "stdgates.inc";\nbit[3] c;\nqubit[2] q;\n{outside}\n'
        f"c[2] = measure q[0];\nif (c[2]) {{ {block} }}\n"
    )


@pytest.mark.parametrize(
    ("block", "outside", "gate"),
    [
        ("gphase(0.3); x q[1];", "", "x"),
        ("gphase(theta); x q[1];", "input float[64] theta;", "x"),
        ("gphase(0.3); reset q[1];", "", "reset"),
    ],
)
def test_global_phase_inside_a_condition_is_ignored_with_a_reminder(block, outside, gate) -> None:
    """Qiskit 把 if 裡的相位記在那個區塊自己的電路上，只看最外層會漏掉。"""
    result = from_qasm(conditional_qasm(block, outside))
    assert [(o.gate, o.qubits, o.condition) for o in result.model.operations] == [
        ("measure", (0,), None),
        (gate, (1,), (2, 1)),
    ]
    assert result.model.variables == {}
    assert len(result.warnings) == 1 and "全域相位" in result.warnings[0]


def test_global_phases_outside_and_inside_conditions_share_one_reminder() -> None:
    """最外層和前兩個 if 都有相位。最後一個 if 沒有相位，也不能蓋掉前面的。"""
    text = conditional_qasm("gphase(0.3); x q[1];", outside="gphase(0.2);")
    text += "if (c[2]) { gphase(0.4); x q[1]; }\nif (c[2]) { x q[1]; }\n"
    result = from_qasm(text)
    assert len(result.warnings) == 1 and "全域相位" in result.warnings[0]


@pytest.mark.parametrize(
    ("block", "outside"),
    [
        ("x q[1];", ""),
        ("gphase(0); x q[1];", ""),
        ("gphase(theta - theta); x q[1];", "input float[64] theta;"),  # 有參數，但相位是 0
    ],
)
def test_no_reminder_without_a_global_phase_inside_a_condition(block, outside) -> None:
    result = from_qasm(conditional_qasm(block, outside))
    assert result.warnings == [] and result.model.variables == {}


# ── 專案檔 ───────────────────────────────────────────
def test_project_roundtrip_keeps_everything(tmp_path) -> None:
    model = CircuitModel(num_qubits=3)
    model.set_variable("theta", 0.75)
    model.operations.append(model.new_operation("h", (0,)))
    model.operations.append(model.new_operation("crx", (0, 2), (r"\frac{\pi}{3}",)))
    model.operations.append(model.new_operation("ry", (1,), ("theta*2",)))
    exp = Experiment(bases=("X",), shots=1234, seed=7, noise=NoiseProfile(False, 0.1, 0.2, 0.3))
    path = tmp_path / "圖 1.qcs"
    save_project(path, Project(model, exp), app_version="test")
    loaded = load_project(path)
    assert loaded.model.snapshot() == model.snapshot()
    assert loaded.experiment == exp
    assert not list(tmp_path.glob("*.tmp"))  # 暫存檔不能留下來
    assert json.loads(path.read_text(encoding="utf-8"))["format_version"] == 8


def test_save_overwrites_atomically_and_keeps_old_file_if_write_fails(
    tmp_path, monkeypatch
) -> None:
    path = tmp_path / "a.qcs"
    model = CircuitModel(num_qubits=1)
    save_project(path, Project(model, Experiment()))
    before = path.read_text(encoding="utf-8")
    model.operations.append(model.new_operation("x", (0,)))

    def boom(*_a, **_k):
        raise OSError("磁碟已滿")

    monkeypatch.setattr("qcs.core.io.project.os.replace", boom)
    with pytest.raises(OSError):
        save_project(path, Project(model, Experiment()))
    assert path.read_text(encoding="utf-8") == before  # 舊檔完好


def project_with(spec: HamiltonianSpec) -> Project:
    return Project(CircuitModel(num_qubits=2), Experiment(), hamiltonian=spec)


LARGE_MODELS = [
    HamiltonianSpec("transverse", 17, J=0.3, h=1.7, periodic=True),
    HamiltonianSpec("cluster", 40, J=0.5, h=0.25, g=-2.0),
    HamiltonianSpec("longitudinal", 256, J=1.5, h=0.7, g=0.1),
    HamiltonianSpec("custom", 40, expression="-Z_0 Z_1 - 0.5 X_2"),
    HamiltonianSpec("custom", 20, expression="-Z_0 Z_1 - 0.5 X_19"),
    HamiltonianSpec("custom", 17, expression="X" + "I" * 16),
]


@pytest.mark.parametrize("spec", LARGE_MODELS, ids=lambda s: f"{s.kind}-{s.qubits}")
def test_model_above_16_qubits_survives_save_and_open(tmp_path, spec) -> None:
    path = tmp_path / "large.qcs"
    save_project(path, project_with(spec))
    assert load_project(path).hamiltonian == spec


@pytest.mark.parametrize("spec", LARGE_MODELS, ids=lambda s: f"{s.kind}-{s.qubits}")
def test_older_versions_ask_for_an_update_instead_of_using_a_smaller_model(spec) -> None:
    data = to_dict(project_with(spec))
    assert data["format_version"] == 9
    assert data["hamiltonian"] == asdict(spec) and "hamiltonian_full" not in data
    with pytest.raises(FormatError, match="請更新"):
        migrate(data, current=8)


@pytest.mark.parametrize("spec", LARGE_MODELS, ids=lambda s: f"{s.kind}-{s.qubits}")
def test_version_8_reads_the_full_model_with_or_without_a_16_qubit_copy(spec) -> None:
    """曾用第 8 版儲存的大型模型，另存時不能只剩早期程式讀得到的部分。"""
    data = to_dict(project_with(spec))
    data["format_version"] = 8
    data["hamiltonian_full"] = data.pop("hamiltonian")
    reduced = asdict(replace(spec, qubits=16))
    try:
        spec_from_dict(reduced)
    except ValueError:
        assert spec.kind == "custom"
    else:
        data["hamiltonian"] = reduced
    project = from_dict(data)
    assert project.hamiltonian == spec
    assert to_dict(project) == to_dict(project_with(spec))
    assert data["hamiltonian_full"] == asdict(spec)


def test_model_up_to_16_qubits_is_stored_as_before() -> None:
    spec = HamiltonianSpec("transverse", 16, J=0.3)
    data = to_dict(project_with(spec))
    assert data["hamiltonian"] == asdict(spec)
    assert set(data) == {
        "format_version", "app", "app_version", "circuit", "experiment", "hamiltonian",
    }  # fmt: skip


ALL_PAIRS = " + ".join(f"0.5 X_{i} X_{j}" for i, j in combinations(range(16), 2))
CHAIN = " + ".join(f"0.5 Z_{i} Z_{i + 1}" for i in range(99))
LATEX_CHAIN = " + ".join(rf"\frac{{1}}{{2}} X_{i} Y_{i + 1}" for i in range(15))
# v1.0.3 量的是每一項都寫成完整 Pauli 字串之後的長度：最多 2000 個字，係數用 LaTeX 時最多 200 個字
UNREADABLE_BEFORE = [
    HamiltonianSpec("custom", 16, expression=ALL_PAIRS),
    HamiltonianSpec("custom", 17, expression=ALL_PAIRS),  # 只把位元數改成 16 還是太長
    HamiltonianSpec("custom", 100, expression=CHAIN),
    HamiltonianSpec("custom", 16, expression=LATEX_CHAIN),
    HamiltonianSpec("custom", 40, expression=LATEX_CHAIN),
]
UNREADABLE_IDS = ["pairs-16", "pairs-17", "chain-100", "latex-16", "latex-40"]


def length_in_v1_0_3(expression: str, qubits: int) -> int:
    """v1.0.3 檢查的長度（不含 LaTeX）：相鄰的 X_0 Y_1 合成一個字串，每個位元一個字母。"""
    return len(re.sub(r"[IXYZ]_\d+(?: [IXYZ]_\d+)*", "I" * qubits, expression))


@pytest.mark.parametrize("spec", UNREADABLE_BEFORE, ids=UNREADABLE_IDS)
def test_sum_too_long_for_older_versions_survives_save_and_open(tmp_path, spec) -> None:
    path = tmp_path / "long.qcs"
    save_project(path, project_with(spec))
    assert load_project(path).hamiltonian == spec


@pytest.mark.parametrize("spec", UNREADABLE_BEFORE, ids=UNREADABLE_IDS)
def test_sum_too_long_for_older_versions_is_kept_out_of_the_field_they_read(spec) -> None:
    """舊版讀不了的長式子，16 位元以內沿用第 8 版的選填欄位，大型模型一律提示更新。"""
    data = to_dict(project_with(spec))
    if spec.qubits <= 16:
        assert data["format_version"] == 8
        assert "hamiltonian" not in data
        assert data["hamiltonian_full"] == asdict(spec)
    else:
        assert data["format_version"] == 9
        assert "hamiltonian_full" not in data
        assert data["hamiltonian"] == asdict(spec)
        with pytest.raises(FormatError, match="請更新"):
            migrate(data, current=8)


@pytest.mark.parametrize("qubits", [16, 17])
def test_field_for_older_versions_follows_their_length_limit_exactly(qubits) -> None:
    fits = "X_0" + " " * 12 + "+X_0" * 116
    assert length_in_v1_0_3(fits, 16) == 2000 and len(fits) < 500
    for expression, readable in ((fits, True), (fits.replace(" ", "  ", 1), False)):
        spec = HamiltonianSpec("custom", qubits, expression=expression)
        data = to_dict(project_with(spec))
        assert data["format_version"] == (9 if qubits > 16 else 8)
        assert ("hamiltonian" in data) is (readable or qubits > 16)
        assert ("hamiltonian_full" in data) is (not readable and qubits <= 16)
        assert from_dict(data).hamiltonian == spec


def test_field_for_older_versions_follows_their_shorter_limit_for_latex() -> None:
    fits = r"\pi*XX" + "+XX" * 65  # 換成 pi*XX+XX… 之後剛好 200 個字
    for expression, readable in ((fits, True), (fits + " +XX", False), (r"\pi*05*XX", False)):
        # 05 這種寫法，v1.0.3 只在用到 LaTeX 時不接受
        spec = HamiltonianSpec("custom", 2, expression=expression)
        data = to_dict(project_with(spec))
        used, unused = ["hamiltonian", "hamiltonian_full"][:: 1 if readable else -1]
        assert data[used] == asdict(spec) and unused not in data
        assert from_dict(data).hamiltonian == spec


@pytest.mark.parametrize("expression", [r"3.\pi Z_0", r"\frac{3.\pi}{2} ZZ", r"\frac{2π}{3} ZZ"])
def test_sum_with_times_older_versions_miss_is_kept_out_of_the_field_they_read(expression) -> None:
    """用到 LaTeX 時，v1.0.3 不會在 `3.` 後面和 `π` 前面補乘號。"""
    spec = HamiltonianSpec("custom", 2, expression=expression)
    data = to_dict(project_with(spec))
    assert "hamiltonian" not in data and data["hamiltonian_full"] == asdict(spec)
    assert from_dict(data).hamiltonian == spec


def test_older_versions_can_open_a_file_with_omitted_times_in_the_angles() -> None:
    """v1.0.3 和更早的程式讀到看不懂的角度，就拒絕開啟整個專案。"""
    model = CircuitModel(num_qubits=1)
    model.set_variable("theta", 0.5)
    typed = ("2pi/3", r"\frac{\pi}{2}", "2(theta+pi)")
    model.operations.append(model.new_operation("u", (0,), typed))
    data = to_dict(Project(model, Experiment()))
    (saved,) = data["circuit"]["operations"]
    assert saved["params"] == ["2*pi/3", r"\frac{\pi}{2}", "2*(theta+pi)"]
    assert model.operations[0].params == typed  # 正在編輯的電路照使用者打的
    opened = from_dict(data).model
    assert opened.param_values(opened.operations[0]) == model.param_values(model.operations[0])


def test_a_project_with_a_parameter_called_the_tau_symbol_does_not_change() -> None:
    """τ 現在也是 2π 的寫法。以前的專案如果有參數就叫 τ，數值和存出來的檔案都不能變。"""
    params = ["τ/2", "tau/4", r"\frac{τ}{2}"]
    model = CircuitModel(num_qubits=1)
    model.set_variable("τ", 0.5)
    model.operations.append(model.new_operation("u", (0,), tuple(params)))
    data = to_dict(Project(model, Experiment()))
    assert data["circuit"]["operations"][0]["params"] == params
    opened = from_dict(data).model
    assert opened.param_values(opened.operations[0]) == [0.25, math.pi / 2, 0.25]
    opened.set_variable("τ", 0.8)  # 滑桿還是能調
    assert opened.param_values(opened.operations[0]) == [0.4, math.pi / 2, 0.4]
    assert opened.variable_in_use("τ")


def test_unused_long_sum_does_not_hide_a_builtin_model_from_older_versions() -> None:
    """選內建模型時，舊版不會展開留在欄位裡的自訂式子。"""
    spec = HamiltonianSpec("transverse", 16, J=0.3, expression=ALL_PAIRS)
    data = to_dict(project_with(spec))
    assert data["hamiltonian"] == asdict(spec) and "hamiltonian_full" not in data


@pytest.mark.parametrize("version", [8, 9])
@pytest.mark.parametrize("qubits", [0, 257, 40.0, True, "40"])
def test_invalid_large_model_is_rejected_with_explanation(qubits, version) -> None:
    data = to_dict(project_with(HamiltonianSpec("transverse", 40)))
    data["hamiltonian"]["qubits"] = qubits
    if version == 8:  # 完整模型壞掉時不可改用 16 位元的副本
        data["format_version"] = 8
        data["hamiltonian_full"] = data.pop("hamiltonian")
        data["hamiltonian"] = asdict(HamiltonianSpec("transverse", 16))
    with pytest.raises(FormatError, match="256"):
        from_dict(data)


def test_historical_v1_file_still_opens() -> None:
    project = load_project(DATA / "v1_bell_noise.qcs")
    assert [o.gate for o in project.model.operations] == ["h", "cx", "ry"]
    assert project.model.variables == {"theta": 0.25}
    assert project.model.param_values(project.model.operations[2]) == [0.5]
    assert project.experiment.shots == 4096 and project.experiment.noise.p2 == 0.05


def test_newer_format_is_rejected_with_explanation() -> None:
    with pytest.raises(FormatError, match="較新版本"):
        migrate({"format_version": CURRENT_VERSION + 1})


@pytest.mark.parametrize(
    "data", [{}, {"format_version": 0}, {"format_version": "1"}, {"format_version": True}]
)
def test_missing_or_invalid_version_is_rejected(data) -> None:
    with pytest.raises(FormatError):
        migrate(data)


def test_migration_chain_runs_in_order_and_stamps_versions() -> None:
    calls: list[int] = []

    def v1_to_v2(d):
        calls.append(1)
        return {**d, "renamed": d.pop("old")}

    def v2_to_v3(d):
        calls.append(2)
        return {**d, "extra": True}

    out = migrate(
        {"format_version": 1, "old": "x"}, current=3, migrations={1: v1_to_v2, 2: v2_to_v3}
    )
    assert calls == [1, 2]
    assert out["format_version"] == 3 and out["renamed"] == "x" and out["extra"] is True
    with pytest.raises(FormatError, match="沒有從格式"):
        migrate({"format_version": 1}, current=3, migrations={})


def test_load_rejects_non_json_and_broken_content(tmp_path) -> None:
    bad = tmp_path / "bad.qcs"
    bad.write_text("這不是 JSON", encoding="utf-8")
    with pytest.raises(FormatError, match="不是有效"):
        load_project(bad)
    with pytest.raises(FormatError, match="讀不到"):
        load_project(tmp_path / "missing.qcs")
    # 手動改壞：不存在的閘、位元超出範圍、算式錯誤、少了欄位
    base = json.loads((DATA / "v1_bell_noise.qcs").read_text(encoding="utf-8"))
    for mutate in (
        lambda d: d["circuit"]["operations"][0].update(gate="nope"),
        lambda d: d["circuit"]["operations"][0].update(qubits=[9]),
        lambda d: d["circuit"]["operations"][2].update(params=["unknown_var"]),
        lambda d: d["circuit"].pop("operations"),
    ):
        data = json.loads(json.dumps(base))
        mutate(data)
        broken = tmp_path / "broken.qcs"
        broken.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(FormatError, match="內容有問題"):
            load_project(broken)


@pytest.mark.parametrize("condition", [[], [0], [0, 1, 0]])
def test_incomplete_or_extra_condition_fields_are_rejected(tmp_path, condition) -> None:
    data = json.loads((DATA / "v1_bell_noise.qcs").read_text(encoding="utf-8"))
    data["circuit"]["operations"][0]["if"] = condition
    path = tmp_path / "invalid-condition.qcs"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FormatError):
        load_project(path)


@pytest.mark.parametrize("problem", ["duplicate", "width", "unused_nan", "shots_inf", "fraction"])
def test_invalid_model_values_fail_before_editing(tmp_path, problem):
    data = json.loads((DATA / "v1_bell_noise.qcs").read_text(encoding="utf-8"))
    circuit = data["circuit"]
    if problem == "duplicate":
        circuit["operations"][1]["id"] = circuit["operations"][0]["id"]
    elif problem == "width":
        circuit["num_qubits"] = 31
    elif problem == "unused_nan":
        circuit["variables"]["unused"] = math.nan
    elif problem == "shots_inf":
        data["experiment"]["shots"] = math.inf
    else:
        circuit["operations"][0]["if"] = [0, 0.75]
    path = tmp_path / "inconsistent.qcs"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FormatError):
        load_project(path)


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_bad_variable_does_not_replace_previous_value(value):
    model = CircuitModel()
    model.set_variable("theta", 0.25)
    with pytest.raises(ValueError):
        model.set_variable("theta", value)
    assert model.variables["theta"] == 0.25


def test_files_starting_with_a_byte_order_mark_still_open(tmp_path) -> None:
    """記事本（「具有 BOM 的 UTF-8」）和舊版 PowerShell 存的檔案，開頭有一個看不見的 U+FEFF。
    以前匯入 QASM 會說「找不到檔頭」，但檔頭明明就在第一行。"""
    model = CircuitModel(2)
    model.operations.append(model.new_operation("h", (0,)))
    qasm = "\ufeff" + to_qasm3(model)
    assert [op.gate for op in from_qasm(qasm).model.operations] == ["h"]
    path = tmp_path / "bom.qcs"
    save_project(path, Project(model, Experiment()), "0")
    path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8-sig")
    assert [op.gate for op in load_project(path).model.operations] == ["h"]


@pytest.mark.parametrize(
    "name",
    ["switch", "case", "default", "nop", "pragma", "readonly", "void", "true", "false", "im"],
)
def test_qasm3_escapes_keywords_missed_by_qiskit_for_parameters(name: str) -> None:
    """Qiskit qasm3.dumps() 漏掉這幾個 OpenQASM 3 關鍵字；匯出前先閃避，讀回來時換回原名。"""
    model = model_with_parameters({name: 1.25, f"{name}_0": 0.5})
    qasm = to_qasm3(model)
    back = from_qasm(qasm, renamed_parameters(model)).model
    assert set(back.variables) == {name, f"{name}_0"}
    back.variables.update(model.variables)
    assert angles(back) == pytest.approx(angles(model), abs=1e-12)


@pytest.mark.parametrize(
    "qname", ["Data", "_buf", "True", "t", "h", "in", "readonly", "void", "im", "nop"]
)
def test_qasm3_roundtrip_preserves_register_names(qname: str) -> None:
    """大寫、底線開頭、與保留字／閘名重名的暫存器經 QASM 3 匯出再讀回，都不該變成 esc_ 或 _0。"""
    model = CircuitModel(num_qubits=2, qregs=[(qname, 2)], cregs=[("_Out", 2)])
    model.operations.append(model.new_operation("h", (0,)))
    model.operations.append(model.new_operation("measure", (0,), clbits=(0,)))
    model.operations.append(model.new_operation("x", (1,), condition=(0, 1)))

    qasm = to_qasm3(model)
    plain = from_qasm(qasm).model
    if qname in ("Data", "_buf", "True"):
        assert plain.qregs == [(qname, 2)]
    assert plain.cregs == [("_Out", 2)]

    back = from_qasm(qasm, register_names=renamed_registers(model)).model
    assert back.qregs == [(qname, 2)]
    assert back.cregs == [("_Out", 2)]
    assert [op.gate for op in back.operations] == ["h", "measure", "x"]


def test_exporting_qasm3_reads_register_names_without_parsing_the_whole_text(monkeypatch) -> None:
    """每改一次電路就匯出一次。整份交給 openqasm3 剖析的話，300 個閘就要卡住介面半秒多。"""
    import openqasm3.parser

    def refuse(*_args, **_kwargs):
        raise AssertionError("匯出不該剖析整份文字")

    monkeypatch.setattr(openqasm3.parser, "parse", refuse)
    model = CircuitModel(num_qubits=2, qregs=[("t", 2)], cregs=[("h", 1)])
    model.operations.append(model.new_operation("measure", (0,), clbits=(0,)))

    assert renamed_registers(model) == {"t_1": "t", "h_0": "h"}


def test_qasm3_import_keeps_register_names_in_handwritten_declarations() -> None:
    """使用者寫的檔案可以一行宣告好幾個、用舊式寫法，或在註解裡留著舊的宣告。"""
    text = """OPENQASM 3.0;
include "stdgates.inc";
/* qubit[9] Gone; */
qubit[2] Data; qubit[1] _Aux;  // bit Ghost;
qreg Old[1];
bit[1] Out; creg Legacy[1];
h Data[0];
Out[0] = measure _Aux[0];
"""
    model = from_qasm(text).model
    assert model.qregs == [("Data", 2), ("_Aux", 1), ("Old", 1)]
    assert model.cregs == [("Out", 1), ("Legacy", 1)]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("qubit a;\nqubit[2] b;\nlet pair = b[0:1];\nh pair[1];\n", [("b", 2), ("pair", 1)]),
        ("qubit a;\nqubit[2] Data;\nh a;\ncx a, Data[1];\n", [("Data", 2), ("q", 1)]),
        ("qubit[1] Alice;\nqubit m;\nqubit[1] Bob;\nh m;\n", [("Alice", 1), ("Bob", 1), ("q", 1)]),
    ],
)
def test_qasm3_single_bits_do_not_take_register_names(body: str, expected: list) -> None:
    """沒寫大小的宣告是單一位元，不是暫存器，不能拿來對暫存器的名稱。"""
    model = from_qasm('OPENQASM 3.0;\ninclude "stdgates.inc";\n' + body).model
    assert model.effective_qregs() == expected
