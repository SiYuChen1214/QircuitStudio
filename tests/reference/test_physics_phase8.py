"""以解析值、獨立稠密矩陣與 Qiskit 測試階段 8 的數值行為。"""

from itertools import combinations
from math import pi, sqrt

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from qiskit.quantum_info import Operator, SparsePauliOp, Statevector
from scipy.linalg import expm

from qcs.core import bitorder
from qcs.core.analysis.info import entanglement_entropy
from qcs.core.analysis.pauli_expr import MAX_TEXT
from qcs.core.convert import to_qiskit
from qcs.core.io.migrations import CURRENT_VERSION
from qcs.core.io.project import Project, from_dict, to_dict
from qcs.core.messages import set_language
from qcs.core.model import CircuitModel
from qcs.core.model.experiment import Experiment
from qcs.core.physics.evolution import (
    evolution_states,
    evolve_exact,
    model_for_trotter,
    subsystem_entropy_curve,
    trotter_circuit,
)
from qcs.core.physics.exact import (
    expectation,
    gibbs_state,
    ground_state,
    level_scan,
    lowest_eigenpairs,
)
from qcs.core.physics.hamiltonian import HamiltonianSpec, build_hamiltonian, transverse_ising


def test_open_two_qubit_ising_matches_analytic_ground_and_gap():
    j, h = 1.3, 0.7
    op = transverse_ising(2, j, h)
    report = ground_state(op)
    expected = -sqrt(j**2 + 4 * h**2)
    assert report.energy == pytest.approx(expected, abs=1e-10)
    assert report.gap == pytest.approx(-j - expected, abs=1e-10)
    assert expectation(op, report.state) == pytest.approx(expected)


@pytest.mark.parametrize("n", range(2, 11))
def test_sparse_matches_dense_ground_energy(n):
    op = transverse_ising(n, 0.81, 0.57, periodic=True)
    dense, _ = lowest_eigenpairs(op, 1, method="dense")
    sparse, _ = lowest_eigenpairs(op, 1, method="sparse")
    np.testing.assert_allclose(sparse, dense, atol=1e-9, rtol=0)


@pytest.mark.parametrize("kind", ("transverse", "cluster", "longitudinal"))
@pytest.mark.parametrize("periodic", (False, True))
def test_builtin_models_are_hermitian(kind, periodic):
    h = build_hamiltonian(HamiltonianSpec(kind, 4, -0.7, 0.4, 0.9, periodic))
    assert np.all((h - h.adjoint()).simplify().coeffs == 0)


def test_paper_axis_conventions_and_periodic_bonds():
    cluster = dict(build_hamiltonian(HamiltonianSpec("cluster", 4, 0.5, 0.2, 1.0, True)).to_list())
    assert cluster["XIXZ"] == -1  # 穿過週期邊界，中心位元是 q0。
    assert cluster["XIIX"] == -0.5
    assert cluster["IIIZ"] == -0.2
    longitudinal = dict(
        build_hamiltonian(HamiltonianSpec("longitudinal", 4, 1.0, 0.7, 1.0)).to_list()
    )
    assert longitudinal["IIZZ"] == -1
    assert longitudinal["IIIX"] == -0.7
    assert longitudinal["IIIZ"] == -1
    assert "ZIIZ" not in longitudinal


def test_custom_latex_and_plain_strings_match_native_sparse_pauli():
    expected = SparsePauliOp(["IZZ", "ZZI", "IIX"], coeffs=[-1, -1, -0.5])
    # 沒有下標的字串最左邊是 q0（介面順序）；SparsePauliOp 的字串最右邊是 q0
    expressions = (r"-Z_0 Z_1 - Z_1 Z_2 - \frac{1}{2}\,X_{0}", "-1*ZZI - 1*IZZ - 0.5*XII")
    for expression in expressions:
        op = build_hamiltonian(HamiltonianSpec("custom", 3, expression=expression))
        np.testing.assert_allclose(op.to_matrix(), expected.to_matrix())
    with pytest.raises(ValueError, match="9"):
        build_hamiltonian(HamiltonianSpec("custom", 3, expression="X_9"))


@pytest.mark.parametrize(
    ("n", "word", "pairs"),
    [
        (100, "ZZ", [(i, i + 1) for i in range(99)]),
        (16, "XX", list(combinations(range(16), 2))),
        (100, "XY", [(i, i + 1) for i in range(99)]),  # 不對稱：X 在編號小的位元，Y 在大的
    ],
    ids=["chain-100", "all-to-all-16", "asymmetric-100"],
)
def test_long_custom_sum_matches_native_sparse_pauli(n, word, pairs):
    """長度上限只看使用者打的字。以前量的是展開後的字串，100 個位元只放得下 18 項。"""
    first, second = word
    expression = " + ".join(f"{k} {first}_{i} {second}_{j}" for k, (i, j) in enumerate(pairs, 1))
    assert len(expression) <= MAX_TEXT
    op = build_hamiltonian(HamiltonianSpec("custom", n, expression=expression), limit=n)
    native = SparsePauliOp.from_sparse_list(
        [(word, pair, k) for k, pair in enumerate(pairs, 1)], num_qubits=n
    )
    assert op.to_list() == native.to_list()
    label = op.to_list()[0][0]
    assert label == "I" * (n - 2) + second + first  # 內部 q0 在最右
    assert bitorder.pauli_to_display(label) == word + "I" * (n - 2)  # 介面 q0 在最左


def test_long_custom_sum_with_latex_coefficients_matches_native_sparse_pauli():
    """係數用 LaTeX 時，以前展開後超過 200 個字就被拒絕，256 個位元連一項都放不下。"""
    terms = [(rf"\frac{{{i + 1}}}{{8}}", (i + 1) / 8, i) for i in range(50)]
    terms += [(r"\sqrt{2}", sqrt(2), 200), (r"\pi", pi, 254)]
    expression = " + ".join(f"{latex} X_{i} Y_{{{i + 1}}}" for latex, _value, i in terms)
    assert len(expression) <= MAX_TEXT
    op = build_hamiltonian(HamiltonianSpec("custom", 256, expression=expression), limit=256)
    native = SparsePauliOp.from_sparse_list(
        [("XY", (i, i + 1), value) for _latex, value, i in terms], num_qubits=256
    )
    assert op.to_list() == native.to_list()


@pytest.mark.parametrize("coefficient", ["", r"\pi "], ids=["plain", "latex"])
@pytest.mark.parametrize("n", [1, 16, 256])
def test_typing_past_the_limit_is_refused_with_the_same_message(n, coefficient):
    fits = coefficient + "+".join(["X_0"] * 498).rjust(MAX_TEXT - len(coefficient))
    assert len(fits) == MAX_TEXT
    build_hamiltonian(HamiltonianSpec("custom", n, expression=fits), limit=n)
    with pytest.raises(ValueError, match=rf"^算式太長了（超過 {MAX_TEXT} 個字）。$"):
        build_hamiltonian(HamiltonianSpec("custom", n, expression=f"{fits} "), limit=n)


def test_unfinished_long_latex_sum_does_not_print_the_expanded_text():
    """打到一半就會驗證。以前的訊息會列出轉換後的整段算式，放寬上限後可能有上萬個字。"""
    expression = "".join(rf"\frac{{1}}{{2}} Z_{i} Z_{i + 1} + " for i in range(50))
    with pytest.raises(ValueError, match="突然結束") as exc:
        build_hamiltonian(HamiltonianSpec("custom", 100, expression=expression), limit=100)
    assert len(str(exc.value)) < 100


def refusal(expression, n=4):
    with pytest.raises(ValueError) as exc:
        build_hamiltonian(HamiltonianSpec("custom", n, expression=expression), limit=n)
    return str(exc.value)


@pytest.mark.parametrize(
    ("language", "message"),
    [
        (
            "zh_TW",
            "看不懂「ab」。Pauli 字串要用大寫的 I、X、Y、Z；可以用的名稱只有 pi 和 sqrt"
            "（第 {} 個字附近）",
        ),
        (
            "en",
            'Cannot understand "ab". Pauli strings use capital I, X, Y, Z; '
            "the only names allowed are pi and sqrt (near character {})",
        ),
    ],
    ids=["zh_TW", "en"],
)
@pytest.mark.parametrize(
    ("n", "expression", "position"),
    [
        (16, "Z_0 Z_1 + ab", 11),
        (100, "Z_0 Z_1 + ab", 11),
        (100, " + ".join(f"0.5 Z_{i} Z_{i + 1}" for i in range(80)) + " + ab", 1262),
    ],
    ids=["short-16", "short-100", "chain-100"],
)
def test_error_position_counts_typed_characters(n, expression, position, language, message):
    """以前數的是展開後的字：100 個位元的 80 項 ZZ 鏈只打了 1263 個字，卻說第 8561 個字。"""
    assert expression[position - 1 :] == "ab"
    set_language(language)
    assert refusal(expression, n) == message.format(position)


@pytest.mark.parametrize(
    ("language", "message"),
    [
        (
            "zh_TW",
            "第 {} 個字「_」不能用。可以用的有：I X Y Z、數字、+ - * /、括號、pi、sqrt。",
        ),
        (
            "en",
            'Character {} "_" cannot be used. '
            "Allowed: I X Y Z, numbers, + - * /, parentheses, pi, sqrt.",
        ),
    ],
    ids=["zh_TW", "en"],
)
def test_half_typed_site_is_reported_where_it_was_typed(language, message):
    """打到 `Z_` 還沒打編號時就會看到這一句。"""
    set_language(language)
    assert refusal("Z_0 Z_1 + Z_") == message.format(12)


# 四個位元都讀得懂的寫法。前面有幾項、怎麼寫，都不能影響後面錯誤的位置
READABLE = [
    "Z_0",
    "0.5X_1 Y_2",
    "−3 Z_{0} * Z_{3}",
    "pi Z_0",
    "ZZII",
    "(1/2)*XYZI",
    r"2 \cdot Y_3",
    r"\frac{1}{2}\,X_{0}",
    r"\sqrt{2}\pi Z_1 Z_2",
    r"\left( Z_0 - 0.5 X_1 \right)",
    r"\frac{Z_0 + \sqrt{\frac{1}{2}} Z_1}{4}",
]
UNREADABLE = [
    "ab",
    "ab X_1",
    "(0.5 + ab) X_1",
    r"\frac{ab}{2} X_1",
    r"\frac{1}{\sqrt{2 ab}} X_1",
    r"\left( X_1 - ab \right)",
    r"\mathrm{ab} X_1",
]


@settings(max_examples=200, deadline=None)
@given(
    before=st.lists(st.sampled_from(READABLE), max_size=5),
    wrong=st.sampled_from(UNREADABLE),
    after=st.lists(st.sampled_from(READABLE), max_size=2),
    blank=st.sampled_from(["", "  ", r"\,"]),
)
def test_error_position_is_exact_for_any_mix_of_notations(before, wrong, after, blank):
    expression = blank + " + ".join([*before, wrong, *after])
    where = f"（第 {expression.index('ab') + 1} 個字附近）"
    assert refusal(expression).endswith(where), expression


@pytest.mark.parametrize(
    ("before", "rest", "message"),
    [
        ("X_0 + ZZII ", "Z_0 Z_1", "多了東西"),
        ("Z_0 Z_1 + ", "ZZ", "「ZZ」有 2 個字"),
        ("Z_0 Z_1 + ", "1.2.3 Z_0", "「1.2.3」不是正確的數字"),
        ("(Z_0 Z_1) ", r"\cdot (X_2)", "不能相乘"),
        ("(Z_0 Z_1)", " X_2", "不能相乘"),
        (r"\frac{1}{2} (Z_0 Z_1)", "X_2", "不能相乘"),
        (r"\left( Z_0 Z_1 \right)", r" \left( X_2 \right)", "不能相乘"),
        ("Z_0 Z_1 + ", r"\theta X_2", "看不懂「theta」"),
        ("Z_0 Z_1 + ", r"\sqrt{-1} X_2", "負數的根號"),
        (r"Z_0 Z_1 + \frac{1", "}{0} X_2", "不能除以 0"),
        (r"Z_0 Z_1 + \frac{1 + ", "}{2} X_2", "不該出現「)」"),
        (r"\frac{1}{2} Z_0 Z_1 + 2", "^3 X_2", "不該出現「*」"),
    ],
    ids=[
        "site-word", "short-word", "number", "cdot", "implied-times", "implied-times-no-space",
        "implied-times-group", "greek", "sqrt", "frac-bar", "closing-brace", "power",
    ],
)  # fmt: skip
def test_error_in_rewritten_text_points_at_what_was_typed(before, rest, message):
    """解析器看到的符號不一定是打的字，例如 `\\frac` 會換成括號和除號。位置要指向換掉的那幾個字。"""
    said = refusal(before + rest)
    assert message in said
    assert said.endswith(f"（第 {len(before) + 1} 個字附近）")


def test_sparse_diagonal_handles_exact_degeneracy():
    op = transverse_ising(11, 0, 0)
    values, vectors = lowest_eigenpairs(op, 3)
    assert np.all(values == 0)
    np.testing.assert_array_equal(vectors.conj().T @ vectors, np.eye(3))


def test_thermal_state_and_field_scan_match_reference():
    op = transverse_ising(4, 0.8, 0.5)
    matrix = op.to_matrix()
    rho = gibbs_state(op, 1.7)
    reference = expm(-1.7 * matrix)
    np.testing.assert_allclose(rho, reference / np.trace(reference), atol=1e-10)
    fields = [0.31, 0.57, 1.08]
    result = level_scan(HamiltonianSpec(qubits=4, J=0.8), "h", fields, 5)
    expected = [np.linalg.eigvalsh(transverse_ising(4, 0.8, h).to_matrix())[:5] for h in fields]
    np.testing.assert_allclose(result, expected, atol=1e-9, rtol=0)


@pytest.mark.parametrize(("order", "ratio"), ((1, 0.5), (2, 0.25)))
def test_trotter_error_order_and_canvas_conversion(order, ratio):
    op = transverse_ising(4, 0.9, 0.61)
    t = 0.8
    exact = expm(-1j * t * op.to_matrix())
    circuits = [trotter_circuit(op, t, steps=s, order=order) for s in (8, 16)]
    matrices = [Operator(circuit).data for circuit in circuits]
    error = [np.linalg.norm(matrix - exact) for matrix in matrices]
    assert error[1] / error[0] == pytest.approx(ratio, rel=0.30)
    model = model_for_trotter(op, t, steps=8, order=order)
    assert model.operations and model.num_qubits == 4
    assert Operator(to_qiskit(model)).equiv(Operator(circuits[0]))


def test_exact_dynamics_and_entropy_curve_match_each_state():
    label = "0000"
    initial = Statevector.from_label(label).data
    spec = HamiltonianSpec(qubits=4, J=0.8)
    op = build_hamiltonian(spec)
    times = np.linspace(0, 1.8, 6)
    states = list(evolution_states(op, initial, times))
    for t, state in zip(times, states, strict=True):
        np.testing.assert_allclose(state, expm(-1j * t * op.to_matrix()) @ initial, atol=1e-10)
        np.testing.assert_allclose(state, evolve_exact(op, initial, t), atol=1e-10)
    entropy = subsystem_entropy_curve(states, (0, 2))
    np.testing.assert_allclose(
        entropy, [entanglement_entropy(s, (0, 2)) for s in states], atol=1e-10
    )
    assert entropy[0] == pytest.approx(0)
    mixed = np.eye(4) / 4
    assert subsystem_entropy_curve([mixed], (0,))[0] == pytest.approx(1)


def test_project_round_trip_and_old_version():
    spec = HamiltonianSpec(kind="custom", qubits=2, expression="-Z_0 Z_1")
    payload = to_dict(Project(CircuitModel(), Experiment(), hamiltonian=spec))
    assert payload["format_version"] == CURRENT_VERSION
    assert from_dict(payload).hamiltonian == spec
    legacy = dict(payload, format_version=6)
    del legacy["hamiltonian"]
    assert from_dict(legacy).hamiltonian is None


@pytest.mark.parametrize("kind", ("transverse", "cluster", "longitudinal"))
def test_sparse_eigenspaces_preserve_degeneracies(kind):
    """週期團簇的前八個能階有重複，單次 eigsh(k=8) 會少算一個方向。"""
    op = build_hamiltonian(HamiltonianSpec(kind, 9, periodic=True))
    expected = np.linalg.eigvalsh(op.to_matrix())[:8]
    energies, states = lowest_eigenpairs(op, 8)
    np.testing.assert_allclose(energies, expected, atol=1e-9, rtol=0)
    np.testing.assert_allclose(states.conj().T @ states, np.eye(8), atol=1e-10, rtol=0)
    np.testing.assert_allclose(op.to_matrix() @ states, states * energies, atol=1e-10, rtol=0)


def test_subsystem_curve_handles_large_pure_side_and_does_not_flip_mixed_sides():
    pure = Statevector.from_label("0" * 16)
    assert subsystem_entropy_curve([pure], tuple(range(15)))[0] == 0
    mixed = np.diag([0.5, 0, 0.5, 0])
    assert subsystem_entropy_curve([mixed], (1,))[0] == pytest.approx(1)
    assert subsystem_entropy_curve([mixed], (0,))[0] == pytest.approx(0)


def test_custom_complex_matrix_preserves_full_degenerate_multiplicity():
    op = build_hamiltonian(HamiltonianSpec("custom", 5, expression=r"\sqrt{2}\,Y_{1}\cdot X_2"))
    values, vectors = lowest_eigenpairs(op, 6, method="sparse")
    np.testing.assert_allclose(values, [-sqrt(2)] * 6, atol=1e-10, rtol=0)
    np.testing.assert_allclose(vectors.conj().T @ vectors, np.eye(6), atol=1e-10, rtol=0)


def test_vqe_can_explicitly_request_larger_operators_without_raising_the_exact_limit():
    spec = HamiltonianSpec("custom", 18, expression=r"\pi\,X_{17}")
    with pytest.raises(ValueError):
        build_hamiltonian(spec)
    op = build_hamiltonian(spec, limit=18)
    assert op.num_qubits == 18 and op.to_list()[0][0] == "X" + 17 * "I"
    assert op.coeffs[0] == pytest.approx(np.pi)
    with pytest.raises(ValueError):
        ground_state(op)


@pytest.mark.parametrize("bad", ("X_0 X_0", "X_9", r"\sum_i X_i", r"\frac{1}{2", "Z_0 / 0"))
def test_custom_invalid_input_shows_readable_errors(bad):
    with pytest.raises(ValueError) as exc:
        build_hamiltonian(HamiltonianSpec("custom", 2, expression=bad))
    assert str(exc.value) and "Traceback" not in str(exc.value) and "Error:" not in str(exc.value)


def test_v6_file_keeps_its_inspector_and_opens_as_a_modelless_project(tmp_path):
    from pathlib import Path

    from qcs.core.io.project import load_project, save_project

    old = Path(__file__).resolve().parents[1] / "data" / "projects" / "v6_inspector.qcs"
    project = load_project(old)
    assert project.hamiltonian is None and len(project.inspector.breakpoints) == 1
    assert [op.gate for op in project.model.operations] == ["h", "cx"]
    path = tmp_path / "converted.qcs"
    save_project(path, project)
    assert load_project(path).inspector == project.inspector


def test_invalid_model_load_is_atomic_and_recovery_restores_the_spec(ctx, paths):
    import json

    from qcs.app.edits import AddOperation
    from qcs.app.physics_model import model_of
    from qcs.app.project import current_project, new_project, open_project_from
    from qcs.app.recovery import RecoveryStore, restore_into
    from qcs.core.io.migrations import FormatError

    ctx.document.execute(AddOperation("h", (0,)))
    spec = HamiltonianSpec("custom", 3, expression=r"Y_0 X_1 - \frac{1}{2}\,Z_2")
    model_of(ctx).set(spec)
    before = ctx.document.model.snapshot()
    payload = to_dict(current_project(ctx))
    payload["hamiltonian"]["qubits"] = 19
    path = paths.data / "invalid-model.qcs"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(FormatError):
        open_project_from(ctx, path)
    assert ctx.document.dirty and model_of(ctx).spec == spec
    assert ctx.document.model.snapshot() == before
    recovery = RecoveryStore(paths.recovery_dir)
    recovery.write(ctx)
    new_project(ctx)
    assert model_of(ctx).spec is None
    restore_into(ctx, recovery.read())
    assert model_of(ctx).spec == spec and ctx.document.dirty
    assert ctx.document.model.snapshot() == before


def test_exact_dynamics_only_evolves_the_time_between_samples(monkeypatch):
    """每個時間點都從 t = 0 重算的話，201 個點總共要走 100 倍的時間。"""
    import scipy.sparse.linalg as sla

    op = build_hamiltonian(HamiltonianSpec(qubits=4, J=0.8))
    one = np.abs(1j * op.to_matrix()).sum(axis=0).max()
    walked = []
    real = sla.expm_multiply

    def counted(matrix, state):
        walked.append(abs(matrix).sum(axis=0).max() / one)
        return real(matrix, state)

    monkeypatch.setattr(sla, "expm_multiply", counted)
    initial = Statevector.from_label("1000").data
    states = list(evolution_states(op, initial, np.linspace(0, 5, 201)))
    assert sum(walked) == pytest.approx(5.0)
    np.testing.assert_allclose(states[-1], expm(-5j * op.to_matrix()) @ initial, atol=1e-12)


def test_exact_dynamics_accepts_times_in_any_order():
    op = build_hamiltonian(HamiltonianSpec(qubits=3, J=0.8))
    initial = Statevector.from_label("100").data
    times = [2.0, 0.0, 2.1, -1.5, -1.5, 0.1]
    states = evolution_states(op, initial, times)
    for t in times:
        state = next(states)
        np.testing.assert_allclose(state, expm(-1j * t * op.to_matrix()) @ initial, atol=1e-12)
        state[:] = 0  # 拿到的人改了它，也不能影響下一個時間點


@pytest.mark.parametrize("kind", ("scan", "entropy"))
def test_service_bounds_sample_count_before_allocating(kind):
    from qcs.core.physics.service import ModelRequest, calculate

    with pytest.raises(ValueError):
        calculate(ModelRequest(HamiltonianSpec(), kind, samples=202))


@pytest.mark.parametrize("method", ("lie", "suzuki"))
def test_zero_time_trotter_checks_parameters_before_yielding_independent_states(method):
    initial = np.array([1.0, 0.0], dtype=complex)
    op = SparsePauliOp("X")
    with pytest.raises(ValueError):
        next(evolution_states(op, initial, [0.0], method=method, steps=0))
    with pytest.raises(ValueError):
        next(evolution_states(1j * op, initial, [0.0, 0.1], method=method))
    first, second = evolution_states(op, initial, [0.0, 0.0], method=method)
    np.testing.assert_array_equal(first, initial)
    first[0] = 0
    np.testing.assert_array_equal(initial, [1, 0])
    np.testing.assert_array_equal(second, [1, 0])
