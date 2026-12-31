"""QASM 匯入匯出、Qiskit 腳本暫存器、匯出資料夾與雜訊面板的細節（issue #126）。"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from PySide6.QtWidgets import QFormLayout, QInputDialog

from qcs.app.edits import SetVariable
from qcs.app.project import import_qasm_text
from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.io.qasm import QasmError, from_qasm, to_qasm2
from qcs.core.model.experiment import Experiment, NoiseProfile
from qcs.gui.dialogs.export_dialog import ExportDialog
from qcs.gui.export import ExportOptions, export_figures
from qcs.gui.panels.noise_panel import NoisePanel, RuleDialog

pytestmark = pytest.mark.gui

HEAD = 'OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\n'


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("if (c[0] == 1) x q[1];\n", "第 5 行：單一古典位元的條件"),
        ("h q[0]\ncx q[0], q[1];\n", "第 5 行的結尾少了分號"),
        ("h q[0]\n", "第 5 行的結尾少了分號"),
        ("rx(pi q[0];\n", "第 5 行第 7 個字附近有語法錯誤"),
        ("if (c[0]) { x q[1];\n", "檔案結尾不完整"),
        ("$$\n", "第 5 行第 1 個字：有看不懂的符號"),
    ],
)
def test_common_qasm3_mistakes_are_explained_with_a_line_number(body, expected) -> None:
    with pytest.raises(QasmError, match=expected):
        from_qasm(HEAD + body)


def test_qasm2_export_of_a_single_bit_condition_is_explained() -> None:
    model = from_qasm(HEAD + "c[0] = measure q[0];\nif (c[0]) { x q[1]; }\n").model
    with pytest.raises(QasmError, match="OpenQASM 3") as caught:
        to_qasm2(model)
    assert "register-equality" not in str(caught.value)


def test_importing_a_file_drops_variables_nothing_uses(gui) -> None:
    gui.ctx.document.execute(SetVariable("theta", 1.0))
    text = HEAD + "h q[0];\n"
    import_qasm_text(gui.ctx, text)  # 程式碼面板：使用者的參數要留著
    assert "theta" in gui.ctx.document.model.variables
    import_qasm_text(gui.ctx, text, drop_unused_variables=True)  # 匯入檔案
    assert "theta" not in gui.ctx.document.model.variables


@pytest.mark.parametrize(
    "body",
    [
        "creg alpha[1];\ncreg unused[2];\nx q[0];\nmeasure q[0] -> alpha[0];\n",
        "creg unused[1];\ncreg alpha[2];\nx q[1];\nmeasure q[1] -> alpha[0];\n",
        "creg meas[2];\nx q[0];\n",
    ],
)
def test_the_script_keeps_classical_registers_and_counts_the_same_bits(tmp_path, body) -> None:
    text = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\n' + body
    model = from_qasm(text).model
    code = generate_qiskit_code(model, Experiment(bases=("Z",), noise=NoiseProfile(False)))
    for name, size in model.effective_cregs():
        assert f"ClassicalRegister({size}, {name!r})" in code
    script = tmp_path / "script.py"
    script.write_text(code, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, "-X", "utf8", str(script)], capture_output=True, encoding="utf-8"
    )
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.split("RESULT_JSON ")[1])
    counts = result["bases"]["Z"]["ideal_counts"]
    width = model.num_clbits if model.has_explicit_measure() else model.num_qubits
    assert [len(k) for k in counts] == [width]
    assert next(iter(counts)).count("1") == 1


def test_a_folder_that_cannot_be_made_is_explained(gui, tmp_path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    options = ExportOptions(("circuit_own",), dpi=60, folder=blocker / "out")
    with pytest.raises(ValueError, match="無法建立資料夾"):
        export_figures(gui.ctx, options)


def test_a_large_font_on_a_small_figure_warns(gui, qtbot) -> None:
    dialog = ExportDialog(gui.ctx, gui.window)
    qtbot.addWidget(dialog)
    for key in ("journal_single", "journal_double", "a4", "slides"):
        dialog.preset.setCurrentIndex(dialog.preset.findData(key))
        assert dialog.crowded.isHidden(), key
    dialog.preset.setCurrentIndex(dialog.preset.findData("journal_single"))
    dialog.font_size.setValue(24)
    assert not dialog.crowded.isHidden()


def test_saving_a_noise_profile_selects_it(gui, qtbot, monkeypatch) -> None:
    panel = NoisePanel(gui.ctx)
    qtbot.addWidget(panel)
    for name in ("alpha", "zeta"):
        monkeypatch.setattr(QInputDialog, "getText", lambda *_a, n=name: (n, True))
        panel._save_profile()
        assert panel.profiles.currentText() == name


def test_a_rule_for_a_missing_qubit_says_so_and_labels_line_up(gui, qtbot) -> None:
    dialog = RuleDialog(gui.ctx, None)
    qtbot.addWidget(dialog)
    dialog.qubits.setText("5")
    assert not dialog.missing.isHidden() and "5" in dialog.missing.text()
    dialog.qubits.setText("0")
    assert dialog.missing.isHidden()
    dialog.channel.setCurrentIndex(dialog.channel.findData("thermal_relaxation"))
    role = QFormLayout.ItemRole.LabelRole
    labels = [
        dialog.params_form.itemAt(i, role).widget() for i in range(dialog.params_form.rowCount())
    ]
    assert [w.text() for w in labels] == ["T1 (s)", "T2 (s)", "閘時間 (s)"]
    assert len({w.minimumWidth() for w in labels}) == 1 and labels[0].minimumWidth() > 0
