"""獨立驗證：不拿本程式（或 Qiskit）的實作和自己比。

- 每一種閘：手寫教科書矩陣（「列在前面的位元＝張量積的第一個因子」，所以 CX 的第一個位元是控制），
  用 numpy 依 little-endian（q0 是最低位）獨立模擬，和本程式的結果比對（容許整體相位，相對相位必須一致）。
- 相位閘的確切振幅、GHZ 的約化態、雜訊的語意（讀取錯誤不進入狀態演化、理想模擬不受雜訊設定影響、
  雜訊只作用在閘所在的位元、同一個種子結果可重現）。
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from qcs.core.analysis import bloch_info, bloch_vectors
from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from qcs.core.sim import SimRequest, compute_statevector, run_simulation

pytestmark = pytest.mark.reference

I2 = np.eye(2, dtype=complex)
X = np.array([[0, 1], [1, 0]], dtype=complex)
Y = np.array([[0, -1j], [1j, 0]], dtype=complex)
Z = np.diag([1, -1]).astype(complex)
H = np.array([[1, 1], [1, -1]], dtype=complex) / math.sqrt(2)
S = np.diag([1, 1j])
T = np.diag([1, np.exp(1j * math.pi / 4)])
SX = 0.5 * np.array([[1 + 1j, 1 - 1j], [1 - 1j, 1 + 1j]])


def rx(t):
    c, s = math.cos(t / 2), math.sin(t / 2)
    return np.array([[c, -1j * s], [-1j * s, c]])


def ry(t):
    c, s = math.cos(t / 2), math.sin(t / 2)
    return np.array([[c, -s], [s, c]], dtype=complex)


def rz(t):
    return np.diag([np.exp(-1j * t / 2), np.exp(1j * t / 2)])


def phase(t):
    return np.diag([1, np.exp(1j * t)])


def u(t, p, lam):
    c, s = math.cos(t / 2), math.sin(t / 2)
    return np.array([[c, -np.exp(1j * lam) * s], [np.exp(1j * p) * s, np.exp(1j * (p + lam)) * c]])


def controlled(m, controls: int = 1):
    """前 controls 個位元都是 1 時才作用 m（控制位元列在前面）。"""
    k = int(round(math.log2(m.shape[0])))
    dim = 2 ** (controls + k)
    out = np.eye(dim, dtype=complex)
    out[dim - m.shape[0] :, dim - m.shape[0] :] = m
    return out


def expm_pauli(p, t):
    """exp(-i t/2 P)，P 是 Pauli 的張量積（P² = I）。"""
    return math.cos(t / 2) * np.eye(p.shape[0]) - 1j * math.sin(t / 2) * p


SWAP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=complex)
ISWAP = np.array([[1, 0, 0, 0], [0, 0, 1j, 0], [0, 1j, 0, 0], [0, 0, 0, 1]], dtype=complex)
# ECR = (X⊗I − Y⊗X)/√2，第一個因子作用在第一個位元（Qiskit 文件寫成 (IX − XY)/√2，那是 q1⊗q0 的寫法）
ECR = (np.kron(X, I2) - np.kron(Y, X)) / math.sqrt(2)

THETA = 0.731  # 隨便取、不是特殊角，避免巧合
PHI, LAM = -1.21, 2.05

TEXTBOOK = {
    "h": H, "x": X, "y": Y, "z": Z, "id": I2, "s": S, "sdg": S.conj().T, "t": T,
    "tdg": T.conj().T, "sx": SX, "sxdg": SX.conj().T,
    "rx": rx(THETA), "ry": ry(THETA), "rz": rz(THETA), "p": phase(THETA), "u": u(THETA, PHI, LAM),
    "cx": controlled(X), "cy": controlled(Y), "cz": controlled(Z), "ch": controlled(H),
    "swap": SWAP, "iswap": ISWAP, "ecr": ECR,
    "crx": controlled(rx(THETA)), "cry": controlled(ry(THETA)), "crz": controlled(rz(THETA)),
    "cp": controlled(phase(THETA)),
    "rxx": expm_pauli(np.kron(X, X), THETA), "ryy": expm_pauli(np.kron(Y, Y), THETA),
    "rzz": expm_pauli(np.kron(Z, Z), THETA),
    "ccx": controlled(X, 2), "cswap": controlled(SWAP, 1), "c3x": controlled(X, 3),
}  # fmt: skip
PARAMS = {"rx": 1, "ry": 1, "rz": 1, "p": 1, "crx": 1, "cry": 1, "crz": 1, "cp": 1, "rxx": 1}
PARAMS.update({"ryy": 1, "rzz": 1, "u": 3})


def apply(state: np.ndarray, matrix: np.ndarray, qubits: tuple[int, ...], n: int) -> np.ndarray:
    """獨立的模擬：把 matrix 作用在 qubits 上（qubits[0] 是張量積的第一個因子）。
    狀態向量是 little-endian：q 對應的張量軸是 n-1-q。"""
    k = len(qubits)
    psi = state.reshape([2] * n)
    axes = [n - 1 - q for q in qubits]
    gate = matrix.reshape([2] * (2 * k))
    psi = np.tensordot(gate, psi, axes=(list(range(k, 2 * k)), axes))
    # tensordot 把作用過的 k 個軸放在最前面（順序同 axes），其他軸保持原本的相對順序：放回原位
    return np.moveaxis(psi, list(range(k)), axes).reshape(-1)


def apply_brute_force(state: np.ndarray, matrix: np.ndarray, qubits, n: int) -> np.ndarray:
    """第二種、最笨的方法：逐一走過每個基底態。用來驗證 apply 本身沒寫錯。"""
    k = len(qubits)
    out = np.zeros_like(state)
    for idx in range(2**n):
        bits = [(idx >> q) & 1 for q in range(n)]
        col = 0
        for q in qubits:
            col = col * 2 + bits[q]
        for row in range(2**k):
            new_bits = list(bits)
            for j, q in enumerate(qubits):
                new_bits[q] = (row >> (k - 1 - j)) & 1
            out[sum(b << q for q, b in enumerate(new_bits))] += matrix[row, col] * state[idx]
    return out


def prepare(model: CircuitModel) -> list[tuple[np.ndarray, tuple[int, ...]]]:
    """先把位元準備成一個「各位元都不一樣、而且糾纏」的狀態，閘的方向與相對相位才測得出來。"""
    steps = [
        ("ry", (0,), "0.7", ry(0.7)),
        ("ry", (1,), "1.1", ry(1.1)),
        ("ry", (2,), "-0.4", ry(-0.4)),
    ]
    steps += [("rz", (1,), "0.9", rz(0.9)), ("cx", (0, 2), None, controlled(X))]
    steps += [("ry", (3,), "2.3", ry(2.3)), ("cx", (3, 1), None, controlled(X))]
    out = []
    for gate, qubits, param, matrix in steps:
        params = (param,) if param else ()
        model.operations.append(model.new_operation(gate, qubits, params))
        out.append((matrix, qubits))
    return out


PLACEMENTS = {1: [(2,)], 2: [(2, 0), (1, 3)], 3: [(2, 0, 3), (3, 1, 0)], 4: [(1, 3, 0, 2)]}


@pytest.mark.parametrize("gate", sorted(TEXTBOOK))
def test_every_gate_matches_an_independent_textbook_simulation(gate) -> None:
    matrix = TEXTBOOK[gate]
    k = int(round(math.log2(matrix.shape[0])))
    for qubits in PLACEMENTS[k]:
        n = 4
        model = CircuitModel(num_qubits=n)
        steps = prepare(model)
        params = {1: (repr(THETA),), 3: (repr(THETA), repr(PHI), repr(LAM))}.get(
            PARAMS.get(gate, 0), ()
        )
        model.operations.append(model.new_operation(gate, qubits, params))
        ours = compute_statevector(model.snapshot())
        expected = np.zeros(2**n, dtype=complex)
        expected[0] = 1
        for m, q in [*steps, (matrix, qubits)]:
            expected = apply(expected, m, q, n)
        overlap = abs(np.vdot(expected, ours))
        assert overlap == pytest.approx(1.0, abs=1e-10), (gate, qubits, overlap)


def test_the_independent_simulator_agrees_with_brute_force_for_every_placement() -> None:
    """參考實作本身也要驗證：tensordot 版本和逐一走基底態的版本，對每個閘的每種位元排列都一致。"""
    import itertools

    rng = np.random.default_rng(3)
    n = 4
    state = rng.normal(size=16) + 1j * rng.normal(size=16)
    for gate, matrix in TEXTBOOK.items():
        k = int(round(math.log2(matrix.shape[0])))
        for qubits in itertools.permutations(range(n), k):
            np.testing.assert_allclose(
                apply(state, matrix, qubits, n),
                apply_brute_force(state, matrix, qubits, n),
                atol=1e-12,
                err_msg=f"{gate} {qubits}",
            )


def test_the_independent_simulator_itself_uses_little_endian() -> None:
    """自我檢查：X 作用在 q0 → 索引 1（|0…01⟩）；CX(0,1) 的 0 是控制。"""
    state = np.zeros(4, dtype=complex)
    state[0] = 1
    state = apply(state, X, (0,), 2)
    assert state[1] == 1
    state = apply(state, controlled(X), (0, 1), 2)
    assert state[3] == 1


# ── 相位閘：確切的振幅與相位（不容許整體相位，因為 S、T、Z、P 的矩陣本身沒有整體相位）──
@pytest.mark.parametrize(
    ("gate", "params", "phase_of_one"),
    [
        ("s", (), math.pi / 2),
        ("t", (), math.pi / 4),
        ("z", (), math.pi),
        ("p", ("0.6",), 0.6),
        ("p", ("-2.4",), -2.4),
    ],
)
def test_h_then_a_phase_gate_gives_the_textbook_amplitudes(gate, params, phase_of_one) -> None:
    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("h", (0,)))
    model.operations.append(model.new_operation(gate, (0,), params))
    state = compute_statevector(model.snapshot())
    expected = np.array([1, np.exp(1j * phase_of_one)]) / math.sqrt(2)
    np.testing.assert_allclose(state, expected, atol=1e-12)
    assert np.sum(np.abs(state) ** 2) == pytest.approx(1.0, abs=1e-12)  # 正規化
    rel = np.angle(state[1] / state[0])  # 相對相位
    assert math.remainder(rel - phase_of_one, 2 * math.pi) == pytest.approx(0.0, abs=1e-12)


def test_ghz_qubits_are_maximally_mixed() -> None:
    model = CircuitModel(num_qubits=3)
    for gate, qubits in (("h", (0,)), ("cx", (0, 1)), ("cx", (1, 2))):
        model.operations.append(model.new_operation(gate, qubits))
    state = compute_statevector(model.snapshot())
    np.testing.assert_allclose(np.abs(state[[0, 7]]) ** 2, [0.5, 0.5], atol=1e-12)
    for vec in bloch_vectors(state):
        info = bloch_info(vec)
        assert info.radius == pytest.approx(0.0, abs=1e-12)
        assert info.purity == pytest.approx(0.5, abs=1e-12)  # 約化態 I/2


def test_bloch_vectors_match_an_independent_partial_trace() -> None:
    rng = np.random.default_rng(11)
    state = rng.normal(size=8) + 1j * rng.normal(size=8)
    state /= np.linalg.norm(state)
    psi = state.reshape(2, 2, 2)  # 軸 0 = q2、軸 1 = q1、軸 2 = q0
    for q, vec in enumerate(bloch_vectors(state)):
        ax = 2 - q
        moved = np.moveaxis(psi, ax, 0).reshape(2, -1)
        rho = moved @ moved.conj().T  # 對其他位元取部分跡
        expected = [np.real(np.trace(rho @ p)) for p in (X, Y, Z)]
        np.testing.assert_allclose(vec, expected, atol=1e-12)


# ── 雜訊的語意 ─────────────────────────────────────────
def bell() -> CircuitModel:
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("h", (0,)))
    model.operations.append(model.new_operation("cx", (0, 1)))
    return model


def run(model, noise, *, seed=42, shots=4096, bases=("Z",)):
    return run_simulation(SimRequest(model.snapshot(), Experiment(bases, shots, seed, noise)))


def test_readout_error_is_not_applied_to_the_quantum_state() -> None:
    """只有讀取錯誤（閘沒有雜訊）：密度矩陣仍是理想的純態，保真度必須正好是 1。"""
    result = run(bell(), NoiseProfile(True, 0.0, 0.0, 0.2))
    assert result.fidelity == pytest.approx(1.0, abs=1e-12)
    noisy = result.bases["Z"].noisy_counts
    assert noisy.get("01", 0) + noisy.get("10", 0) > 0  # 讀取錯誤確實出現在計數裡


def test_readout_error_rate_shows_up_in_the_counts_within_statistics() -> None:
    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("id", (0,)))
    e, shots = 0.1, 8192
    counts = run(model, NoiseProfile(True, 0.0, 0.0, e), shots=shots).bases["Z"].noisy_counts
    observed = counts.get("1", 0) / shots
    sigma = math.sqrt(e * (1 - e) / shots)
    assert abs(observed - e) < 5 * sigma  # 5σ：正常的抽樣波動不會被當成錯


def test_ideal_counts_do_not_depend_on_the_noise_settings() -> None:
    quiet = run(bell(), NoiseProfile(False))
    loud = run(bell(), NoiseProfile(True, 0.2, 0.3, 0.1))
    assert quiet.bases["Z"].ideal_counts == loud.bases["Z"].ideal_counts


def test_gate_noise_only_touches_the_qubits_the_gate_acts_on() -> None:
    """X 只作用在 q0、q1 沒有任何閘：q1 不能因為雜訊翻轉（沒有讀取錯誤時，q1 永遠量到 0）。"""
    model = CircuitModel(num_qubits=2)
    model.operations.append(model.new_operation("x", (0,)))
    counts = run(model, NoiseProfile(True, 0.5, 0.0, 0.0)).bases["Z"].noisy_counts
    assert all(key[0] == "0" for key in counts)  # 計數字串 "q1q0"：最左邊是 q1
    assert counts.get("00", 0) > 0  # q0 的去極化確實有作用


def test_same_seed_gives_the_same_counts_and_a_different_seed_does_not() -> None:
    noise = NoiseProfile(True, 0.01, 0.05, 0.03)
    a = run(bell(), noise, seed=7)
    b = run(bell(), noise, seed=7)
    c = run(bell(), noise, seed=8)
    assert a.bases["Z"].noisy_counts == b.bases["Z"].noisy_counts
    assert a.bases["Z"].ideal_counts == b.bases["Z"].ideal_counts
    assert a.bases["Z"].noisy_counts != c.bases["Z"].noisy_counts


def test_x_basis_measures_plus_as_zero_every_time() -> None:
    model = CircuitModel(num_qubits=1)
    model.operations.append(model.new_operation("h", (0,)))
    counts = run(model, NoiseProfile(False), bases=("X",)).bases["X"].ideal_counts
    assert counts == {"0": 4096}


# ── 每個閘只套一次去極化（CH、iSWAP 以前被 Aer 拆開、雜訊套了好幾次） ──
P_DEPOL = 0.2  # 夠大，套兩次和套一次差很多


def _one_and_two_qubit_gates() -> list[str]:
    from qcs.core.gates import GATES

    return [
        spec.id
        for spec in GATES
        if spec.category != "measure" and spec.num_qubits in (1, 2) and spec.id in TEXTBOOK
    ]


@pytest.mark.parametrize("gate", _one_and_two_qubit_gates())
def test_every_gate_is_depolarized_exactly_once(gate) -> None:
    """單一個閘、p1 = p2 = p：ρ = (1−p)|ψ⟩⟨ψ| + p·I/d，所以保真度正好是 (1−p) + p/d（d = 2^k）。

    套兩次會變成 (1−p)² + (1−(1−p)²)/d；CH 以前是 1 次 p2＋6 次 p1，iSWAP 是 2 次 p2。
    這個解析值也要求「有雜訊時作用的還是同一個么正矩陣」，否則 |⟨ψ|φ⟩|² < 1、保真度會更低。
    """
    k = 1 if TEXTBOOK[gate].shape[0] == 2 else 2
    model = CircuitModel(num_qubits=k)
    params = tuple("0.731" for _ in range(PARAMS.get(gate, 0)))
    model.operations.append(model.new_operation(gate, tuple(range(k - 1, -1, -1)), params))
    result = run(model, NoiseProfile(True, P_DEPOL, P_DEPOL, 0.0), shots=16)
    d = 2**k
    assert result.fidelity == pytest.approx((1 - P_DEPOL) + P_DEPOL / d, abs=1e-12)


@pytest.mark.parametrize("p1", [0.0, P_DEPOL])
def test_two_qubit_gates_get_no_noise_when_p2_is_zero(p1) -> None:
    """p2 = 0：雙位元閘完全沒有雜訊（以前 CZ、CP、SWAP… 會被拆成 CX 加單位元閘、多套 p1）。"""
    for gate in _one_and_two_qubit_gates():
        if TEXTBOOK[gate].shape[0] != 4:
            continue
        model = CircuitModel(num_qubits=2)
        params = tuple("0.731" for _ in range(PARAMS.get(gate, 0)))
        model.operations.append(model.new_operation(gate, (1, 0), params))
        result = run(model, NoiseProfile(True, p1, 0.0, 0.0), shots=16)
        assert result.fidelity == pytest.approx(1.0, abs=1e-12), gate


@pytest.mark.parametrize("method", ["statevector", "density_matrix", "matrix_product_state"])
@pytest.mark.parametrize(("p1", "p2"), [(0.01, 0.05), (0.0, 0.05), (0.01, 0.0), (0.0, 0.0)])
def test_every_gate_stays_one_instruction_after_transpiling(method, p1, p2) -> None:
    """計數（狀態向量法、MPS 法）與保真度（密度矩陣法）實際送進 Aer 的電路：每個閘都還是一個指令。"""
    from qiskit import transpile
    from qiskit_aer import AerSimulator

    from qcs.core.convert import lower_for_noise, to_qiskit
    from qcs.core.convert.to_qiskit import aer_unsupported_gates
    from qcs.core.noise.build import build_noise_model

    replace = aer_unsupported_gates("automatic" if method == "statevector" else method)
    sim = AerSimulator(
        method=method, noise_model=build_noise_model(NoiseProfile(True, p1, p2, 0.03))
    )
    for gate in _one_and_two_qubit_gates():
        k = 1 if TEXTBOOK[gate].shape[0] == 2 else 2
        model = CircuitModel(num_qubits=k)
        params = tuple("0.731" for _ in range(PARAMS.get(gate, 0)))
        model.operations.append(model.new_operation(gate, tuple(range(k - 1, -1, -1)), params))
        compiled = transpile(lower_for_noise(to_qiskit(model), replace), sim, optimization_level=0)
        names = [inst.operation.name for inst in compiled.data]
        expected = "unitary" if gate in replace else gate
        assert names == [expected], (gate, names)


@pytest.mark.parametrize("method", ["automatic", "density_matrix", "matrix_product_state"])
def test_the_replaced_gates_are_exactly_those_aer_lacks(method) -> None:
    from qiskit_aer import AerSimulator

    from qcs.core.convert.to_qiskit import aer_unsupported_gates
    from qcs.core.noise.build import noisy_gate_names

    supported = set(AerSimulator(method=method).target.operation_names)
    assert "unitary" in supported
    one, two = noisy_gate_names()
    lacking = {name for name in one + two if name not in supported}
    assert set(aer_unsupported_gates(method)) == lacking
    # 已知的：狀態向量法缺 CH、iSWAP；密度矩陣法與 MPS 法另外缺三個受控旋轉
    expected = {"ch", "iswap"} | ({"crx", "cry", "crz"} if method != "automatic" else set())
    assert expected <= lacking
