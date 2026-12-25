"""模型面板不可把專案係數或超長輸入默默改成另一個模型。"""

from itertools import combinations, islice, product

import pytest
from PySide6.QtTest import QTest

from qcs.app.physics_model import model_of
from qcs.app.project import new_project, open_project_from, save_project_to
from qcs.core.analysis.pauli_expr import MAX_TEXT
from qcs.core.messages import set_language
from qcs.core.physics import hamiltonian
from qcs.core.physics.hamiltonian import HamiltonianSpec, preview_terms
from qcs.gui.panels.model_panel import ModelPanel, PhysicsJob


@pytest.fixture
def model_panel(themed, qtbot, monkeypatch):
    ctx, _ = themed
    panel = ModelPanel(ctx)
    qtbot.addWidget(panel)
    # 檢查實際送出的 ModelRequest，不執行昂貴工作。
    monkeypatch.setattr(PhysicsJob, "start", lambda _job: None)
    yield panel
    if panel._job is not None:
        panel._job.finished.emit()


@pytest.mark.parametrize("value", [4e-7, 0.123456789, 12000.0, -12345.0])
def test_running_ground_after_reopen_preserves_coefficients(model_panel, tmp_path, value):
    panel = model_panel
    ctx = panel.ctx
    source = HamiltonianSpec("longitudinal", 2, J=value, h=value, g=value)
    model_of(ctx).set(source)
    saved = save_project_to(ctx, tmp_path / "precision")
    new_project(ctx)
    open_project_from(ctx, saved)
    assert not ctx.document.dirty
    assert all(field.value() == value for field in (panel.j, panel.h, panel.g))
    panel.start("ground")
    assert panel._job.request.spec == source
    assert not ctx.document.dirty and model_of(ctx).spec == source
    panel._job.finished.emit()
    panel.qubits.setValue(3)
    edited = model_of(ctx).spec
    assert edited.qubits == 3 and edited.J == edited.h == edited.g == value


@pytest.mark.parametrize("qubits", [3, 16, 17, 40, 256])
def test_typed_qubit_count_survives_save_and_reopen(model_panel, tmp_path, qubits):
    """以前超過 16 個位元時，存到的是輸入途中的數字：輸入 40，打開變成 4。"""
    panel = model_panel
    ctx = panel.ctx
    panel.h.setValue(0.7)
    panel.qubits.selectAll()
    QTest.keyClicks(panel.qubits, str(qubits))
    assert panel.qubits.value() == qubits and ctx.document.dirty
    path = save_project_to(ctx, tmp_path / "typed")
    new_project(ctx)
    assert panel.qubits.value() == 4
    open_project_from(ctx, path)
    assert (panel.qubits.value(), panel.h.value()) == (qubits, 0.7)
    assert not ctx.document.dirty


def test_unrepresentable_coefficient_cannot_silently_overwrite_saved_model(model_panel, tmp_path):
    panel = model_panel
    ctx = panel.ctx
    source = HamiltonianSpec("transverse", 1, h=5e-324)
    model_of(ctx).set(source)
    path = save_project_to(ctx, tmp_path / "subnormal")
    new_project(ctx)
    open_project_from(ctx, path)
    panel.start("ground")
    assert panel._job is None
    assert "5e-324" in panel.status.text()
    assert model_of(ctx).spec == source and not ctx.document.dirty
    panel.h.setValue(0.5)
    assert model_of(ctx).spec.h == 0.5
    panel.start("ground")
    assert panel._job.request.spec.h == 0.5


def test_expanded_preview_keeps_the_first_and_last_terms(model_panel):
    panel = model_panel
    words = ["".join(t) for t in islice(product("IXYZ", repeat=5), 260)]
    panel.qubits.setValue(5)
    panel.kind.setCurrentIndex(panel.kind.findData("custom"))
    panel.expr.setText("+".join(words))
    lines = panel.preview.toPlainText().splitlines()
    assert [line.split()[-1] for line in lines] == words
    assert len(preview_terms(model_of(panel.ctx).spec)) == 260


@pytest.mark.parametrize(
    ("qubits", "word", "pairs"),
    [
        (100, "ZZ", [(i, i + 1) for i in range(99)]),
        (16, "XX", list(combinations(range(16), 2))),
        (256, "XY", [(i, i + 1) for i in range(0, 200, 2)]),
    ],
    ids=["chain-100", "all-to-all-16", "asymmetric-256"],
)
def test_long_sum_is_previewed_saved_and_reopened(model_panel, tmp_path, qubits, word, pairs):
    """以前量的是展開後的長度：100 個位元只打了 282 個字，就說超過 2000 個字。"""
    panel = model_panel
    ctx = panel.ctx
    panel.qubits.setValue(qubits)
    panel.kind.setCurrentIndex(panel.kind.findData("custom"))
    expression = " + ".join(f"0.5 {word[0]}_{i} {word[1]}_{j}" for i, j in pairs)
    panel.expr.selectAll()
    panel.expr.insert(expression)
    expected = []
    for i, j in pairs:
        letters = ["I"] * qubits  # 預覽依介面順序，最左邊是 q0
        letters[i], letters[j] = word
        expected.append("+0.5  " + "".join(letters))
    assert panel.preview.toPlainText().splitlines() == expected
    assert panel.status.text() == ctx.tr("physics.idle")
    assert model_of(ctx).spec.expression == expression
    path = save_project_to(ctx, tmp_path / "long")
    new_project(ctx)
    assert panel.kind.currentData() == "transverse"
    open_project_from(ctx, path)
    assert (panel.qubits.value(), panel.expr.text()) == (qubits, expression)
    assert panel.preview.toPlainText().splitlines() == expected
    assert not ctx.document.dirty


def test_one_key_press_parses_the_expression_once(model_panel, monkeypatch):
    """預覽和存進模型共用同一次結果。256 個位元打滿時，解析一次就要好幾毫秒。"""
    panel = model_panel
    panel.qubits.setValue(256)
    panel.kind.setCurrentIndex(panel.kind.findData("custom"))
    panel.expr.setText(" + ".join(f"0.5 Z_{i} Z_{i + 1}" for i in range(110)) + " + X_1")
    parsed = []
    parse = hamiltonian.parse_terms

    def spy(text, *args, **kwargs):
        parsed.append(text)
        return parse(text, *args, **kwargs)

    monkeypatch.setattr(hamiltonian, "parse_terms", spy)
    QTest.keyClicks(panel.expr, "9")
    assert model_of(panel.ctx).spec.expression.endswith("X_19")
    assert panel.preview.toPlainText().splitlines()[-1] == "+1  " + "I" * 19 + "X" + "I" * 236
    assert len(parsed) == 1
    QTest.keyClicks(panel.expr, "+")  # 打到一半不成立時也一樣，不會為了找出位置再解析一次
    assert not panel.preview.toPlainText()
    assert len(parsed) == 2


@pytest.mark.parametrize(
    ("language", "where"), [("zh_TW", "（第 {} 個字附近）"), ("en", " (near character {})")]
)
@pytest.mark.parametrize(
    "typed", ["Z_0 Z_1 + ab", r"\frac{1}{2} Z_0 \cdot Z_{99} + ab"], ids=["sites", "latex"]
)
def test_error_position_is_where_it_is_in_the_input_box(model_panel, typed, language, where):
    """以前數的是展開後的字：100 個位元的 `Z_0 Z_1 + ab`，把第 11 個字說成第 104 個字。"""
    panel = model_panel
    panel.ctx.catalog.load(language)
    set_language(language)
    panel.qubits.setValue(100)
    panel.kind.setCurrentIndex(panel.kind.findData("custom"))
    panel.expr.selectAll()
    QTest.keyClicks(panel.expr, typed)
    position = panel.expr.text().index("ab") + 1
    assert where.format(position) in panel.status.text()


def test_long_paste_does_not_commit_a_valid_but_different_prefix(model_panel):
    panel = model_panel
    panel.qubits.setValue(1)
    panel.kind.setCurrentIndex(panel.kind.findData("custom"))
    panel.expr.setText("Z")
    before = model_of(panel.ctx).spec
    prefix = "10*X" + "+X" * 998
    assert len(prefix) == MAX_TEXT
    panel.expr.selectAll()
    panel.expr.insert(prefix + "-1008*X+Z")
    assert model_of(panel.ctx).spec == before
    assert str(MAX_TEXT) in panel.status.text() and not panel.preview.toPlainText()
    panel.start("ground")
    assert panel._job is None
    panel.expr.setText(prefix)
    assert model_of(panel.ctx).spec.expression == prefix


def test_overlong_state_and_subsystem_cannot_silently_submit_a_prefix(model_panel):
    panel = model_panel
    panel.qubits.setValue(16)
    panel.initial.setText("1" + "0" * 16)
    panel.start("entropy")
    assert panel._job is None and panel.status.text() == panel.ctx.tr("physics.initial_error")
    panel.initial.setText("1" + "0" * 15)
    panel.subsystem.setText("0".ljust(64) + ",0")
    panel.start("entropy")
    assert panel._job is None and panel.status.text() == panel.ctx.tr("physics.subsystem_error")
    panel.subsystem.setText("0,2")
    panel.start("entropy")
    assert panel._job.request.initial == "1" + "0" * 15
    assert panel._job.request.subsystem == (0, 2)


def test_unicode_minus_has_the_same_meaning_as_in_vqe(model_panel):
    panel = model_panel
    panel.qubits.setValue(2)
    panel.kind.setCurrentIndex(panel.kind.findData("custom"))
    panel.expr.setText("−Z_0 Z_1 − 0.5 X_0")
    assert panel.preview.toPlainText().splitlines() == ["-1  ZZ", "-0.5  XI"]  # 最左邊是 q0
