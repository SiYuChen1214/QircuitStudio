"""轉譯檢視：同一個電路，在不同的「基底閘組＋連線限制」下，用最佳化等級 0～3 轉譯，比較結果。

這是**純粹的檢視**，和模擬完全隔離：模擬一律用 `optimization_level=0`（鐵則 9，以免最佳化改變雜訊
套用的位置），這裡的轉譯結果不會回頭影響任何模擬或存檔。

為什麼一定要固定 `seed_transpiler`：排線（layout）與插入 SWAP 的演算法（Sabre）是隨機的，沒有固定
種子的話，每按一次，深度和閘數都會不一樣，數字就沒辦法重現，也沒辦法測試。

等價性檢查：轉譯後的電路用 `Operator.from_circuit` 還原（它會把排線與 SWAP 造成的位元置換考慮進去），
和原電路（補上閒置的位元，寬度和裝置一樣）比較。比較用 `Operator.equiv`，會忽略全域相位，
因為轉譯可能改變全域相位而不改變物理。要做等價檢查，轉譯後電路的寬度不能超過 `EQUIV_MAX_QUBITS`
（么正矩陣大小是 4^n）；有中途測量、重置或條件的電路沒有單一的么正矩陣，也跳過。
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel

if TYPE_CHECKING:
    from qiskit import QuantumCircuit

LEVELS = (0, 1, 2, 3)
DEFAULT_SEED = 1234
EQUIV_MAX_QUBITS = 10
MAX_DEVICE_QUBITS = 200

# 基底閘組的預設值（名稱 → 閘；空元組＝不限制）
BASIS_PRESETS: dict[str, tuple[str, ...]] = {
    "any": (),
    "ibm_cx": ("cx", "rz", "sx", "x"),
    "ibm_cz": ("cz", "rz", "sx", "x"),
    "ibm_ecr": ("ecr", "rz", "sx", "x"),
    "u_cx": ("u", "cx"),
    "clifford_t": ("h", "s", "sdg", "t", "tdg", "x", "y", "z", "cx"),
}
TOPOLOGIES = ("full", "line", "ring", "grid", "star", "edges")


class TranspileViewError(ValueError):
    """設定或電路的問題，訊息是白話的（可以直接顯示在面板上）。"""


@dataclass(frozen=True)
class TranspileSetup:
    """轉譯的目標裝置。"""

    basis_gates: tuple[str, ...] = ()  # 空＝不限制
    topology: str = "full"  # TOPOLOGIES 其中之一；"edges" 用 edges 指定
    num_device_qubits: int = 0  # 0＝和電路一樣多（"edges" 時是 edges 裡最大的位元編號 + 1）
    edges: tuple[tuple[int, int], ...] = ()
    seed: int = DEFAULT_SEED
    label: str = ""  # 給人看的名稱（例如假後端名稱）；不影響計算


@dataclass(frozen=True)
class TranspileRequest:
    circuit: dict[str, Any]  # CircuitModel.snapshot()
    setup: TranspileSetup
    levels: tuple[int, ...] = LEVELS
    revision: int = 0


@dataclass(frozen=True)
class CircuitStats:
    depth: int
    size: int  # 閘數（不含隔板）
    two_qubit: int  # 雙位元閘數
    ops: tuple[tuple[str, int], ...]  # （名稱, 個數），個數多的在前


@dataclass(frozen=True, eq=False)
class LevelResult:
    level: int
    stats: CircuitStats
    circuit: Any  # 轉譯後的 QuantumCircuit
    initial_layout: tuple[int, ...] | None  # 原電路第 i 個位元放在裝置的第幾個位元
    final_layout: tuple[int, ...] | None  # 做完 SWAP 之後，原電路第 i 個位元的位置
    equivalent: bool | None  # None＝沒有檢查（見 equivalence_note）
    elapsed: float


@dataclass(frozen=True, eq=False)
class TranspileResult:
    original: CircuitStats
    original_circuit: Any  # 轉譯前的 QuantumCircuit（面板並排顯示用）
    levels: tuple[LevelResult, ...]
    setup: TranspileSetup
    device_qubits: int
    equivalence_note: str  # 沒做等價檢查的原因（做了就是空字串）
    revision: int
    elapsed: float


# ── 統計 ──────────────────────────────────────────────────
def stats_of(qc: QuantumCircuit) -> CircuitStats:
    two = sum(
        1 for inst in qc.data if inst.operation.num_qubits == 2 and inst.operation.name != "barrier"
    )
    ops = {name: n for name, n in qc.count_ops().items() if name != "barrier"}
    ordered = tuple(sorted(ops.items(), key=lambda kv: (-kv[1], kv[0])))
    return CircuitStats(depth=qc.depth(), size=qc.size(), two_qubit=two, ops=ordered)


# ── 裝置 ──────────────────────────────────────────────────
def edges_for(
    setup: TranspileSetup, num_circuit_qubits: int
) -> tuple[int, list[tuple[int, int]]] | None:
    """（裝置位元數, 雙向的連線清單）；topology 是 "full" 就是 None（不限制連線）。"""
    if setup.topology == "full":
        return None
    if setup.topology == "edges":
        if not setup.edges:
            raise TranspileViewError(lmsg("core.sim.transpile_view.01"))
        n = max(max(a, b) for a, b in setup.edges) + 1
        pairs = {(a, b) for a, b in setup.edges} | {(b, a) for a, b in setup.edges}
        return n, sorted(pairs)
    n = setup.num_device_qubits or num_circuit_qubits
    if n < 1 or n > MAX_DEVICE_QUBITS:
        raise TranspileViewError(
            lmsg("core.sim.transpile_view.02", MAX_DEVICE_QUBITS=MAX_DEVICE_QUBITS)
        )
    if setup.topology == "line":
        pairs = [(i, i + 1) for i in range(n - 1)]
    elif setup.topology == "ring":
        pairs = [(i, (i + 1) % n) for i in range(n)] if n > 2 else [(0, 1)] if n == 2 else []
    elif setup.topology == "star":
        pairs = [(0, i) for i in range(1, n)]
    elif setup.topology == "grid":
        cols = 1
        while cols * cols < n:
            cols += 1
        pairs = []
        for i in range(n):
            if (i + 1) % cols and i + 1 < n:
                pairs.append((i, i + 1))
            if i + cols < n:
                pairs.append((i, i + cols))
    else:
        raise TranspileViewError(lmsg("core.sim.transpile_view.03", topology=setup.topology))
    both = {(a, b) for a, b in pairs} | {(b, a) for a, b in pairs}
    return n, sorted(both)


def setup_from_backend(name: str, seed: int = DEFAULT_SEED) -> TranspileSetup:
    """用假後端的基底閘與連線當目標裝置。"""
    from qcs.core.noise.fake import backend_summary, load_fake_backend

    backend = load_fake_backend(name)
    edges = tuple(sorted({(int(a), int(b)) for a, b in backend.coupling_map.get_edges()}))
    return TranspileSetup(
        basis_gates=backend_summary(name).native_gates,
        topology="edges",
        num_device_qubits=backend.num_qubits,
        edges=edges,
        seed=seed,
        label=name,
    )


def parse_gates(text: str) -> tuple[str, ...]:
    """「cx, rz sx，x」→ ('cx', 'rz', 'sx', 'x')：逗號、空白、全形逗號與頓號都可以分隔，去掉重複。"""
    names = [t.lower() for t in re.split(r"[,;\s，、]+", text) if t]
    return tuple(dict.fromkeys(names))


def _missing_basis_gates(exc: Exception) -> list[str]:
    """從 Qiskit BasisTranslator 的例外擷取無法分解的閘名稱（支援 list 與 set-of-tuples 格式）。"""
    import re

    text = str(exc)
    match = re.search(
        r"Unable to translate the operations in the circuit:\s*([\[{][^\]}]+[\]}])",
        text,
    )
    if not match:
        return []
    body = match.group(1)
    # Qiskit 2.x 格式：{("h", 1), ("cx", 2)}；舊版格式：['h', 'cx']
    names = re.findall(r"['\"]([A-Za-z0-9_]+)['\"]", body)
    return sorted(dict.fromkeys(names))


def validate_basis(gates: tuple[str, ...]) -> None:
    from qiskit.circuit.library import get_standard_gate_name_mapping

    known = set(get_standard_gate_name_mapping())
    unknown = [g for g in gates if g not in known]
    if unknown:
        raise TranspileViewError(lmsg("core.sim.transpile_view.04", unknown=", ".join(unknown)))


# ── 等價性 ────────────────────────────────────────────────
def equivalence(model: CircuitModel, transpiled: QuantumCircuit) -> tuple[bool | None, str]:
    """（是否等價, 沒檢查的原因）。轉譯後的電路要含有排線資訊（transpile 會附上）。"""
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import Operator

    from qcs.core.convert.to_qiskit import StateUnavailable, to_qiskit

    try:
        original = to_qiskit(model, for_state=True)
    except StateUnavailable:
        return None, "no_unitary"
    width = transpiled.num_qubits
    if width > EQUIV_MAX_QUBITS:
        return None, "too_wide"
    # 原電路（測量前）補上閒置的位元，寬度和裝置一樣（轉譯在裝置多出來的位元加 ancilla，放在原位元之後）；
    # 轉譯後的電路拿掉結尾的測量（remove_final_measurements 會保留排線資訊）
    padded = QuantumCircuit(width, global_phase=original.global_phase)
    padded.compose(original, range(original.num_qubits), inplace=True)
    unitary_part = transpiled.remove_final_measurements(inplace=False)
    return Operator.from_circuit(unitary_part).equiv(Operator(padded)), ""


# ── 主流程 ────────────────────────────────────────────────
def run_transpile_view(
    request: TranspileRequest,
    progress: Callable[[float, str], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> TranspileResult:
    from qiskit import transpile
    from qiskit.transpiler import CouplingMap

    from qcs.core.convert.to_qiskit import to_qiskit
    from qcs.core.sim.service import SimCancelled

    start = time.perf_counter()
    model = CircuitModel.from_snapshot(request.circuit)
    if model.num_qubits < 1:
        raise TranspileViewError(lmsg("core.sim.transpile_view.05"))
    setup = request.setup
    validate_basis(setup.basis_gates)
    qc = to_qiskit(model)
    device = edges_for(setup, qc.num_qubits)
    coupling = None
    device_qubits = qc.num_qubits
    if device is not None:
        device_qubits, pairs = device
        if device_qubits < qc.num_qubits:
            raise TranspileViewError(
                lmsg(
                    "core.sim.transpile_view.06",
                    num_qubits=qc.num_qubits,
                    device_qubits=device_qubits,
                )
            )
        coupling = CouplingMap(pairs)
    kwargs: dict[str, Any] = {"seed_transpiler": setup.seed}
    if setup.basis_gates:
        kwargs["basis_gates"] = list(setup.basis_gates)
    if coupling is not None:
        kwargs["coupling_map"] = coupling

    results = []
    note = ""
    for k, level in enumerate(request.levels):
        if cancelled is not None and cancelled():
            raise SimCancelled()
        if progress is not None:
            progress(k / len(request.levels), f"L{level}")
        t0 = time.perf_counter()
        try:
            out = transpile(qc, optimization_level=level, **kwargs)
        except Exception as exc:  # Qiskit 的轉譯錯誤：包成白話訊息
            missing = _missing_basis_gates(exc)
            if missing and setup.basis_gates:
                raise TranspileViewError(
                    lmsg(
                        "core.sim.transpile_view.08",
                        missing=", ".join(missing),
                        basis=", ".join(setup.basis_gates),
                    )
                ) from exc
            raise TranspileViewError(
                lmsg("core.sim.transpile_view.07", level=level, exc=exc)
            ) from exc
        elapsed = time.perf_counter() - t0
        equiv, reason = equivalence(model, out)
        if reason and not note:
            note = reason
        layout = out.layout
        initial = final = None
        if layout is not None:
            initial = tuple(layout.initial_index_layout(filter_ancillas=True))
            final = tuple(layout.final_index_layout(filter_ancillas=True))
        results.append(LevelResult(level, stats_of(out), out, initial, final, equiv, elapsed))
    if progress is not None:
        progress(1.0, "")
    return TranspileResult(
        original=stats_of(qc),
        original_circuit=qc,
        levels=tuple(results),
        setup=setup,
        device_qubits=device_qubits,
        equivalence_note=note,
        revision=request.revision,
        elapsed=time.perf_counter() - start,
    )


def summary_rows(result: TranspileResult) -> list[list[Any]]:
    """表格（也是 CSV 用）：第一列是標題，之後每個等級一列。"""
    rows: list[list[Any]] = [["level", "depth", "size", "two_qubit_gates", "equivalent"]]
    rows.append(
        ["original", result.original.depth, result.original.size, result.original.two_qubit, ""]
    )
    for lv in result.levels:
        rows.append(
            [
                lv.level,
                lv.stats.depth,
                lv.stats.size,
                lv.stats.two_qubit,
                "" if lv.equivalent is None else lv.equivalent,
            ]
        )
    return rows
