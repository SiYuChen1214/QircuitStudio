"""取樣後端：模擬時「把測量過的電路跑 shots 次、回傳計數」這一步，可以由外掛換掉。

只換**取樣**這一步。精確的狀態向量、含雜訊的密度矩陣與保真度、比較、掃描、讀取錯誤緩解都不動
（它們一律用 Qiskit／Aer），所以內建的 Aer 路徑完全不受外掛影響。

後端的合約（外掛要遵守的）：
- 收到的電路已經加好測量（`measure_all` 或使用者畫的測量），也已經套好雜訊前的整理；
- 回傳 Qiskit 慣例的原始計數 `{位元字串: 次數}`（最右邊是 q0）。**不用**自己處理 `marginal_counts` 或空格，
  那些由 `service` 統一處理，後端才不會把位元順序或暫存器弄錯；
- 要轉譯就用 `optimization_level=0`（鐵則 9：最佳化會改變雜訊套用的位置，也會刪掉閘）；
- 同樣的電路、shots、seed 要得到同樣的計數（可重現）；
- 不支援的電路（例如含條件）丟 `ValueError`，訊息要是白話。

外掛的模組在工作行程（spawn）裡沒有載入，所以選了外掛後端時，模擬一律在主行程的背景執行緒裡跑
（見 `qcs.gui.jobs.runner`）；比較模式固定用內建的 Aer。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from qcs.core.messages import lmsg
from qcs.core.registry import Registry

DEFAULT_BACKEND = "aer"
MPS_BACKEND = "aer_mps"
DEFAULT_MPS_MAX_BOND_DIMENSION = 64
DEFAULT_MPS_TRUNCATION_THRESHOLD = 1e-12
# 交給 Aer 的記憶體上限（MB），大到它自己的檢查擋不下畫布上的任何電路。那道檢查不看鍵維度上限，RXX
# 之類的閘多套用幾次就會誤擋。官方的關閉方式（-1）在平行跑雜訊軌跡時無效；設到 2³² 以上則會讓 Aer
# 內部的 32 位元整數溢位，小電路一次都不取樣。見 ARCHITECTURE.md 5.3
MPS_MEMORY_LIMIT_MB = 10**9

# run_counts(電路, shots, seed, 雜訊模型或 None) → 原始計數
RunCounts = Callable[[Any, int, int, Any], dict[str, int]]
AerOptions = tuple[tuple[str, Any], ...]  # AerSimulator 的（參數名稱, 值）


@dataclass(frozen=True)
class SamplingBackend:
    id: str
    title_key: str  # 介面顯示名稱的字串鍵
    run_counts: RunCounts
    supports_noise: bool = False  # 能不能套用 Aer 的雜訊模型；不能的話，雜訊開著就拒絕執行
    owner: str = "builtin"
    title_literal: str | None = None  # 外掛不想提供字串表時，直接給文字
    max_qubits: int | None = None  # 位元數上限（None＝不限）；超過就用白話拒絕
    # 這個後端用的 AerSimulator 參數（不含 noise_model）。執行、含雜訊前的整理、記憶體估算、產生的腳本
    # 與執行紀錄都讀這一份，才不會各寫各的。None＝不是單純的 AerSimulator（外掛），腳本沒辦法獨立重現
    # 它的計數
    aer_options: AerOptions | None = None

    @property
    def aer_method(self) -> str:
        """Aer 的模擬方法。各方法內建的閘不同，含雜訊時哪些閘要先換成矩陣閘由它決定。"""
        return str(dict(self.aer_options or ()).get("method", "automatic"))

    @property
    def max_bond_dimension(self) -> int | None:
        """MPS 的鍵維度上限。不是 MPS，或沒有公布上限，就是 None。"""
        if self.aer_method != "matrix_product_state":
            return None
        return dict(self.aer_options or ()).get("matrix_product_state_max_bond_dimension")

    def may_truncate(self, num_qubits: int) -> bool:
        """MPS 的鍵維度上限可不可能丟掉東西：n 個位元切成兩半，Schmidt 係數最多 2^⌊n/2⌋ 個。"""
        limit = self.max_bond_dimension
        return limit is not None and 2 ** (num_qubits // 2) > limit


class BackendError(ValueError):
    """選的後端不能用在目前的實驗（雜訊、位元數…）。訊息是白話。"""


def mps_options(
    *,
    max_bond_dimension: int | None = DEFAULT_MPS_MAX_BOND_DIMENSION,
    truncation_threshold: float = DEFAULT_MPS_TRUNCATION_THRESHOLD,
) -> AerOptions:
    """矩陣乘積態（MPS）法的 AerSimulator 參數。"""
    options: AerOptions = (
        ("method", "matrix_product_state"),
        ("matrix_product_state_truncation_threshold", truncation_threshold),
    )
    if max_bond_dimension is not None:  # 沒有上限時，用量可能真的很大，保留 Aer 的檢查
        options += (
            ("matrix_product_state_max_bond_dimension", max_bond_dimension),
            ("max_memory_mb", MPS_MEMORY_LIMIT_MB),
        )
    return options


def has_control_flow(qc: Any) -> bool:
    """電路裡有沒有控制流程（條件閘 if_test）。"""
    from qiskit.circuit import ControlFlowOp

    return any(isinstance(inst.operation, ControlFlowOp) for inst in qc.data)


def run_checked(sim: Any, compiled: Any, **run_options: Any) -> Any:
    """執行並確認成功，回傳 Aer 的結果；失敗就丟帶著 Aer 原訊息的 AerError。

    Aer 的 enable_truncation 會把沒量到的量子位元截掉，有些條件電路因此連 if_test 展開後的跳轉標籤
    也被刪掉（「Failed to load circuits: unordered_map::at」）。失敗時才關掉它、用同樣的 seed 再跑一次：
    一律關掉的話，本來就能跑的電路，含雜訊的計數會和以前、和原生 Qiskit 不同。"""
    from qiskit_aer import AerError

    result = sim.run(compiled, **run_options).result()
    if not result.success and has_control_flow(compiled):
        result = sim.run(compiled, **run_options, enable_truncation=False).result()
    if not result.success:
        raise AerError(str(result.status))
    return result


def recount_rewrites(sim: Any, compiled: Any, result: Any, **run_options: Any) -> dict[str, int]:
    """result 的計數；同一個古典位元寫入多次、讀取錯誤被重複套用時，改寫電路後重新取樣。

    Aer 走測量取樣時，先用最後一次寫入決定位元的值，再把每一次測量的讀取錯誤依序套上去。讓較早的
    測量改寫進暫存位元、算完丟掉，每個位元就只套一次。只有真的走了取樣路徑才改寫：逐次模擬本來就
    正確，改寫反而會讓同種子的計數改變。"""
    counts = result.get_counts()
    noise = getattr(sim.options, "noise_model", None)
    if noise is None or "measure" not in noise.noise_instructions:
        return counts
    if not result.results[0].metadata.get("measure_sampling"):
        return counts
    writes = {}
    conditional = set()  # if 裡面的測量不一定會發生，它寫的位元維持原樣
    for i, inst in enumerate(compiled.data):
        if inst.operation.name == "measure":
            writes.setdefault(inst.clbits[0], []).append(i)
        elif inst.operation.name == "if_else":
            for sub in inst.operation.blocks[0].data:
                if sub.operation.name == "measure":
                    bit = inst.operation.blocks[0].find_bit(sub.clbits[0]).index
                    conditional.add(inst.clbits[bit])
    early = sorted(i for bit, found in writes.items() if bit not in conditional for i in found[:-1])
    if not early:
        return counts

    from qiskit import ClassicalRegister
    from qiskit_aer import AerError

    scratch = ClassicalRegister(len(early), "scratch")
    split = compiled.copy_empty_like()
    split.add_register(scratch)
    spare = dict(zip(early, scratch, strict=True))
    latest = {}  # 原位元 → 目前存著它的值的位元；if 要讀這一個
    for i, inst in enumerate(compiled.data):
        operation, clbits = inst.operation, inst.clbits
        if operation.name == "measure":
            latest[clbits[0]] = spare.get(i, clbits[0])
            clbits = [latest[clbits[0]]]
        elif operation.name == "if_else":
            bit, value = operation.condition
            read = latest.get(bit, bit)
            if read != bit:
                operation = operation.copy()
                operation.condition = (read, value)
                clbits = [read if c == bit else c for c in clbits]
        split.append(operation, inst.qubits, clbits)
    merged = {}
    again = sim.run(split, **run_options).result()
    if not again.success:  # 改寫後的條件電路也可能踩到截斷的載入錯誤
        again = sim.run(split, **run_options, enable_truncation=False).result()
    if not again.success:
        raise AerError(str(again.status))
    for key, n in again.get_counts().items():
        rest = key.partition(" ")[2]  # 暫存暫存器最後加入，在計數字串的最前面
        merged[rest] = merged.get(rest, 0) + n
    return merged


def _aer_simulator(options: AerOptions, noise_model: Any) -> Any:
    from qiskit_aer import AerSimulator

    noise = {} if noise_model is None else {"noise_model": noise_model}
    return AerSimulator(**dict(options), **noise)


def mps_simulator(
    *,
    max_bond_dimension: int | None = DEFAULT_MPS_MAX_BOND_DIMENSION,
    truncation_threshold: float = DEFAULT_MPS_TRUNCATION_THRESHOLD,
    noise_model: Any = None,
) -> Any:
    """建立 Qiskit Aer 的矩陣乘積態（MPS）模擬器。"""
    options = mps_options(
        max_bond_dimension=max_bond_dimension, truncation_threshold=truncation_threshold
    )
    return _aer_simulator(options, noise_model)


def _aer_backend(
    backend_id: str, title_key: str, title: str, options: AerOptions
) -> SamplingBackend:
    """內建的 Aer 後端：`run_counts` 和對外公布的 `aer_options` 是同一份參數。"""

    def run_counts(qc: Any, shots: int, seed: int, noise_model: Any) -> dict[str, int]:
        from qiskit import transpile

        sim = _aer_simulator(options, noise_model)
        compiled = transpile(qc, sim, optimization_level=0)
        run = {"shots": shots, "seed_simulator": seed}
        return recount_rewrites(sim, compiled, run_checked(sim, compiled, **run), **run)

    return SamplingBackend(
        backend_id,
        title_key,
        run_counts,
        supports_noise=True,
        title_literal=title,
        aer_options=options,
    )


SAMPLING_BACKENDS: Registry[SamplingBackend] = Registry("kind.backend")
SAMPLING_BACKENDS.register(_aer_backend(DEFAULT_BACKEND, "backend.aer", "Aer", ()))
SAMPLING_BACKENDS.register(_aer_backend(MPS_BACKEND, "backend.aer_mps", "Aer MPS", mps_options()))


def resolve_backend(backend_id: str) -> SamplingBackend:
    """依代號找後端；找不到（例如外掛停用了、或在沒有載入外掛的工作行程裡）就丟白話的錯誤。"""
    backend = SAMPLING_BACKENDS.get(backend_id)
    if backend is None:
        raise BackendError(lmsg("core.sim.backends.01", backend=backend_id))
    return backend


def effective_backend_id(backend_id: str) -> str:
    """設定裡存的後端代號，現在能不能用：不能（外掛停用了）就用內建的 Aer；設定的值不動，
    重新啟用外掛後自動回來。"""
    return backend_id if backend_id in SAMPLING_BACKENDS else DEFAULT_BACKEND


def check_supported(
    backend_id: str, *, noise_enabled: bool, num_qubits: int, title: str | None = None
) -> None:
    """在工作開始前檢查：後端能不能處理這個實驗。不能就丟 `BackendError`（白話）。

    title：訊息裡顯示的後端名稱（呼叫端依介面語言查好）；沒給就退回 title_literal 或代號。"""
    backend = resolve_backend(backend_id)
    title = title or backend.title_literal or backend.id
    if noise_enabled and not backend.supports_noise:
        raise BackendError(lmsg("core.sim.backends.02", backend=title))
    if backend.max_qubits is not None and num_qubits > backend.max_qubits:
        raise BackendError(
            lmsg("core.sim.backends.03", backend=title, limit=backend.max_qubits, n=num_qubits)
        )
