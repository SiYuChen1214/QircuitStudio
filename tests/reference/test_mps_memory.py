"""Aer 執行時另有自己的記憶體檢查，而且不看鍵維度上限。有上限的 MPS 不能被它擋下來，計數也不能改變。"""

from __future__ import annotations

import pytest
from qiskit import transpile

from qcs.core.sim.backends import MPS_BACKEND, SAMPLING_BACKENDS
from qcs.core.sim.service import run_simulation
from qcs.core.sim.truncation import estimate_mps_fidelity
from tests.reference.test_mps_truncation import (
    SEED,
    native_circuit,
    native_simulator,
    request_for,
)

pytestmark = pytest.mark.reference

BACKEND = SAMPLING_BACKENDS.get(MPS_BACKEND)


def layered(gate: str, qubits: int, layers: int) -> list[tuple[str, tuple, tuple]]:
    """相鄰的位元兩兩配對，一層一層錯開。角度小，糾纏很弱。"""
    return [
        (gate, (q, q + 1), (0.1,))
        for layer in range(layers)
        for q in range(layer % 2, qubits - 1, 2)
    ]


@pytest.mark.parametrize("gate", ["rxx", "crx"])
def test_deep_30_qubit_circuits_are_not_refused(gate: str) -> None:
    """Aer 當作這些閘每套用一次，鍵維度就可能加倍：這兩個電路估到 983,047 MB，實際只要幾十 MB。"""
    request = request_for(30, layered(gate, 30, 30), noise=True, shots=50)
    counts = run_simulation(request).bases["Z"]
    assert sum(counts.ideal_counts.values()) == sum(counts.noisy_counts.values()) == 50
    assert estimate_mps_fidelity(request, BACKEND.aer_options).ideal == pytest.approx(1)


@pytest.mark.parametrize("qubits", [4, 12])
def test_noisy_counts_are_the_same_as_plain_aer(qubits: int) -> None:
    """上限設得太大時，Aer 換算成 32 位元整數會溢位，這種小電路就一次都不會取樣。"""
    qc = native_circuit(qubits, layered("rxx", qubits, 4))
    qc.measure_all()
    aer = native_simulator("matrix_product_state", noise=True, limit=64)
    compiled = transpile(qc, aer, optimization_level=0)
    expected = aer.run(compiled, shots=2000, seed_simulator=SEED).result().get_counts()
    assert BACKEND.run_counts(qc, 2000, SEED, aer.options.noise_model) == expected
