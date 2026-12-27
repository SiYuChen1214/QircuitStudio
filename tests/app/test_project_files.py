"""專案檔的操作（Qt-free）：新增、開啟、儲存、匯入 QASM、最近開啟。"""

from __future__ import annotations

import pytest

from qcs.app.edits import AddOperation, AddRegister, RenameRegister, SetVariable
from qcs.app.project import (
    ensure_extension,
    import_qasm_text,
    new_project,
    open_project_from,
    save_project_to,
)
from qcs.core.io.migrations import FormatError
from qcs.core.io.qasm import QasmError, to_qasm2, to_qasm3

BELL_QASM = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q;\nh q[0];\ncx q[0], q[1];\n'


def gate_names(ctx) -> list[str]:
    return [op.gate for op in ctx.document.model.operations]


def test_save_marks_clean_remembers_path_and_recent(ctx, tmp_path) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    assert ctx.document.dirty
    saved = save_project_to(ctx, tmp_path / "bell")  # 沒寫副檔名會自動補 .qcs
    assert saved.name == "bell.qcs" and saved.exists()
    assert not ctx.document.dirty
    assert ctx.project_path == saved
    assert str(saved) in ctx.recent_files
    ctx.document.execute(AddOperation("x", (1,)))
    assert ctx.document.dirty  # 存檔之後再改，又變成「有未存檔的變更」


def test_open_restores_circuit_experiment_and_clears_history(ctx, tmp_path) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("ry", (1,), params=("pi/3",)))
    ctx.settings.set("sim.shots", 777)
    ctx.settings.set("sim.seed", 5)
    saved = save_project_to(ctx, tmp_path / "a.qcs")
    new_project(ctx)
    ctx.settings.set("sim.shots", 1)
    assert gate_names(ctx) == []
    open_project_from(ctx, saved)
    assert gate_names(ctx) == ["h", "ry"]
    assert ctx.document.model.operations[1].params == ("pi/3",)
    assert ctx.settings.get("sim.shots") == 777 and ctx.settings.get("sim.seed") == 5
    assert not ctx.document.dirty and not ctx.document.can_undo  # 乾淨、沒有復原歷史
    assert ctx.project_path == saved


def test_failed_open_leaves_current_circuit_untouched(ctx, tmp_path) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    before, revision = ctx.document.model.snapshot(), ctx.document.revision
    bad = tmp_path / "bad.qcs"
    bad.write_text("不是 JSON", encoding="utf-8")
    with pytest.raises(FormatError):
        open_project_from(ctx, bad)
    with pytest.raises(FormatError):
        open_project_from(ctx, tmp_path / "missing.qcs")
    assert ctx.document.model.snapshot() == before
    assert ctx.document.revision == revision
    assert ctx.project_path is None


def test_new_project_resets_everything(ctx, tmp_path) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    save_project_to(ctx, tmp_path / "a.qcs")
    new_project(ctx)
    assert gate_names(ctx) == [] and ctx.document.model.num_qubits == 2
    assert ctx.project_path is None and not ctx.document.dirty


def test_import_qasm_replaces_circuit_and_is_undoable(ctx) -> None:
    ctx.document.execute(AddOperation("z", (0,)))
    before = ctx.document.model.snapshot()
    warnings = import_qasm_text(ctx, BELL_QASM)
    assert gate_names(ctx) == ["h", "cx"] and warnings == []
    ctx.document.undo()
    assert ctx.document.model.snapshot() == before
    ctx.document.redo()
    assert gate_names(ctx) == ["h", "cx"]


def test_bad_qasm_does_not_touch_the_circuit(ctx) -> None:
    ctx.document.execute(AddOperation("z", (0,)))
    before, revision = ctx.document.model.snapshot(), ctx.document.revision
    with pytest.raises(QasmError):
        import_qasm_text(ctx, "OPENQASM 3.0;\nqubit[1] q;\nnonsense q[0];")
    assert ctx.document.model.snapshot() == before and ctx.document.revision == revision


def test_import_keeps_named_parameters(ctx) -> None:
    from qcs.app.edits import SetVariable

    ctx.document.execute(SetVariable("theta", 0.5))
    import_qasm_text(ctx, BELL_QASM)
    assert ctx.document.model.variables == {"theta": 0.5}


def test_ensure_extension() -> None:
    from pathlib import Path

    assert ensure_extension(Path("a")) == Path("a.qcs")
    assert ensure_extension(Path("a.QCS")) == Path("a.QCS")
    assert ensure_extension(Path("a.txt")) == Path("a.txt.qcs")


def test_recent_files_persist_and_are_ordered(ctx, tmp_path) -> None:
    from qcs.app.recent import RecentList

    first = save_project_to(ctx, tmp_path / "one.qcs")
    second = save_project_to(ctx, tmp_path / "two.qcs")
    again = RecentList(ctx.paths.recent_files_file)
    again.load()
    assert again.items[:2] == [str(second), str(first)]
    save_project_to(ctx, tmp_path / "one.qcs")  # 再存 one：移到最前面，不重複
    again.load()
    assert again.items[0] == str(first) and len(again.items) == 2


@pytest.mark.parametrize(("key", "value"), [("seed", -1), ("shots", 1_000_001)])
def test_failed_experiment_load_preserves_unsaved_document(ctx, tmp_path, key, value) -> None:
    import json

    saved = save_project_to(ctx, tmp_path / "original.qcs")
    data = json.loads(saved.read_text(encoding="utf-8"))
    data["experiment"].update({"bases": ["X"], "shots": 123, key: value})
    other = tmp_path / "other.qcs"
    other.write_text(json.dumps(data), encoding="utf-8")
    ctx.document.execute(AddOperation("h", (0,)))
    before = ctx.document.model.snapshot(), ctx.document.revision
    with pytest.raises(ValueError):
        open_project_from(ctx, other)
    assert (ctx.document.model.snapshot(), ctx.document.revision) == before
    assert ctx.document.dirty and ctx.document.can_undo and ctx.project_path == saved
    assert ctx.settings.get("sim.run_both_bases") and ctx.settings.get("sim.basis") == "Z"
    assert ctx.settings.get("sim.shots") == 4096


@pytest.mark.parametrize("name", ["t", "h", "angle", "τ", "switch", "true"])
def test_editing_qasm3_keeps_parameters_whose_name_qasm_reserves(ctx, name) -> None:
    """t、h 在 QASM 3 是閘的名稱，匯出時會寫成 t_0。改一行文字之後，參數不能變成 t_0、數值也不能歸零。"""
    doc = ctx.document
    doc.execute(SetVariable(name, 0.7))
    doc.execute(AddOperation("rx", (0,), params=(f"{name}/2",)))
    text = to_qasm3(doc.model)
    assert f"{name}_0" in text

    warnings = import_qasm_text(ctx, text + "x q[1];\n")

    assert doc.model.variables == {name: 0.7}
    assert gate_names(ctx) == ["rx", "x"]
    assert doc.model.param_values(doc.model.operations[0]) == [pytest.approx(0.35)]
    assert not any(f"{name}_0" in w for w in warnings)


@pytest.mark.parametrize(
    "values",
    [
        {"角度": 0.7},
        {"角度": 0.7, "相位": 1.1},  # 字數相同，Qiskit 寫成 ___ 和 ____0
        {"角度": 0.7, "t": 1.1},
        {"h": 0.7, "t": 1.1},  # 第二個保留的名稱寫成 t_1
        {"t": 0.7, "t_0": 1.1},  # t 佔用 t_0，t_0 要再讓開
        {"switch": 0.7, "switch_0": 1.1},  # 關鍵字：switch 寫成 switch_1
        {"θ\u0302": 0.7, "θ\u0303": 1.1},  # θ̂、θ̃：OpenQASM 的名稱不能有附加符號
    ],
    ids="-".join,
)
def test_editing_qasm3_keeps_the_name_and_value_of_every_parameter(ctx, values) -> None:
    doc = ctx.document
    for name, value in values.items():
        doc.execute(SetVariable(name, value))
        doc.execute(AddOperation("rx", (0,), params=(f"{name}/2",)))

    import_qasm_text(ctx, to_qasm3(doc.model) + "x q[1];\n")

    assert doc.model.variables == values
    *rotations, added = doc.model.operations
    assert added.gate == "x"
    assert [doc.model.param_values(op) for op in rotations] == [
        [pytest.approx(value / 2)] for value in values.values()
    ]


@pytest.mark.parametrize("export", [to_qasm2, to_qasm3])
@pytest.mark.parametrize(
    "names",
    [("Data", "esc_Data"), ("_a", "A"), ("t", "h"), ("true", "im"), ("sin", "esc_data")],
    ids="-".join,
)
def test_editing_qasm_keeps_the_register_names(ctx, names, export) -> None:
    doc = ctx.document
    doc.execute(RenameRegister("q", "q", names[0]))
    doc.execute(AddRegister("c", names[1], 2))
    doc.execute(AddOperation("cx", (1, 0)))
    before, revision = doc.model.snapshot(), doc.revision
    text = export(doc.model)

    import_qasm_text(ctx, "\ufeff" + text)  # 記事本存的檔案前面有看不見的 BOM
    assert doc.model.snapshot() == before and doc.revision == revision  # 內容一樣，不算編輯

    last_line = text.strip().splitlines()[-1]
    import_qasm_text(ctx, f"{text}\n{last_line}\n")
    assert doc.model.qregs == [(names[0], 2)] and doc.model.cregs == [(names[1], 2)]
    assert [(o.gate, o.qubits) for o in doc.model.operations] == [("cx", (1, 0))] * 2


def test_a_new_parameter_that_only_looks_renamed_keeps_its_name(ctx) -> None:
    text = BELL_QASM.replace("qubit[2] q;", "input float[64] w_0;\nqubit[2] q;") + "rx(w_0) q[0];\n"
    ctx.document.execute(SetVariable("w", 0.7))  # w 不是保留字，和檔案裡的 w_0 沒有關係
    import_qasm_text(ctx, text)
    assert "w_0" in ctx.document.model.variables
