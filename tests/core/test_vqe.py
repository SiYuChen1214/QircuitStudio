"""變分法、原生參數範本與可重現的最佳化。"""

import numpy as np
import pytest
from qiskit.quantum_info import SparsePauliOp, Statevector

from qcs.core.convert import to_qiskit
from qcs.core.io.project import Project, load_project, save_project
from qcs.core.io.qasm import from_qasm, to_qasm3
from qcs.core.model.experiment import Experiment
from qcs.core.physics import exact
from qcs.core.physics.hamiltonian import HamiltonianSpec, build_hamiltonian, transverse_ising
from qcs.core.templates import TEMPLATES
from qcs.core.vqe import solver
from qcs.core.vqe.ansatz import make_ansatz
from qcs.core.vqe.solver import VqeCancelled, VqeInput, VqeRequest, run_vqe, run_vqe_input


@pytest.mark.parametrize("kind,gate,parameter", [("hea", "cz", "theta"), ("hva", "rzz", "gamma")])
def test_variational_templates_keep_symbols_on_canvas_and_in_qasm(kind, gate, parameter):
    model = TEMPLATES.get(f"vqe.{kind}").build({"n": 4, "vqe_depth": 2})
    assert model.num_qubits == 4 and model.variables
    assert sum(op.gate == gate for op in model.operations) == 6
    assert f"input float[64] {parameter}" in to_qasm3(model)
    assert all(model.param_values(op) == [0.0] for op in model.operations if op.params)


@pytest.mark.parametrize("kind", ["hea", "hva"])
def test_random_vqe_expectation_never_beats_exact_ground_energy(kind):
    op = transverse_ising(4)
    exact_value = exact.ground_energy(op)
    model = make_ansatz(kind, 4, 2)
    rng = np.random.default_rng(77)
    for _ in range(20):
        for name in model.variables:
            model.variables[name] = float(rng.normal())
        value = Statevector.from_instruction(to_qiskit(model)).expectation_value(op).real
        assert value >= exact_value - 1e-9


def test_ising_n4_hva_converges_to_roadmap_error_and_repeats_exactly():
    op = transverse_ising(4)
    request = VqeRequest(op, depth=3, starts=4, seed=7)
    first, second = run_vqe(request), run_vqe(request)
    assert first == second
    native = float(np.linalg.eigvalsh(op.to_matrix())[0])
    assert first.exact_energy == pytest.approx(native, abs=1e-10)
    assert first.energy >= native - 1e-9
    assert first.absolute_error == pytest.approx(abs(first.energy - native), abs=1e-10)
    assert first.relative_error < 1e-3
    assert all(a >= b for a, b in zip(first.history, first.history[1:], strict=False))
    assert first.evaluations == len(first.history)


def test_cobyla_matches_one_qubit_z_ground_state():
    result = run_vqe(VqeRequest(SparsePauliOp("Z"), kind="hea", depth=1, method="COBYLA"))
    assert result.energy == pytest.approx(-1.0, abs=1e-9)
    assert result.exact_energy == -1.0


def test_work_budget_is_enforced_during_optimizer_evaluations():
    request = VqeRequest(
        transverse_ising(4), starts=2, evaluations_per_start=2, compare_exact=False
    )
    result = run_vqe(request)
    assert result.evaluations == 4
    assert result.exact_energy is None


def test_exact_above_limit_is_skipped_without_losing_vqe(monkeypatch):
    monkeypatch.setattr(exact, "MAX_SPARSE_QUBITS", 2)
    result = run_vqe(VqeRequest(transverse_ising(3), starts=1, evaluations_per_start=3))
    assert result.evaluations == 3
    assert result.exact_energy is result.absolute_error is result.relative_error is None


def test_cancel_stops_after_progress_and_partial_progress_was_delivered():
    seen = []
    with pytest.raises(VqeCancelled):
        run_vqe(
            VqeRequest(transverse_ising(4), starts=1, evaluations_per_start=5),
            progress=lambda fraction, message: seen.append((fraction, message)),
            cancelled=lambda: len(seen) >= 2,
        )
    assert 0 < seen[0][0] < seen[1][0] < 1


@pytest.mark.parametrize("coeff", [1j, float("inf"), float("nan")])
def test_rejects_invalid_hamiltonian(coeff):
    with pytest.raises(ValueError):
        run_vqe(VqeRequest(SparsePauliOp("Z", coeffs=[coeff])))


@pytest.mark.parametrize("kind", ["hea", "hva"])
def test_parameter_names_survive_project_and_qasm_roundtrips(tmp_path, kind):
    # 超過 9 層會有字典序與數字順序不同的參數名稱，不能只靠陣列順序對應。
    spec = HamiltonianSpec(qubits=3, periodic=True)
    operator = build_hamiltonian(spec)
    req = VqeRequest(
        operator, kind=kind, depth=11, periodic=True, starts=1, evaluations_per_start=3
    )
    result = run_vqe(req)
    model = make_ansatz(kind, 3, 11, periodic=True)
    model.variables.update(dict(result.parameters))
    path = tmp_path / "variational.qcs"
    save_project(path, Project(model, Experiment(), hamiltonian=spec))
    project = load_project(path)
    assert project.hamiltonian == spec
    assert project.model.variables == dict(result.parameters)
    imported = from_qasm(to_qasm3(model)).model
    assert imported.variables.keys() == model.variables.keys()
    imported.variables.update(model.variables)
    for bound in (project.model, imported):
        state = Statevector.from_instruction(to_qiskit(bound, for_state=True))
        assert state.expectation_value(operator).real == pytest.approx(result.energy, abs=1e-12)


@pytest.mark.parametrize("label", ["IX", "XX", "ZZ"])
def test_degenerate_zero_reference_has_no_relative_error(label):
    operator = SparsePauliOp.from_list([("II", 1), (label, -1)])
    result = run_vqe(VqeRequest(operator, kind="hea", starts=1, evaluations_per_start=3))
    assert abs(result.exact_energy) < 1e-14
    assert result.absolute_error == abs(result.energy - result.exact_energy)
    assert result.relative_error is None


@pytest.mark.parametrize("factor", [1e-25, 1.0, 1e10])
def test_energy_units_do_not_change_the_optimizer_or_hide_a_tiny_reference(factor):
    operator = SparsePauliOp("Z", coeffs=[factor])
    result = run_vqe(VqeRequest(operator, kind="hea", depth=1, starts=1))
    assert result.energy / factor == pytest.approx(-1, abs=1e-10)
    assert result.relative_error is not None and result.relative_error < 1e-10


def test_vqe_input_uses_the_same_operator_as_the_model_and_allows_18_qubits(monkeypatch):
    # 只攔截昂貴的迴圈；兩條路都真的建立 SparsePauliOp。
    monkeypatch.setattr(solver, "run_vqe", lambda request, **kw: request)
    source = HamiltonianSpec("longitudinal", 3, J=2.0, h=0.5, g=0.1, periodic=True)
    project = run_vqe_input(VqeInput(2, 0, 0, expression="ZZ", project_spec=source))
    assert project.operator == build_hamiltonian(source) and project.periodic
    custom = run_vqe_input(VqeInput(2, 0, 0, expression="−Z_0 Z_1 - 0.5 X_0"))
    assert custom.operator == SparsePauliOp.from_list([("ZZ", -1), ("IX", -0.5)])
    large = run_vqe_input(VqeInput(18, 1.0, 1.0))
    assert large.operator.num_qubits == 18 and len(large.operator) == 35
    with pytest.raises(ValueError):
        run_vqe_input(VqeInput(19, 1.0, 1.0))


@pytest.mark.parametrize("key, bad", [("starts", 1.5), ("evaluations_per_start", True)])
def test_invalid_work_budget_rejected_before_optimization(key, bad):
    with pytest.raises(ValueError):
        run_vqe(VqeRequest(SparsePauliOp("Z"), **{key: bad}))


@pytest.mark.parametrize("shift", [1e8, -1e8])
def test_identity_shift_does_not_flatten_gradient_or_change_optimum(shift):
    operator = SparsePauliOp.from_list([("I", shift), ("Z", 1.0)])
    result = run_vqe(VqeRequest(operator, kind="hea", depth=1, starts=1))
    assert result.energy == result.exact_energy == shift - 1
    assert result.relative_error == result.absolute_error == 0.0
    assert result.history[-1] == shift - 1


@pytest.mark.parametrize("constant", [0.0, 1e10, -1e10])
def test_all_states_have_exactly_the_same_energy_for_identity(constant):
    operator = SparsePauliOp("II", coeffs=[constant])
    request = VqeRequest(operator, kind="hva", depth=3, starts=1, evaluations_per_start=10)
    result = run_vqe(request)
    assert result.energy == result.exact_energy == constant
    assert set(result.history) == {constant}
    assert result.relative_error == (0.0 if constant else None)


@pytest.mark.parametrize("shift,field", [(1e17, 1.0), (-1e17, 1.0), (1.0, 1e-20)])
def test_vqe_reports_difference_before_rounding_offset_energies(shift, field):
    # 一位元 HVA 只會在 |+⟩ 上做 RX。故期望值是 shift，基態是 shift - field。
    op = SparsePauliOp.from_list([("I", shift), ("Z", field)])
    result = run_vqe(VqeRequest(op, kind="hva", depth=1, starts=1, evaluations_per_start=3))
    assert result.energy == result.exact_energy == shift  # binary64 無法區分絕對能量。
    assert result.absolute_error == pytest.approx(field, abs=0, rel=1e-12)
    assert result.energy_difference == pytest.approx(field, abs=0, rel=1e-12)
    assert result.relative_error == pytest.approx(field / abs(shift), abs=0, rel=1e-12)
