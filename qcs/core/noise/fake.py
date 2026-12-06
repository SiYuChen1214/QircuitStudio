"""假後端（`qiskit_ibm_runtime.fake_provider`）：用 IBM 真機的校正資料當雜訊模型，不需要網路和帳號。

雜訊設定的 `source` 寫成 `"fake_backend:FakeManilaV2"` 時，雜訊模型就是 Aer 官方的
`NoiseModel.from_backend(假後端)`，快速設定與進階規則不再套用（要自己改規則，請先清除來源）。

為什麼不把假後端的雜訊轉成規則：真機的雙位元閘雜訊在兩個位元上用不同的 T1、T2，
我們的規則一條只有一組參數，轉出來會和 `from_backend` 不一樣；直接用官方函式最準。

模擬時電路由 `transpile(…, AerSimulator(noise_model=…), optimization_level=0)` 拆成後端的基底閘
（cx 或 cz、rz、sx、x），和真機一樣；量子位元 i 對應真機的實體位元 i（不做排線）。
雜訊只有後端有校正資料的閘與位元才有：電路用到的位元數超過後端、或雙位元閘用在後端沒有連線的
兩個位元上，那些閘就沒有雜訊（`backend_warnings` 會列出來，介面會顯示）。
"""

from __future__ import annotations

import statistics
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from qcs.core.messages import lmsg

if TYPE_CHECKING:
    from qiskit_aer.noise import NoiseModel

    from qcs.core.model.circuit import CircuitModel

FAKE_PREFIX = "fake_backend:"
# 不是一般的後端：FakeFractionalBackend 用分數閘（rzz 等），Aer 的雜訊模型沒有它們
_EXCLUDED = frozenset({"FakeFractionalBackend"})
_NOT_GATES = frozenset(
    {"measure", "reset", "delay", "if_else", "for_loop", "switch_case", "while_loop", "id"}
)


def source_for(name: str) -> str:
    return f"{FAKE_PREFIX}{name}"


def fake_backend_name(source: str | None) -> str | None:
    """雜訊設定的來源是假後端就回傳後端名稱，否則 None。"""
    if source and source.startswith(FAKE_PREFIX):
        return source.removeprefix(FAKE_PREFIX)
    return None


def fake_backend_names() -> list[str]:
    """所有可用的假後端名稱（類別名稱，依字母排序）。第一次呼叫要載入套件，約 1～2 秒，之後用快取。"""
    return list(_fake_backend_names())


_prewarm_started = False


def prewarm() -> None:
    """在背景執行緒先載入套件並列出名單，使用者第一次打開「選擇假後端」時就不必等。"""
    global _prewarm_started
    if _prewarm_started:
        return
    _prewarm_started = True
    import threading

    threading.Thread(target=_fake_backend_names, name="fake-backend-prewarm", daemon=True).start()


_IMPORT_LOCK = threading.Lock()


def import_ibm_runtime() -> Any:
    """匯入 `qiskit_ibm_runtime`（含假後端），並保證不會有兩個執行緒同時第一次匯入。

    為什麼：這個套件內部有循環匯入，兩個執行緒同時第一次匯入時，其中一個會看到「只匯入一半」的模組，
    丟出 `cannot import name 'convert_to_target'` 或 `_DeadlockError`（背景預載入假後端名單的執行緒、
    IBM Quantum 外掛的執行緒、主執行緒都可能撞上）。所以所有匯入都走這裡：整個套件在鎖裡一次匯入完；
    而且先匯入最上層，再匯入假後端的子套件（反過來會從子套件繞進最上層，循環就出現了）。
    """
    with _IMPORT_LOCK:
        import qiskit_ibm_runtime
        import qiskit_ibm_runtime.fake_provider
    return qiskit_ibm_runtime


@lru_cache(maxsize=1)
def _fake_backend_names() -> tuple[str, ...]:
    import_ibm_runtime()
    import qiskit_ibm_runtime.fake_provider as provider
    from qiskit_ibm_runtime.fake_provider.fake_backend import FakeBackendV2

    names = []
    for name in dir(provider):
        obj = getattr(provider, name)
        is_backend = isinstance(obj, type) and issubclass(obj, FakeBackendV2)
        if name.startswith("Fake") and is_backend and name not in _EXCLUDED:
            names.append(name)
    return tuple(sorted(names))


@lru_cache(maxsize=4)
def load_fake_backend(name: str) -> Any:
    if name not in fake_backend_names():
        raise ValueError(lmsg("core.noise.fake.01", name=name))
    import_ibm_runtime()
    import qiskit_ibm_runtime.fake_provider as provider

    return getattr(provider, name)()


@lru_cache(maxsize=2)
def fake_noise_model(name: str) -> NoiseModel:
    """後端的 NoiseModel。建一次要 1～4 秒（大後端），所以留著重複用；模擬不會改它。"""
    from qiskit_aer.noise import NoiseModel

    return NoiseModel.from_backend(load_fake_backend(name))


@lru_cache(maxsize=2)
def fake_readout_model(name: str) -> NoiseModel:
    """只有讀取錯誤的 NoiseModel（讀取錯誤緩解的校正電路用：把讀取錯誤和閘的誤差分開）。"""
    from qiskit_aer.noise import NoiseModel
    from qiskit_aer.noise.device.models import basic_device_readout_errors

    model = NoiseModel()
    for qubits, error in basic_device_readout_errors(target=load_fake_backend(name).target):
        model.add_readout_error(error, qubits)
    return model


@dataclass(frozen=True)
class BackendSummary:
    """給使用者看的後端概況，數字都是從後端的校正資料（target）算出來的中位數。"""

    name: str
    num_qubits: int
    native_gates: tuple[str, ...]
    two_qubit_gate: str | None
    num_couplings: int  # 連線數（一對位元算一條）
    median_t1: float | None  # 秒
    median_t2: float | None
    median_1q_error: float | None  # 單位元閘（sx）的平均閘誤差
    median_2q_error: float | None
    median_readout_error: float | None


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def _errors(target: Any, gate: str | None) -> list[float]:
    props = target[gate] if gate is not None and gate in target else {}
    return [p.error for p in props.values() if p is not None and p.error is not None]


@lru_cache(maxsize=32)
def backend_summary(name: str) -> BackendSummary:
    backend = load_fake_backend(name)
    target = backend.target
    gates = tuple(sorted(g for g in target.operation_names if g not in _NOT_GATES))
    two = next(
        (g for g in gates if target.operation_from_name(g).num_qubits == 2),
        None,
    )
    q_props = [target.qubit_properties[q] for q in range(target.num_qubits)]
    edges = {tuple(sorted(q)) for q in target[two]} if two is not None else set()
    one_q = "sx" if "sx" in gates else next((g for g in gates if _arity(target, g) == 1), None)
    return BackendSummary(
        name=name,
        num_qubits=target.num_qubits,
        native_gates=gates,
        two_qubit_gate=two,
        num_couplings=len(edges),
        median_t1=_median([p.t1 for p in q_props if p.t1]),
        median_t2=_median([p.t2 for p in q_props if p.t2]),
        median_1q_error=_median(_errors(target, one_q)),
        median_2q_error=_median(_errors(target, two)),
        median_readout_error=_median(_errors(target, "measure")),
    )


def _arity(target: Any, gate: str) -> int:
    return target.operation_from_name(gate).num_qubits


def backend_warnings(
    name: str, num_qubits: int, two_qubit_pairs: set[tuple[int, int]]
) -> list[str]:
    """這個電路放到後端上，哪些地方沒有雜訊（白話）。two_qubit_pairs：電路裡雙位元閘用到的位元對。"""
    backend = load_fake_backend(name)
    target = backend.target
    out: list[str] = []
    if num_qubits > target.num_qubits:
        out.append(lmsg("core.noise.fake.02", num_qubits=target.num_qubits, num_qubits2=num_qubits))
    two = next(
        (g for g in target.operation_names if g not in _NOT_GATES and _arity(target, g) == 2),
        None,
    )
    if two is None and two_qubit_pairs:
        out.append(lmsg("core.noise.fake.03"))
    if two is not None:
        coupled = {tuple(sorted(q)) for q in target[two]}
        loose = sorted(tuple(sorted(p)) for p in two_qubit_pairs if tuple(sorted(p)) not in coupled)
        if loose:
            text = lmsg("app.style.themes.05").join(f"q{a}–q{b}" for a, b in dict.fromkeys(loose))
            out.append(lmsg("core.noise.fake.04", text=text))
    return out


def circuit_two_qubit_pairs(model: CircuitModel) -> set[tuple[int, int]]:
    """電路裡雙位元閘用到的位元對（3 個位元以上的閘會被拆開，位元對看不出來，不列入）。"""
    from qcs.core.gates import GATES

    pairs: set[tuple[int, int]] = set()
    for op in model.operations:
        spec = GATES.get(op.gate)
        if spec is not None and spec.category != "measure" and spec.num_qubits == 2:
            a, b = op.qubits
            pairs.add((min(a, b), max(a, b)))
    return pairs
