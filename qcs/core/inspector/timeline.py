"""逐步執行的時間軸：每執行一個操作之後的量子態（理想，以及有雜訊時的雜訊態）。

步驟的定義（見 ARCHITECTURE.md「電路檢視器」）：
- 執行順序 = 操作依（畫布欄位, 在 operations 裡的順序）排序。layout.compute_columns 保證：
  共用任何一條線（量子位元的範圍或古典位元）的兩個操作，後面的一定在比較右邊的欄，所以
  同一欄的操作互相交換，而「欄位前綴」就是合法的執行前綴。點畫布上第 c 欄之後 =
  執行完所有欄位 ≤ c 的操作。
- 第 0 步是初始態 |0…0⟩，第 k 步是執行完第 k 個操作之後（隔板也算一步，但不改變態）。

不自己寫模擬器：理想路徑用 qiskit.quantum_info 一個操作一個操作地 evolve；雜訊路徑
用 Aer 的密度矩陣法，在每個操作後插入 save_density_matrix，一次執行就取得每一步的 ρ，
並且和 run_simulation 一模一樣地用 build_noise_model、lower_for_noise、optimization_level=0。

中途測量與重置：把測量當成「不記錄結果」的去相干通道（Kraus P0、P1）、重置當成 Kraus
通道，所以測量之後的態是「全部測量結果的平均」（整體態，ensemble）而不是某一次測量的結果。
條件閘（if_test）取決於測量結果，整體態要連古典位元一起追蹤，目前不支援：從那一步起沒有狀態。

記憶體：理想態每步 2ⁿ·16 位元組。總量超過 STATE_BUDGET_BYTES 就只存每 stride 步一個檢查點，
其餘的步驟從最近的檢查點往前重算（最近用過的幾個另外快取）。
"""

from __future__ import annotations

import math
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import numpy as np

from qcs.core.inspector import metrics
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel, Operation
from qcs.core.model.layout import compute_columns

if TYPE_CHECKING:
    from qiskit import QuantumCircuit

    from qcs.core.model.experiment import NoiseProfile

MAX_IDEAL_QUBITS = 16  # 在 Aer 切換成大電路核心（18）之下，這樣逐步與完整執行是同一個計算
MAX_MIXED_QUBITS = 8  # 測量／重置之後要用密度矩陣（4ⁿ）
MAX_NOISY_QUBITS = 8
STATE_BUDGET_BYTES = 256 * 2**20
NOISY_HARD_LIMIT_BYTES = 512 * 2**20
SNAPSHOT_CACHE = 64
DELTA_CACHE = 32
RECOMPUTE_CACHE = 8

IDEAL = "ideal"
NOISY = "noisy"

Cancelled = Callable[[], bool]


class TimelineCancelled(Exception):
    """背景計算被取消（電路又改了）。"""


@dataclass(frozen=True)
class StepInfo:
    position: int  # 1 起算的步驟編號（執行完這個操作之後的狀態是第 position 步）
    op_id: int
    gate: str
    qubits: tuple[int, ...]
    column: int  # 畫布上的欄位
    changes_state: bool  # 隔板不改變量子態


def execution_order(model: CircuitModel) -> list[int]:
    """執行順序：operations 的索引，依（欄位, 原本的順序）排序。"""
    columns = compute_columns(model.operations)
    return sorted(range(len(model.operations)), key=lambda i: (columns[i], i))


@dataclass(frozen=True)
class StateSnapshot:
    """某一步的量子態與常用的分析量（唯讀）。"""

    step: int
    kind: str  # "ideal" 或 "noisy"
    state: np.ndarray  # 一維＝純態的狀態向量；二維＝密度矩陣
    pure: bool
    probabilities: np.ndarray
    purity: float
    reduced: list[np.ndarray]  # 每個位元的約化密度矩陣（2×2）；布洛赫向量由它算出
    bloch: list[tuple[float, float, float]]  # 每個位元，長度由約化密度矩陣決定
    phases: list[float | None] | None  # 純態的相對相位；混合態是 None


def make_snapshot(step: int, kind: str, state: np.ndarray) -> StateSnapshot:
    reduced = [metrics.reduced_qubit(state, q) for q in range(metrics.num_qubits(state))]
    return StateSnapshot(
        step=step,
        kind=kind,
        state=state,
        pure=metrics.is_pure(state),
        probabilities=metrics.probabilities(state),
        purity=metrics.purity(state),
        reduced=reduced,
        bloch=[metrics.bloch_vector_of(r) for r in reduced],
        phases=metrics.relative_phases(state),
    )


# ── 單一操作的量子電路 ─────────────────────────────────
_KRAUS_MEASURE = (
    np.array([[1, 0], [0, 0]], dtype=complex),
    np.array([[0, 0], [0, 1]], dtype=complex),
)  # 不記錄結果的 Z 測量：投影到 |0⟩ 或 |1⟩ 後再平均
_KRAUS_RESET = (
    np.array([[1, 0], [0, 0]], dtype=complex),
    np.array([[0, 1], [0, 0]], dtype=complex),
)  # 重置到 |0⟩


def _single_op_circuit(model: CircuitModel, op: Operation) -> QuantumCircuit:
    """只含這個操作的電路（暫存器與原電路相同，自訂閘的定義與具名參數都帶著）。"""
    from qcs.core.convert import to_qiskit

    sub = CircuitModel(
        num_qubits=model.num_qubits,
        # 條件由呼叫端決定要不要執行（分支），這裡只要閘本身
        operations=[replace(op, condition=None)],
        next_id=model.next_id,
        variables=dict(model.variables),
        definitions=model.definitions,
        qregs=list(model.qregs),
        cregs=list(model.cregs),
    )
    return to_qiskit(sub, for_state=True)


def _channel_of(op: Operation):
    from qiskit.quantum_info import Kraus

    return Kraus(list(_KRAUS_MEASURE if op.gate == "measure" else _KRAUS_RESET))


class _Evolver:
    """把一個操作作用在態上（qiskit 的 Statevector / DensityMatrix）。"""

    def __init__(self, model: CircuitModel) -> None:
        self.model = model
        self.n = model.num_qubits
        self._circuits: dict[int, QuantumCircuit] = {}

    def circuit(self, op: Operation) -> QuantumCircuit:
        if op.id not in self._circuits:
            self._circuits[op.id] = _single_op_circuit(self.model, op)
        return self._circuits[op.id]

    def apply(self, state: Any, op: Operation) -> Any:
        from qiskit.quantum_info import DensityMatrix

        if op.gate == "barrier":
            return state
        if op.gate in ("measure", "reset"):
            if not isinstance(state, DensityMatrix):
                state = DensityMatrix(state)
            return state.evolve(_channel_of(op), qargs=[op.qubits[0]])
        return state.evolve(self.circuit(op))


class _IdealStore:
    """理想態的儲存：全部存，或只存檢查點、其餘從檢查點往前重算。"""

    def __init__(self, evolver: _Evolver, ops: list[Operation], stride: int) -> None:
        self.evolver, self.ops, self.stride = evolver, ops, stride
        self.kept: dict[int, np.ndarray] = {}
        self._recomputed: OrderedDict[int, np.ndarray] = OrderedDict()

    def put(self, step: int, state: np.ndarray, *, last: bool = False) -> None:
        if step % self.stride == 0 or last:
            self.kept[step] = state

    def get(self, step: int) -> np.ndarray:
        if step in self.kept:
            return self.kept[step]
        if step in self._recomputed:
            self._recomputed.move_to_end(step)
            return self._recomputed[step]
        from qiskit.quantum_info import DensityMatrix, Statevector

        base = max(k for k in self.kept if k <= step)
        data = self.kept[base]
        state: Any = Statevector(data) if data.ndim == 1 else DensityMatrix(data)
        for k in range(base + 1, step + 1):
            state = self.evolver.apply(state, self.ops[k - 1])
        out = np.asarray(state.data)
        self._recomputed[step] = out
        while len(self._recomputed) > RECOMPUTE_CACHE:
            self._recomputed.popitem(last=False)
        return out


@dataclass
class Timeline:
    """一份電路（與雜訊設定）逐步的量子態。建好之後唯讀，切換步驟只是查表。"""

    revision: int
    num_qubits: int
    steps: list[StepInfo]
    last_step: int  # 有狀態的最後一步（沒有被擋住就是 len(steps)）
    blocked_reason: str | None  # last_step 之後沒有狀態的原因：condition / size
    noisy_reason: str | None  # 沒有雜訊態的原因：off（雜訊關閉）/ size / blocked
    ideal_store: _IdealStore
    noisy_states: dict[int, np.ndarray] | None
    _snapshots: OrderedDict[tuple[str, int], StateSnapshot] = field(default_factory=OrderedDict)
    _deltas: OrderedDict[tuple, metrics.StateDelta] = field(default_factory=OrderedDict)

    @property
    def num_steps(self) -> int:
        return len(self.steps)

    @property
    def has_noisy(self) -> bool:
        return self.noisy_states is not None

    def step_of_op(self, op_id: int) -> int | None:
        for s in self.steps:
            if s.op_id == op_id:
                return s.position
        return None

    def step_after_column(self, column: int) -> int:
        """執行完所有欄位 ≤ column 的操作之後的步驟（column 在最前面之前就是第 0 步）。"""
        done = 0
        for s in self.steps:
            if s.column <= column:
                done = s.position
        return done

    def available(self, step: int, kind: str = IDEAL) -> bool:
        if not 0 <= step <= self.last_step:
            return False
        return kind == IDEAL or self.noisy_states is not None

    def state(self, step: int, kind: str = IDEAL) -> np.ndarray:
        if not self.available(step, kind):
            raise KeyError((kind, step))
        if kind == IDEAL:
            return self.ideal_store.get(step)
        assert self.noisy_states is not None
        return self.noisy_states[step]

    def snapshot(self, step: int, kind: str = IDEAL) -> StateSnapshot | None:
        """某一步的快照；那一步沒有狀態（被擋住、雜訊關閉）就是 None。"""
        if not self.available(step, kind):
            return None
        key = (kind, step)
        cached = self._snapshots.get(key)
        if cached is not None:
            self._snapshots.move_to_end(key)
            return cached
        snap = make_snapshot(step, kind, self.state(step, kind))
        self._snapshots[key] = snap
        while len(self._snapshots) > SNAPSHOT_CACHE:
            self._snapshots.popitem(last=False)
        return snap

    def before_after(self, step: int, kind: str = IDEAL) -> metrics.StateDelta | None:
        """第 step 步這個操作作用前（第 step−1 步）與作用後的差異。"""
        if step < 1 or not self.available(step, kind):
            return None
        return self._cached_delta(
            ("ba-" + kind, step),
            lambda: metrics.compare_states(self.state(step - 1, kind), self.state(step, kind)),
        )

    def compare_steps(self, base: int, step: int, kind: str = IDEAL) -> metrics.StateDelta | None:
        """任意兩步的差異：第 base 步（左、基準）與第 step 步（右）。任何一步沒有狀態就是 None。"""
        if not (self.available(base, kind) and self.available(step, kind)):
            return None
        return self._cached_delta(
            ("ab-" + kind, base, step),
            lambda: metrics.compare_states(self.state(base, kind), self.state(step, kind)),
        )

    def ideal_vs_noisy(self, step: int) -> metrics.StateDelta | None:
        """同一步的理想態（前）與雜訊態（後）的差異：保真度、純度、TVD、布洛赫向量位移。"""
        if not self.available(step, NOISY):
            return None
        return self._cached_delta(
            ("in", step),
            lambda: metrics.compare_states(self.state(step, IDEAL), self.state(step, NOISY)),
        )

    def _cached_delta(self, key: tuple, compute) -> metrics.StateDelta:
        """差異的計算不便宜（大電路的相位差、混合態的跡距離），同一步重複看只算一次。"""
        found = self._deltas.get(key)
        if found is not None:
            self._deltas.move_to_end(key)
            return found
        found = compute()
        self._deltas[key] = found
        while len(self._deltas) > DELTA_CACHE:
            self._deltas.popitem(last=False)
        return found

    def iter_states(
        self, kind: str = IDEAL, cancelled: Cancelled | None = None
    ) -> Iterator[tuple[int, np.ndarray]]:
        """依序走過第 0～last_step 步的態，給**背景執行緒**用（例如糾纏曲線）。

        不碰 state() 用的重算快取：那是介面執行緒在讀寫的 LRU（OrderedDict），兩個執行緒
        同時改它會偶發 KeyError。這裡只讀建好之後就不再變的檢查點（kept），中間的步驟用自己的
        Statevector／DensityMatrix 往前算；雜訊態本來就全部存著（一般的 dict，只讀）。"""
        if kind == NOISY:
            if self.noisy_states is None:
                return
            for k in range(self.last_step + 1):
                _check(cancelled)
                yield k, self.noisy_states[k]
            return
        from qiskit.quantum_info import DensityMatrix, Statevector

        store = self.ideal_store
        kept = store.kept
        state: Any = None
        for k in range(self.last_step + 1):
            _check(cancelled)
            if k in kept:
                data = kept[k]
                state = Statevector(data) if data.ndim == 1 else DensityMatrix(data)
                yield k, data
                continue
            state = store.evolver.apply(state, store.ops[k - 1])
            yield k, np.asarray(state.data)

    def nbytes(self) -> int:
        total = sum(a.nbytes for a in self.ideal_store.kept.values())
        if self.noisy_states is not None:
            total += sum(a.nbytes for a in self.noisy_states.values())
        return total


def _check(cancelled: Cancelled | None) -> None:
    if cancelled is not None and cancelled():
        raise TimelineCancelled


def build_timeline(
    circuit: dict[str, Any],
    noise: NoiseProfile | None = None,
    revision: int = 0,
    cancelled: Cancelled | None = None,
) -> Timeline:
    """算出時間軸。circuit 是 CircuitModel.snapshot()；noise 開著才算雜訊態。

    位元數太多（理想 > 16）丟 ValueError；雜訊態太大只是沒有雜訊態（noisy_reason = size）。
    """
    from qiskit.quantum_info import DensityMatrix, Statevector

    model = CircuitModel.from_snapshot(circuit)
    n = model.num_qubits
    if n > MAX_IDEAL_QUBITS:
        raise ValueError(lmsg("core.inspector.timeline.01", MAX_IDEAL_QUBITS=MAX_IDEAL_QUBITS, n=n))
    order = execution_order(model)
    columns = compute_columns(model.operations)
    ops = [model.operations[i] for i in order]
    steps = [
        StepInfo(k, op.id, op.gate, op.qubits, columns[order[k - 1]], op.gate != "barrier")
        for k, op in enumerate(ops, 1)
    ]

    # 條件閘：依古典位元的值分支（見 branching.py）；位元太多時退回「那一步起沒有狀態」
    from qcs.core.inspector import branching

    if branching.has_condition(model) and branching.branching_supported(model):
        return _build_with_branching(model, ops, steps, revision, noise, cancelled)

    # 理想態
    per_state = (2**n) * 16
    stride = max(1, math.ceil((len(ops) + 1) * per_state / STATE_BUDGET_BYTES))
    evolver = _Evolver(model)
    store = _IdealStore(evolver, ops, stride)
    state: Any = Statevector.from_label("0" * n)
    store.put(0, np.asarray(state.data))
    last_step = len(ops)
    blocked: str | None = None
    for k, op in enumerate(ops, 1):
        _check(cancelled)
        if op.condition is not None:
            last_step, blocked = k - 1, "condition"
            break
        needs_density = op.gate in ("measure", "reset") and not isinstance(state, DensityMatrix)
        if needs_density and n > MAX_MIXED_QUBITS:
            last_step, blocked = k - 1, "size"
            break
        state = evolver.apply(state, op)
        store.put(k, np.asarray(state.data), last=(k == len(ops)))
    store.kept[last_step] = np.asarray(state.data)  # 最後一個有狀態的步驟一定要留，重算才有起點

    noisy_states: dict[int, np.ndarray] | None = None
    noisy_reason: str | None = "off"
    if noise is not None and noise.enabled:
        if n > MAX_NOISY_QUBITS or (last_step + 1) * (4**n) * 16 > NOISY_HARD_LIMIT_BYTES:
            noisy_reason = "size"
        else:
            noisy_states = _noisy_states(model, ops, last_step, noise, cancelled)
            noisy_reason = None
    return Timeline(
        revision=revision,
        num_qubits=n,
        steps=steps,
        last_step=last_step,
        blocked_reason=blocked,
        noisy_reason=noisy_reason,
        ideal_store=store,
        noisy_states=noisy_states,
    )


def _build_with_branching(
    model: CircuitModel,
    ops: list[Operation],
    steps: list[StepInfo],
    revision: int,
    noise: NoiseProfile | None,
    cancelled: Cancelled | None,
) -> Timeline:
    from qcs.core.inspector import branching
    from qcs.core.noise import build_noise_model

    n = model.num_qubits
    ideal = branching.run_branching(n, ops, branching.ideal_applier(model), cancelled)
    store = _IdealStore(_Evolver(model), ops, 1)
    store.kept = dict(enumerate(ideal))
    noisy_states: dict[int, np.ndarray] | None = None
    noisy_reason: str | None = "off"
    noise_model = build_noise_model(noise) if noise is not None else None
    if noise_model is not None:
        noisy = branching.run_branching(
            n, ops, branching.noisy_applier(model, noise_model), cancelled
        )
        noisy_states, noisy_reason = dict(enumerate(noisy)), None
    return Timeline(
        revision=revision,
        num_qubits=n,
        steps=steps,
        last_step=len(ops),
        blocked_reason=None,
        noisy_reason=noisy_reason,
        ideal_store=store,
        noisy_states=noisy_states,
    )


def _noisy_states(
    model: CircuitModel,
    ops: list[Operation],
    last_step: int,
    noise: NoiseProfile,
    cancelled: Cancelled | None,
) -> dict[int, np.ndarray]:
    """一次 Aer 密度矩陣執行，每個操作後存一次 ρ。處理方式和 run_simulation 的保真度完全相同。"""
    from qiskit import QuantumCircuit, transpile
    from qiskit_aer import AerSimulator

    from qcs.core.convert import lower_for_noise
    from qcs.core.convert.to_qiskit import aer_unsupported_gates
    from qcs.core.noise import build_noise_model

    noise_model = build_noise_model(noise)
    assert noise_model is not None
    n = model.num_qubits
    evolver = _Evolver(model)
    replace = aer_unsupported_gates("density_matrix")
    big = QuantumCircuit(n)
    big.save_density_matrix(label="s0")
    for k in range(1, last_step + 1):
        _check(cancelled)
        op = ops[k - 1]
        if op.gate == "barrier":
            pass
        elif op.gate in ("measure", "reset"):
            big.append(_channel_of(op), [op.qubits[0]])
        else:
            piece = lower_for_noise(evolver.circuit(op), replace)
            big.compose(piece, qubits=list(range(n)), inplace=True)
        big.save_density_matrix(label=f"s{k}")
    _check(cancelled)
    sim = AerSimulator(method="density_matrix", noise_model=noise_model)
    compiled = transpile(big, sim, optimization_level=0)
    data = sim.run(compiled).result().data()
    return {
        k: np.asarray(getattr(data[f"s{k}"], "data", data[f"s{k}"])) for k in range(last_step + 1)
    }
