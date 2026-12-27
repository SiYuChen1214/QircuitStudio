"""大型模型獨立於畫布。只在第 8 版無法表示模型時才寫入第 9 版。"""

from pathlib import Path

import pytest

from qcs.core.io.migrations import FormatError, migrate
from qcs.core.io.project import Project, from_dict, load_project, save_project, to_dict
from qcs.core.model.circuit import CircuitModel
from qcs.core.model.experiment import Experiment
from qcs.core.physics.hamiltonian import HamiltonianSpec, build_hamiltonian


def test_version_8_preserves_q0_left_and_stays_readable_by_older_studio():
    data = Path(__file__).resolve().parents[1] / "data" / "projects"
    project = load_project(data / "v8_hamiltonian.qcs")
    assert project.hamiltonian.expression == "-ZI + 0.5*X_1"
    assert project.model.operations[0].qubits == (0,)
    assert project.experiment.shots == 337
    assert to_dict(project)["format_version"] == 8


@pytest.mark.parametrize("size", [None, 1, 16, 17, 100, 256])
def test_only_a_large_model_needs_version_9(size):
    spec = HamiltonianSpec("cluster", size, g=0.7, periodic=True) if size else None
    project = Project(CircuitModel(num_qubits=30), Experiment(), hamiltonian=spec)
    payload = to_dict(project)
    restored = from_dict(payload)
    assert restored.hamiltonian == spec
    assert restored.model.num_qubits == 30
    if not size or size <= 16:
        assert payload["format_version"] == 8
        assert migrate(payload, current=8) == payload
    else:
        assert payload["format_version"] == 9
        with pytest.raises(FormatError, match="請更新"):
            migrate(payload, current=8)
        with pytest.raises(ValueError):
            build_hamiltonian(restored.hamiltonian)


@pytest.mark.parametrize(("version", "size"), [(8, 17), (8, 100), (9, 257), (9, 0), (9, True)])
def test_large_model_cannot_bypass_the_declared_format_or_size_limits(version, size):
    data = to_dict(Project(CircuitModel(), Experiment()))
    data.update(format_version=version, hamiltonian={"kind": "transverse", "qubits": size})
    with pytest.raises(FormatError):
        from_dict(data)


def test_invalid_large_model_cannot_replace_a_saved_file(tmp_path):
    path = tmp_path / "keep.qcs"
    path.write_bytes(b"keep the old project")
    oversized = HamiltonianSpec(qubits=257)
    with pytest.raises(ValueError):
        save_project(path, Project(CircuitModel(), Experiment(), hamiltonian=oversized))
    assert path.read_bytes() == b"keep the old project"
