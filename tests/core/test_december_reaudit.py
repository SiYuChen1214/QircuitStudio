import numpy as np
import pytest

from qcs.core.analysis.pauli_expr import pauli_expectation
from qcs.core.io.project import FormatError, Project, from_dict, to_dict
from qcs.core.model import CircuitModel, Experiment


@pytest.mark.parametrize("density", [False, True])
@pytest.mark.parametrize(
    "text,mean,var",
    [
        ("1e10*Z + X", 1e10, 1.0),
        ("1e16*Z + Z - 1e16*Z", 1.0, 0.0),
        ("1e16*X + X - 1e16*X", 0.0, 1.0),
    ],
)
def test_pauli_dynamic_range(density, text, mean, var):
    psi = np.array([1.0, 0.0])
    result = pauli_expectation(np.outer(psi, psi) if density else psi, text, 1)
    assert result.value == pytest.approx(mean, abs=1e-12)
    assert result.variance == pytest.approx(var, abs=1e-12)


@pytest.mark.parametrize(
    "field,value",
    [
        ("qubits", [0.9]),
        ("qubits", [True]),
        ("clbits", [0.5]),
        ("id", 1.25),
        ("num_qubits", 2.2),
        ("shots", 4.7),
        ("seed", False),
        ("col", 1.5),
    ],
)
def test_project_does_not_silently_round_indices(field, value):
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("measure", (0,), clbits=(0,)))
    data = to_dict(Project(model, Experiment()))
    circuit = data["circuit"]
    target = (
        data["experiment"]
        if field in ("shots", "seed")
        else (circuit if field == "num_qubits" else circuit["operations"][0])
    )
    target[field] = value
    with pytest.raises(FormatError):
        from_dict(data)


def test_complex_result_in_real_angle_is_a_field_error():
    from qcs.core.expr import ExprError, evaluate, evaluate_complex

    with pytest.raises(ExprError):
        evaluate("(-1)**0.5")
    assert evaluate_complex("(-1)**0.5") == pytest.approx(1j)


def test_complex_branch_cut_is_independent_of_unary_minus():
    from qcs.core.expr import evaluate_complex as e

    for arg in ("-1", "0-1", "-2/2"):
        assert e(f"sqrt({arg})") == pytest.approx(1j)
        assert e(f"log({arg})") == pytest.approx(np.pi * 1j)
    assert e("sqrt(-1-1e-9i)").imag < 0


def test_save_leaves_unrelated_sibling_intact(tmp_path):
    from qcs.core.io.project import save_project

    sibling = tmp_path / "a.qcs.tmp"
    sibling.write_bytes(b"other work")
    save_project(tmp_path / "a.qcs", Project(CircuitModel(), Experiment()))
    assert sibling.read_bytes() == b"other work"


def test_replace_failure_removes_only_own_temp(tmp_path, monkeypatch):
    from qcs.core.io.project import save_project

    def fail(*args):
        raise PermissionError("locked")

    path = tmp_path / "a.qcs"
    path.write_bytes(b"old")
    monkeypatch.setattr("qcs.core.io.project.os.replace", fail)
    with pytest.raises(PermissionError):
        save_project(path, Project(CircuitModel(), Experiment()))
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == b"old"


@pytest.mark.parametrize("bad", ["false", 0, None])
def test_noise_enabled_requires_boolean(bad):
    from qcs.core.noise.profile_io import profile_from_dict, rule_from_dict

    with pytest.raises(ValueError):
        profile_from_dict({"enabled": bad})
    with pytest.raises(ValueError):
        rule_from_dict({"channel": "bit_flip", "params": {"p": 0.1}, "enabled": bad})


@pytest.mark.parametrize("bad", [[0.9], [False], "0"])
def test_noise_targets_require_integer_list(bad):
    from qcs.core.noise.profile_io import rule_from_dict

    with pytest.raises(ValueError):
        rule_from_dict({"channel": "bit_flip", "params": {"p": 0.1}, "qubits": bad})


def test_overlapping_saves_publish_a_complete_project(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from qcs.core.io.project import load_project, save_project

    path = tmp_path / "shared.qcs"

    def write(seed):
        save_project(path, Project(CircuitModel(), Experiment(seed=seed)))

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(write, range(40)))
    assert load_project(path).experiment.seed in range(40)
    assert list(tmp_path.iterdir()) == [path]
