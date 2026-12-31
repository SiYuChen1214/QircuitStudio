"""LaTeX 匯出與使用者自存範本。"""

from __future__ import annotations

import json
import sys

import pytest

from qcs.core.io.latex import LatexError, to_latex
from qcs.core.model import CircuitModel
from qcs.core.templates import TEMPLATES
from qcs.core.templates.user import (
    delete_user_template,
    load_user_templates,
    refresh_user_templates,
    save_user_template,
    slugify,
)


def bell() -> CircuitModel:
    return TEMPLATES.get("bell.phi_plus").build()


def test_latex_source_has_the_qcircuit_structure() -> None:
    text = to_latex(bell())
    assert r"\documentclass" in text and r"\Qcircuit" in text
    assert r"\gate{\mathrm{H}}" in text and r"\targ" in text


def test_latex_handles_measure_barrier_and_conditions() -> None:
    for template_id in ("teleport", "deutsch_jozsa", "grover", "adder"):
        text = to_latex(TEMPLATES.get(template_id).build())
        assert r"\Qcircuit" in text
    assert r"\meter" in to_latex(TEMPLATES.get("teleport").build())


@pytest.mark.parametrize("missing", [("stdout",), ("stderr",), ("stdout", "stderr")])
def test_conditional_latex_without_console_is_the_same(monkeypatch, missing) -> None:
    model = TEMPLATES.get("teleport").build()
    assert any(op.condition for op in model.operations)
    expected = to_latex(model)
    with monkeypatch.context() as patch:
        for stream in missing:
            patch.setattr(sys, stream, None)
        before = sys.stdout, sys.stderr
        actual = to_latex(model)
        assert (sys.stdout, sys.stderr) == before
    assert actual == expected and r"\meter" in actual and "If_else" in actual


def test_drawing_restores_missing_streams_if_qiskit_raises(monkeypatch) -> None:
    from qiskit import QuantumCircuit

    def fail(self, output):
        assert output == "latex_source"
        assert sys.stdout.encoding == sys.stderr.encoding == "utf-8"
        raise ValueError("draw failed")

    with monkeypatch.context() as patch:
        patch.setattr(QuantumCircuit, "draw", fail)
        patch.setattr(sys, "stdout", None)
        patch.setattr(sys, "stderr", None)
        with pytest.raises(LatexError, match="draw failed"):
            to_latex(bell())
        assert sys.stdout is None and sys.stderr is None


def test_unsupported_drawing_explains_the_image_alternative(monkeypatch) -> None:
    from qiskit import QuantumCircuit

    def unsupported(self, output):
        raise NotImplementedError("internal")

    monkeypatch.setattr(QuantumCircuit, "draw", unsupported)
    with pytest.raises(LatexError, match="圖片") as failure:
        to_latex(bell())
    assert isinstance(failure.value.__cause__, NotImplementedError)


def test_latex_of_an_empty_circuit_still_works() -> None:
    assert r"\Qcircuit" in to_latex(CircuitModel(num_qubits=2))


def test_user_template_roundtrip_keeps_variables_and_columns(tmp_path) -> None:
    model = bell()
    model.set_variable("theta", 0.5)
    model.operations.append(model.new_operation("ry", (1,), ("theta*2",)))
    save_user_template(tmp_path, "我的 Bell／測試", model)  # 「／」不能放進檔名
    found, warnings = load_user_templates(tmp_path)
    assert warnings == [] and len(found) == 1
    built = found[0].build()
    assert built.operations == model.operations and built.variables == {"theta": 0.5}
    assert found[0].title_literal == "我的 Bell／測試" and found[0].group == "user"


def test_older_versions_can_read_a_template_with_omitted_times_in_an_angle(tmp_path) -> None:
    """v1.0.3 會略過角度看不懂的範本。"""
    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("rx", (0,), ("2pi/3",)))
    data = json.loads(save_user_template(tmp_path, "a", model).read_text(encoding="utf-8"))
    assert data["circuit"]["operations"][0]["params"] == ["2*pi/3"]


def test_saving_twice_with_the_same_name_overwrites(tmp_path) -> None:
    save_user_template(tmp_path, "a", bell())
    save_user_template(tmp_path, "a", CircuitModel(num_qubits=3))
    found, _ = load_user_templates(tmp_path)
    assert len(found) == 1 and found[0].num_qubits == 3


def test_broken_template_files_are_skipped_with_a_warning(tmp_path) -> None:
    save_user_template(tmp_path, "good", bell())
    (tmp_path / "bad.qcs.json").write_text("不是 JSON", encoding="utf-8")
    (tmp_path / "worse.qcs.json").write_text(
        json.dumps(
            {
                "format_version": 1,
                "name": "x",
                "circuit": {
                    "num_qubits": 2,
                    "operations": [{"id": 1, "gate": "nope", "qubits": [0]}],
                },
            }
        ),
        encoding="utf-8",
    )
    found, warnings = load_user_templates(tmp_path)
    assert [t.title_literal for t in found] == ["good"]
    assert len(warnings) == 2


def test_refresh_registers_and_delete_removes(tmp_path) -> None:
    save_user_template(tmp_path, "mine", bell())
    try:
        assert refresh_user_templates(tmp_path) == []
        assert "user.mine" in TEMPLATES
        delete_user_template(tmp_path, "user.mine")
        assert "user.mine" not in TEMPLATES and not list(tmp_path.glob("*.qcs.json"))
        with pytest.raises(ValueError, match="自己存的"):
            delete_user_template(tmp_path, "bell.phi_plus")
    finally:
        TEMPLATES.unregister_owner("user")


def test_names_must_not_be_empty_or_only_symbols() -> None:
    for bad in ("", "   ", '/\\:*?"<>|', "..."):
        with pytest.raises(ValueError, match="名稱"):
            slugify(bad)
