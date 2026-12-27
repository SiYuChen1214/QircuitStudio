"""從本徵向量、非連續切片或錯位的緩衝區計算 Pauli 期望值。"""

import numpy as np
import pytest
from qiskit.quantum_info import DensityMatrix, Pauli, SparsePauliOp, Statevector

from qcs.app.info_report import build_report
from qcs.core.analysis.bloch import bloch_vectors
from qcs.core.analysis.info import as_density, as_statevector
from qcs.core.analysis.pauli_expr import pauli_expectation
from qcs.core.physics.exact import expectation, ground_state

pytestmark = pytest.mark.reference

# q0 = |1>、q1 = |+y>，方便檢查實部、虛部和位元順序。
PSI = np.array([0, 1, 0, 1j]) / np.sqrt(2)


def unaligned(data):
    buf = bytearray(data.nbytes + 1)
    view = np.ndarray(data.shape, dtype=complex, buffer=buf, offset=1, order="F")
    view[...] = data
    assert not view.flags.aligned
    return view


def test_sparse_diagonal_ground_state_can_be_measured():
    op = SparsePauliOp("ZIIIIIIII")
    ground = ground_state(op)
    assert ground.energy == pytest.approx(-1.0)
    assert expectation(op, ground.state) == pytest.approx(ground.energy)
    assert Statevector(ground.state).expectation_value(op) == pytest.approx(ground.energy)


@pytest.mark.parametrize("wrapped", [False, True])
@pytest.mark.parametrize("layout", ["column", "reversed", "unaligned", "density"])
def test_pauli_expectations_preserve_layout_and_bit_order(layout, wrapped):
    if layout == "density":
        data = unaligned(np.outer(PSI, PSI.conj()))
        state = DensityMatrix(data) if wrapped else data
    else:
        data = {
            "column": np.column_stack((PSI, PSI))[:, 1],
            "reversed": PSI[::-1].copy()[::-1],
            "unaligned": unaligned(PSI),
        }[layout]
        state = Statevector(data) if wrapped else data
    before = data.copy()
    assert expectation(SparsePauliOp("IZ"), state) == pytest.approx(-1.0)
    result = pauli_expectation(state, "ZI + 0.5*IX", 2)
    assert result.value == pytest.approx(-1.0)
    assert result.variance == pytest.approx(0.25)
    report = build_report(state, pauli_text="IY")
    assert report.pauli.value == pytest.approx(1.0)
    np.testing.assert_array_equal(data, before)


def test_bloch_vectors_accept_unaligned_data():
    np.testing.assert_allclose(bloch_vectors(unaligned(PSI)), [(0, 0, -1), (0, 1, 0)], atol=1e-12)


def test_recovered_pure_vector_can_be_measured_by_qiskit():
    state = as_statevector(DensityMatrix(Statevector(PSI)))
    assert state.expectation_value(Pauli("YI")) == pytest.approx(1.0)


def test_ready_qiskit_inputs_are_reused_and_custom_dimensions_survive_a_copy():
    vector = Statevector(PSI)
    rho = DensityMatrix(vector)
    assert as_statevector(vector) is vector
    assert as_density(rho) is rho
    assert as_statevector(Statevector(unaligned(PSI), dims=(4,))).dims() == (4,)
    assert as_density(DensityMatrix(unaligned(rho.data), dims=(4,))).dims() == (4,)
