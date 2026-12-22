"""變分電路的能量與梯度：直接在態向量上算，不必每次重建 Qiskit 電路。

梯度用伴隨法（adjoint differentiation）。每個旋轉閘是 U = exp(−i θ/2 · G)，
能量 E = ⟨ψ|H|ψ⟩ 對 θ 的微分是

    ∂E/∂θ = Im⟨λ|G|ψ⟩，  |λ⟩ = H|ψ⟩（兩個態都倒回到這個閘剛做完的時候）

所以先由 |0…0⟩ 走到 |ψ⟩，再帶著 |λ⟩ 一起倒回來，沿路取內積，整組梯度就都有了。成本大約是
算四次能量，**和參數個數無關**，而且沒有差分的截斷與捨入誤差。數值差分則是每求一次梯度就要
「參數個數＋1」次能量，參數一多，評估次數的額度還沒收斂就用完了。

電路照 `make_ansatz` 產生的 `CircuitModel` 逐閘執行，放上畫布的和最佳化的是同一個電路。
位元順序依 Qiskit：q0 是態向量索引的最低位。
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Sequence

    from qiskit.quantum_info import SparsePauliOp

    from qcs.core.model.circuit import CircuitModel

MAX_CACHED_BYTES = 1 << 27  # 哈密頓量的對角係數最多預先存這麼多（128 MB）；再多就用到時才算


def _signs(mask: int, qubits: int) -> np.ndarray:
    """(−1)^(j 和 mask 同為 1 的位元數)，j = 0 … 2ⁿ−1。"""
    signs = np.ones(1)
    for q in range(qubits):
        signs = np.concatenate([signs, -signs if mask >> q & 1 else signs])
    return signs


def _halves(state: np.ndarray, qubit: int) -> tuple[np.ndarray, np.ndarray]:
    """第 qubit 個位元是 0 與是 1 的兩半（檢視，不複製）。"""
    view = state.reshape(-1, 2, 1 << qubit)
    return view[:, 0], view[:, 1]


def parameter_names(model: CircuitModel) -> tuple[str, ...]:
    """參數的順序，和 Qiskit 的 circuit.parameters 相同（依名稱的字典序）。"""
    return tuple(sorted(model.variables))


class _Operator:
    """H|ψ⟩。翻轉同一組位元的 Pauli 字串合併成一組：H|ψ⟩ = Σ_m d_m ⊙ ψ[k ⊕ m]。"""

    def __init__(self, operator: SparsePauliOp) -> None:
        self.qubits = n = operator.num_qubits
        groups: dict[int, list[tuple[int, complex]]] = {}
        weights = 1 << np.arange(n, dtype=object)
        for x, z, coeff in zip(operator.paulis.x, operator.paulis.z, operator.coeffs, strict=True):
            flip, sign = int(weights[x].sum()), int(weights[z].sum())
            # Y = i·X·Z；(Pψ)[k] = i^(Y 的個數)·(−1)^(z·(k⊕x))·ψ[k⊕x]
            phase = 1j ** (int(np.count_nonzero(x & z)) % 4)
            swap = -1 if (flip & sign).bit_count() % 2 else 1
            groups.setdefault(flip, []).append((sign, complex(coeff.real * phase * swap)))
        self._groups = groups
        self._cache: dict[int, np.ndarray | complex] = {}
        if len(groups) * (16 << n) <= MAX_CACHED_BYTES:
            self._cache = {flip: self._diagonal(terms) for flip, terms in groups.items()}

    def _diagonal(self, terms: Sequence[tuple[int, complex]]) -> np.ndarray | complex:
        if all(sign == 0 for sign, _c in terms):  # 例如橫場：每個振幅乘同一個數
            return complex(sum(c for _s, c in terms))
        total = np.zeros(1 << self.qubits, dtype=complex)
        for sign, coeff in terms:
            total += coeff * _signs(sign, self.qubits)
        return total if np.any(total.imag) else total.real

    def apply(self, state: np.ndarray) -> np.ndarray:
        n = self.qubits
        out = np.zeros_like(state)
        cube = state.reshape((2,) * n)
        for flip, terms in self._groups.items():
            diagonal = self._cache[flip] if self._cache else self._diagonal(terms)
            # 軸 0 是最高位；翻轉一個位元就是把那個軸倒過來讀
            order = tuple(
                slice(None, None, -1) if flip >> (n - 1 - axis) & 1 else slice(None)
                for axis in range(n)
            )
            out += diagonal * cube[order].reshape(-1)
        return out


class _Rotation:
    """一個單位元閘（RX、RY、H、X），就地作用在態向量上。"""

    def __init__(self, kind: str, qubit: int, param: int | None) -> None:
        self.kind, self.qubit, self.param = kind, qubit, param

    def apply(self, state: np.ndarray, angle: float) -> None:
        if self.kind == "h":  # H 與 X 的反向就是自己
            stay_a = up = down = math.sqrt(0.5)
            stay_b = -stay_a
        elif self.kind == "x":
            stay_a = stay_b = 0.0
            up = down = 1.0
        else:
            stay_a = stay_b = math.cos(angle / 2)
            s = math.sin(angle / 2)
            up, down = (-s, s) if self.kind == "ry" else (-1j * s, -1j * s)
        a, b = _halves(state, self.qubit)
        from_b, from_a = up * b, down * a
        a *= stay_a
        a += from_b
        b *= stay_b
        b += from_a

    def slope(self, costate: np.ndarray, state: np.ndarray) -> float:
        a, b = _halves(state, self.qubit)
        la, lb = _halves(costate, self.qubit)
        if self.kind == "rx":  # X：兩半對調
            return float((np.vdot(la, b) + np.vdot(lb, a)).imag)
        # Y|0⟩ = i|1⟩、Y|1⟩ = −i|0⟩：(Yψ)₀ = −i·b、(Yψ)₁ = i·a
        return float((np.vdot(lb, a) - np.vdot(la, b)).real)


class _Diagonal:
    """一串連續的對角閘合併成一步：同一個角度的 RZZ（產生子相加）或 CZ（正負號相乘）。"""

    def __init__(self, generator: np.ndarray, param: int | None) -> None:
        self.generator, self.param = generator, param
        # ΣZZ 只有幾種整數值，相位先各算一次再查表，不必對 2ⁿ 個元素各算一次 exp
        self._levels, self._index = np.unique(generator, return_inverse=True)

    def apply(self, state: np.ndarray, angle: float) -> None:
        if self.param is None:  # CZ 的反向就是自己
            state *= self.generator
        else:
            state *= np.exp(-0.5j * angle * self._levels)[self._index]

    def slope(self, costate: np.ndarray, state: np.ndarray) -> float:
        return float(np.vdot(costate, self.generator * state).imag)


def _steps(model: CircuitModel, names: Sequence[str]) -> list[_Rotation | _Diagonal]:
    index = {name: k for k, name in enumerate(names)}
    steps: list[_Rotation | _Diagonal] = []
    for op in model.operations:
        param = index[op.params[0]] if op.params else None
        if op.gate in ("rx", "ry", "h", "x"):
            steps.append(_Rotation(op.gate, op.qubits[0], param))
            continue
        a, b = (_signs(1 << q, model.num_qubits) for q in op.qubits)
        if op.gate == "rzz":
            diagonal = a * b
        elif op.gate == "cz":  # 兩個位元都是 1 才變號
            diagonal = np.where((a < 0) & (b < 0), -1.0, 1.0)
        else:
            raise ValueError(op.gate)
        last = steps[-1] if steps else None
        if isinstance(last, _Diagonal) and last.param == param:
            both = last.generator * diagonal if param is None else last.generator + diagonal
            steps[-1] = _Diagonal(both, param)
        else:
            steps.append(_Diagonal(diagonal, param))
    return steps


class AnsatzEnergy:
    """⟨ψ(θ)|H|ψ(θ)⟩ 與它的梯度。`names` 是參數的順序。"""

    def __init__(self, model: CircuitModel, operator: SparsePauliOp) -> None:
        self.names = parameter_names(model)
        self._qubits = model.num_qubits
        self._operator = _Operator(operator)
        self._steps = _steps(model, self.names)

    def _forward(self, values: np.ndarray) -> np.ndarray:
        state = np.zeros(1 << self._qubits, dtype=complex)
        state[0] = 1
        for step in self._steps:
            step.apply(state, 0.0 if step.param is None else values[step.param])
        return state

    def energy(self, values: np.ndarray) -> float:
        state = self._forward(values)
        return float(np.vdot(state, self._operator.apply(state)).real)

    def energy_and_gradient(self, values: np.ndarray) -> tuple[float, np.ndarray]:
        state = self._forward(values)
        costate = self._operator.apply(state)
        energy = float(np.vdot(state, costate).real)
        gradient = np.zeros(len(self.names))
        for step in reversed(self._steps):
            angle = 0.0
            if step.param is not None:
                gradient[step.param] += step.slope(costate, state)
                angle = -values[step.param]  # 倒回去：旋轉取負角
            step.apply(state, angle)
            step.apply(costate, angle)
        return energy, gradient
