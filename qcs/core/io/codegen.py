"""由電路模型與實驗設定，產生「可以獨立執行」的 Qiskit 程式碼。

產生的程式碼只依賴 qiskit 與 qiskit-aer，不依賴 Qircuit Studio。
用同一個 seed 與同樣的轉譯設定（optimization_level=0）時，數字和程式內的結果完全相同。
最後會印出一行 RESULT_JSON，方便自動測試比對。
"""

from __future__ import annotations

import builtins
import re
import symtable
from typing import Any
from unicodedata import normalize

from qcs.core.convert.to_qiskit import aer_unsupported_gates
from qcs.core.expr import CONSTANTS, FUNCTIONS, to_python
from qcs.core.gates.custom import custom_name, is_custom
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel, Operation
from qcs.core.model.experiment import Experiment
from qcs.core.model.registers import DEFAULT_CNAME, DEFAULT_QNAME, is_default
from qcs.core.noise.build import basis_gate_names, noisy_gate_names
from qcs.core.sim.backends import SAMPLING_BACKENDS
from qcs.core.sim.service import MAX_STATEVECTOR_QUBITS

# 腳本自己定義、或會用到的名稱。tests/core/test_model_and_codegen.py 會拿實際產生的腳本比對有沒有漏。
_SCRIPT_NAMES = frozenset(dir(builtins)) | {
    "AerSimulator",
    "ClassicalRegister",
    "DensityMatrix",
    "NoiseModel",
    "QuantumCircuit",
    "QuantumRegister",
    "ReadoutError",
    "SAMPLER",
    "Statevector",
    "UnitaryGate",
    "circuits",
    "compiled",
    "dm_circuit",
    "dm_sim",
    "entry",
    "ideal",
    "json",
    "lower",
    "marginal_counts",
    "mc",
    "measured",
    "noisy",
    "np",
    "parity",
    "qc_state",
    "recount_rewrites",
    "qc_x",
    "run_counts",
    "state_fidelity",
    "transpile",
}
# 名稱跟著電路或雜訊設定變的：自訂閘（gate_、body_）、假後端（FakeManilaV2）、雜訊函式（…_error）
_SCRIPT_NAME_SHAPES = re.compile(r"(?:gate|body)_|Fake|\w+_error$")


def _template() -> str:
    """產生的程式碼的樣板（含註解與 print 的文字，依介面語言；用 str.format 代入）。"""
    return lmsg("core.io.codegen.template")


def _renamed_parameters(model: CircuitModel) -> dict[str, str]:
    """在腳本裡要換名稱的具名參數 → 換成的名稱。

    參數叫 np 或 sum 時，`np = 0.5` 會把腳本要用的東西蓋掉，跑到一半才壞，所以寫成 param_np。"""
    renamed: dict[str, str] = {}
    for name in model.variables:
        if name in _SCRIPT_NAMES or _SCRIPT_NAME_SHAPES.match(name):
            new = f"param_{name}"
            while new in model.variables:
                new += "_"
            renamed[name] = new
    return renamed


def _parameter_code(text: str, model: CircuitModel) -> str:
    renamed = _renamed_parameters(model)
    code = to_python(text, model.variables)
    return re.sub(r"(?<![\w.])[^\W\d]\w*", lambda m: renamed.get(m[0], m[0]), code)


def _variable_lines(model: CircuitModel) -> str:
    renamed = _renamed_parameters(model)
    return "".join(
        lmsg("core.io.codegen.10", name=renamed.get(name, name), value=value)
        for name, value in model.variables.items()
        if normalize("NFKC", name) == name  # Python 會把以前存的 ｔａｕ 讀成 tau，蓋掉常數
    )


def _gate_line(op: Operation, model: CircuitModel, var: str = "qc") -> str:
    spec = model.spec(op.gate)
    if spec is None:
        raise ValueError(lmsg("core.convert.to_qiskit.01", gate=op.gate))
    qubits = op.qubits
    if is_custom(op.gate):
        line = f"qc.append(gate_{custom_name(op.gate)}, [{', '.join(str(q) for q in qubits)}])"
    elif op.gate == "barrier":
        line = f"qc.barrier({', '.join(str(q) for q in qubits)})"
    elif op.gate == "mcx":
        line = f"qc.mcx([{', '.join(str(q) for q in qubits[:-1])}], {qubits[-1]})"
    elif op.gate == "measure":
        line = f"qc.measure({qubits[0]}, {op.clbits[0]})"
    else:
        line = spec.code_line([_parameter_code(p, model) for p in op.params], qubits)
    return var + line[2:]  # 程式碼一律以 "qc." 開頭，換成要用的變數名稱


def _definition_lines(model: CircuitModel) -> list[str]:
    """自訂閘的定義：複合閘寫成子電路再 to_gate，矩陣閘寫成 UnitaryGate。"""
    from qcs.core.gates.custom import matrix_from_definition

    lines: list[str] = []
    for name, d in model.definitions.items():
        if d["kind"] == "matrix":
            rows = ", ".join(
                "[" + ", ".join(f"complex({z.real!r}, {z.imag!r})" for z in row) + "]"
                for row in matrix_from_definition(d)
            )
            lines += [
                "import numpy as np  # noqa: E402",
                "from qiskit.circuit.library import UnitaryGate  # noqa: E402",
                lmsg("core.io.codegen.01", name=name, rows=rows),
            ]
            continue
        lines.append(f"body_{name} = QuantumCircuit({d['num_qubits']}, name={name!r})")
        for item in d["operations"]:
            spec = model.spec(str(item["gate"]))
            params = [to_python(str(p)) for p in item.get("params", ())]
            qubits = [int(q) for q in item["qubits"]]
            line = _spec_line(spec, item["gate"], params, qubits)
            lines.append(f"body_{name}" + line[2:])
        lines.append(lmsg("core.io.codegen.02", name=name))
    return lines


def _spec_line(spec, gate: str, params: list[str], qubits: list[int]) -> str:
    if gate == "mcx":
        return f"qc.mcx([{', '.join(str(q) for q in qubits[:-1])}], {qubits[-1]})"
    return spec.code_line(params, qubits)


def _declared_cregs(model: CircuitModel) -> list[tuple[str, int]]:
    """使用者自己取名或多宣告的古典暫存器；沒有這種情況回傳空的（沿用簡短寫法）。"""
    cregs = model.effective_cregs() if model.cregs else []
    plain = [(DEFAULT_CNAME, model.num_clbits)]
    return [] if cregs == plain else cregs


def _circuit_lines(model: CircuitModel, var: str, mode: str) -> list[str]:
    """產生建立電路的程式碼。mode：z（一般）、x（結尾的測量前加 H）、state（拿掉結尾的測量）。"""
    cregs = _declared_cregs(model) if mode != "state" else []
    classical = model.uses_classical and mode != "state"
    named = bool(cregs) or not is_default(model.qregs, DEFAULT_QNAME)
    if named:  # 有自訂的暫存器：名稱與沒用到的位元都保留
        args = ", ".join(
            f"QuantumRegister({size}, {name!r})" for name, size in model.effective_qregs()
        )
        if cregs:
            args += "".join(f", ClassicalRegister({size}, {name!r})" for name, size in cregs)
        elif classical:
            args += f", ClassicalRegister({model.num_clbits}, 'c')"
        head = f"{var} = QuantumCircuit({args})"
    elif classical:
        head = f"{var} = QuantumCircuit({model.num_qubits}, {model.num_clbits})"
    else:
        head = f"{var} = QuantumCircuit({model.num_qubits})"
    lines = [head]
    tail = model.terminal_measure_ids()
    for op in model.operations:
        if mode == "state" and op.id in tail:
            continue
        if op.gate == "measure" and mode == "x" and op.id in tail:
            lines.append(f"{var}.h({op.qubits[0]})")
        line = _gate_line(op, model, var)
        if op.condition is not None:
            bit, value = op.condition
            lines += [f"with {var}.if_test(({var}.clbits[{bit}], {value})):", f"    {line}"]
        else:
            lines.append(line)
    if len(lines) == 1:
        lines.append(lmsg("core.io.codegen.03"))
    return lines


def _math_import(code: str) -> str:
    """code 用到 pi、sqrt 這類名稱時，要先匯入才能執行。只匯入用到的，都沒用到就不加這一行。

    用 symtable 找名稱：暫存器可以叫 tau，但那是字串，不算用到。每次編輯都會執行一次，
    走訪 ast 要花三倍的時間。"""
    try:
        names = symtable.symtable(code, "<circuit>", "exec").get_identifiers()
    except SyntaxError:  # 外掛閘的 code_template 寫錯：照樣顯示，程式碼面板才不會停在舊的電路
        return ""
    used = sorted({*CONSTANTS, *FUNCTIONS}.intersection(names))
    return f"from math import {', '.join(used)}\n" if used else ""


def generate_qiskit_circuit_code(model: CircuitModel) -> str:
    """只有「建立電路」的簡短程式碼（匯入＋參數＋自訂閘定義＋電路），方便快速核對自己放的閘。
    不含模擬、雜訊與分析；要能直接執行的完整腳本用 generate_qiskit_code。"""
    head = "from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister  # noqa: F401"
    circuit = "\n".join([*_definition_lines(model), *_circuit_lines(model, "qc", "z")])
    return f"{_math_import(circuit)}{head}\n\n{_variable_lines(model)}{circuit}"


def one_line(text: object) -> str:
    """把外掛或檔案帶進來的文字變成一行。這些文字會寫進腳本的註解，留著換行的話，
    換行後面的字就變成可以執行的程式碼。"""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())


def _gate_list(names: tuple[str, ...]) -> str:
    return lmsg("app.style.themes.05").join(n.upper().replace("ISWAP", "iSWAP") for n in names)


# 和 qcs.core.sim.backends.recount_rewrites 同一段程式（測試比對兩者）。腳本要能單獨執行，所以抄一份
_RECOUNT = """

def recount_rewrites(sim, compiled, result, **run_options):
    counts = result.get_counts()
    noise = getattr(sim.options, "noise_model", None)
    if noise is None or "measure" not in noise.noise_instructions:
        return counts
    if not result.results[0].metadata.get("measure_sampling"):
        return counts
    writes = {}
    conditional = set()
    for i, inst in enumerate(compiled.data):
        if inst.operation.name == "measure":
            writes.setdefault(inst.clbits[0], []).append(i)
        elif inst.operation.name == "if_else":
            for sub in inst.operation.blocks[0].data:
                if sub.operation.name == "measure":
                    bit = inst.operation.blocks[0].find_bit(sub.clbits[0]).index
                    conditional.add(inst.clbits[bit])
    early = sorted(i for bit, found in writes.items() if bit not in conditional for i in found[:-1])
    if not early:
        return counts

    scratch = ClassicalRegister(len(early), "scratch")
    split = compiled.copy_empty_like()
    split.add_register(scratch)
    spare = dict(zip(early, scratch, strict=True))
    latest = {}
    for i, inst in enumerate(compiled.data):
        operation, clbits = inst.operation, inst.clbits
        if operation.name == "measure":
            latest[clbits[0]] = spare.get(i, clbits[0])
            clbits = [latest[clbits[0]]]
        elif operation.name == "if_else":
            bit, value = operation.condition
            read = latest.get(bit, bit)
            if read != bit:
                operation = operation.copy()
                operation.condition = (read, value)
                clbits = [read if c == bit else c for c in clbits]
        split.append(operation, inst.qubits, clbits)
    merged = {}
    from qiskit_aer import AerError

    again = sim.run(split, **run_options).result()
    if not again.success:
        again = sim.run(split, **run_options, enable_truncation=False).result()
    if not again.success:
        raise AerError(str(again.status))
    for key, n in again.get_counts().items():
        rest = key.partition(" ")[2]
        merged[rest] = merged.get(rest, 0) + n
    return merged
"""


def _run_lines(has_condition: bool, rewrites: bool) -> str:
    """腳本的 run_counts 裡執行的那幾行。有條件閘時，失敗才關掉截斷重跑，和 run_checked 同一個做法。"""
    run = "sim.run(compiled, shots=SHOTS, seed_simulator=SEED"
    if not has_condition and not rewrites:
        return f"    counts = {run}).result().get_counts()"
    lines = [f"    result = {run}).result()"]
    if has_condition:
        lines += [
            "    if not result.success:",
            f"        {lmsg('core.io.codegen.23')}",
            f"        print({lmsg('core.io.codegen.24')!r})",
            f"        result = {run}, enable_truncation=False).result()",
        ]
    if rewrites:
        lines += [
            f"    {lmsg('core.io.codegen.25')}",
            "    counts = recount_rewrites(sim, compiled, result, shots=SHOTS, seed_simulator=SEED)",
        ]
    else:
        lines.append("    counts = result.get_counts()")
    return "\n".join(lines)


def _sampler_parts(
    backend_id: str, title: str | None, *, has_condition: bool = False, rewrites: bool = False
) -> dict[str, Any]:
    """模板裡和取樣後端有關的幾段，參數取自後端註冊時的 `aer_options`，和程式執行時是同一份。

    預設的 Aer 維持最簡單的寫法。外掛的後端沒有 `aer_options`，沒辦法重現：腳本改用 Aer，
    並在開頭和執行的最後說明，不讓人以為數字會和程式一樣。"""
    backend = SAMPLING_BACKENDS.get(backend_id)  # 結果還在、外掛已停用時是 None
    name = one_line(title or (backend.title_literal if backend is not None else None) or backend_id)
    options = backend.aer_options if backend is not None else None
    method = backend.aer_method if backend is not None else "automatic"
    lacking, density = aer_unsupported_gates(method), aer_unsupported_gates("density_matrix")
    parts = {
        "backend_notice": "",
        "backend_reminder": "",
        "sampler_constants": "",
        "simulator": "AerSimulator(noise_model=noise_model) if noise_model else AerSimulator()",
        "run_lines": _run_lines(has_condition, rewrites),
        "recount_helper": _RECOUNT if rewrites else "",
        "aer_unsupported": lacking,
        "density_unsupported": density,
        "unsupported_note": lmsg("core.io.codegen.21", names=_gate_list(lacking))
        if method == "automatic"
        else lmsg(
            "core.io.codegen.22",
            method=method,
            names=_gate_list(lacking),
            density=_gate_list(density),
        ),
    }
    if options is None:
        notice = lmsg("core.io.codegen.19", backend=name)
        parts["backend_notice"] = f"# {notice}\n"
        parts["backend_reminder"] = f"print({notice!r})\n"
    elif options:
        rows = "".join(f"    {key!r}: {value!r},\n" for key, value in options)
        head = lmsg("core.io.codegen.20", backend=name)
        parts["sampler_constants"] = f"{head}\nSAMPLER = {{\n{rows}}}\n"
        parts["simulator"] = "AerSimulator(noise_model=noise_model, **SAMPLER)"
    return parts


def _measure_all_lines(model: CircuitModel) -> str:
    """measure_all 會加一個叫 meas 的暫存器；使用者已經用了這個名稱時改用別的名稱。"""
    taken = model.register_names()
    if "meas" not in taken:
        return "    out.measure_all()"
    name = "meas_all"
    while name in taken:
        name += "_"
    return (
        f"    bits = ClassicalRegister(out.num_qubits, {name!r})\n"
        "    out.add_register(bits)\n"
        "    out.barrier()\n"
        "    out.measure(out.qubits, bits)"
    )


def generate_qiskit_code(
    model: CircuitModel, experiment: Experiment, *, backend_title: str | None = None
) -> str:
    """能獨立執行的完整腳本：同樣的套件版本下，計數和程式用這份實驗設定跑出來的完全相同。

    backend_title：取樣後端在介面上的名稱；沒給就用後端自己的名稱或代號。"""
    explicit = model.has_explicit_measure()
    reason = model.state_blocker()
    within_state_limit = model.num_qubits <= MAX_STATEVECTOR_QUBITS
    if explicit:
        blocks = [
            *_definition_lines(model),
            lmsg("core.io.codegen.04"),
            *_circuit_lines(model, "qc", "z"),
            lmsg("core.io.codegen.05"),
            *_circuit_lines(model, "qc_x", "x"),
        ]
        if reason is None and within_state_limit:
            blocks += [
                lmsg("core.io.codegen.06"),
                *_circuit_lines(model, "qc_state", "state"),
            ]
        blocks.append('circuits = {"Z": qc, "X": qc_x}')
        circuit_block = "\n".join(blocks)
        ideal_expr, noisy_expr = "circuits[basis]", "lower(circuits[basis])"
        state_circuit = "qc_state"
    else:
        circuit_block = "\n".join([*_definition_lines(model), *_circuit_lines(model, "qc", "z")])
        ideal_expr, noisy_expr = "measured(qc, basis)", "measured(lower(qc), basis)"
        state_circuit = "qc"
    if not within_state_limit:
        state_block = lmsg("core.io.codegen.07", MAX_STATEVECTOR_QUBITS=MAX_STATEVECTOR_QUBITS)
    elif reason is not None:
        state_block = lmsg("core.io.codegen.08")
    else:
        state_block = lmsg("core.io.codegen.09", state_circuit=state_circuit)
    one, two = noisy_gate_names()
    noise = experiment.noise
    written = [op.clbits[0] for op in model.operations if op.gate == "measure"]
    return _template().format(
        shots=experiment.shots,
        seed=experiment.seed,
        bases=list(experiment.bases),
        noise_enabled=noise.enabled,
        **_noise_parts(noise),
        circuit_block=circuit_block,
        state_block=state_block,
        ideal_expr=ideal_expr,
        noisy_expr=noisy_expr,
        state_circuit=state_circuit,
        # 有放測量：結果是最前面的古典位元（後面可能還有沒用到的暫存器）；
        # 沒放測量：是 measure_all 最後加上去的那幾個
        result_range=f"range({model.num_clbits})"
        if explicit
        else f"range(circuit.num_clbits - {model.num_qubits}, circuit.num_clbits)",
        result_bits=model.num_clbits if explicit else model.num_qubits,
        measure_lines=_measure_all_lines(model),
        variable_lines=_variable_lines(model),
        one_qubit_names=one,
        two_qubit_names=two,
        **_sampler_parts(
            experiment.backend,
            backend_title,
            has_condition=any(op.condition is not None for op in model.operations),
            rewrites=len(written) > len(set(written)),
        ),
    )


_QUICK_BODY = """    if P1 > 0:
        noise.add_all_qubit_quantum_error(depolarizing_error(P1, 1), {one})
    if P2 > 0:
        noise.add_all_qubit_quantum_error(depolarizing_error(P2, 2), {two})
    if P_RO > 0:
        noise.add_all_qubit_readout_error(ReadoutError([[1 - P_RO, P_RO], [P_RO, 1 - P_RO]]))"""


def _rules_build(body: str) -> str:
    return lmsg("core.io.codegen.11", basis_gate_names=basis_gate_names(), body=body)


def _noise_parts(noise) -> dict[str, str]:
    """模板裡雜訊那幾段的文字。沒有進階規則時維持原本的寫法（P1、P2、P_RO 三個常數）；
    有進階規則時，把每一次要加進 Aer 的誤差一條一條寫出來（和模擬用同一份規劃，所以結果一致）。
    來源是假後端時，直接用 NoiseModel.from_backend。"""
    from qcs.core.noise.fake import fake_backend_name

    backend = fake_backend_name(noise.source)
    if backend is not None:
        return {
            "noise_imports": (
                "from qiskit_aer.noise import NoiseModel\n"
                f"from qiskit_ibm_runtime.fake_provider import {backend}"
            ),
            "noise_constants": lmsg("core.io.codegen.12", backend=backend),
            "noise_comment": (lmsg("core.io.codegen.13")),
            "noise_build": f"    noise = NoiseModel.from_backend({backend}())",
        }
    one, two = noisy_gate_names()
    if not noise.rules:
        return {
            "noise_imports": "from qiskit_aer.noise import NoiseModel, ReadoutError, depolarizing_error",
            "noise_constants": (
                lmsg("core.io.codegen.14", p1=noise.p1, p2=noise.p2, readout=noise.readout)
            ),
            "noise_comment": lmsg("core.io.codegen.15"),
            "noise_build": _rules_build(_QUICK_BODY.format(one=one, two=two)),
        }
    from qcs.core.noise.plan import error_source, plan_gate_errors, plan_readout

    lines: list[str] = []
    names: set[str] = set()
    for item in plan_gate_errors(noise):
        text = error_source(item)
        names.update(re.findall(r"[a-z_]+_error", text))
        if item.qubits is None:
            lines.append(f"    noise.add_all_qubit_quantum_error({text}, {list(item.gates)})")
        else:
            lines.append(
                f"    noise.add_quantum_error({text}, {list(item.gates)}, {list(item.qubits)})"
            )
    for item in plan_readout(noise):
        matrix = (
            f"ReadoutError([[{1 - item.p01!r}, {item.p01!r}], [{item.p10!r}, {1 - item.p10!r}]])"
        )
        if item.qubits is None:
            lines.append(f"    noise.add_all_qubit_readout_error({matrix})")
        else:
            lines.append(f"    noise.add_readout_error({matrix}, {list(item.qubits)})")
    imports = ", ".join(["NoiseModel", "ReadoutError", *sorted(names)])
    return {
        "noise_imports": f"from qiskit_aer.noise import {imports}",
        "noise_constants": lmsg("core.io.codegen.16"),
        "noise_comment": (lmsg("core.io.codegen.17")),
        "noise_build": _rules_build("\n".join(lines) if lines else lmsg("core.io.codegen.18")),
    }


def operation_lines(model: CircuitModel, text: str) -> dict[int, tuple[int, ...]]:
    """每個閘在 Qiskit 程式碼文字裡對應的行號（從 0 算起；有條件的閘包含上面的 with 那一行）。

    只找建立 `qc` 的那一段，依電路順序往下比對「這個閘會產生的那一行」；
    找不到的閘不收（寧可不標，也不要標錯）。"""
    lines = [raw.strip() for raw in text.split("\n")]
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith("qc = QuantumCircuit("))
    except StopIteration:
        return {}
    found: dict[int, tuple[int, ...]] = {}
    cursor = start + 1
    for op in model.operations:
        try:
            target = _gate_line(op, model, "qc").strip()
        except ValueError:
            continue
        for i in range(cursor, len(lines)):
            if lines[i] == target:
                above = lines[i - 1] if i > 0 else ""
                if op.condition is not None and above.startswith("with qc.if_test("):
                    found[op.id] = (i - 1, i)
                else:
                    found[op.id] = (i,)
                cursor = i + 1
                break
    return found
