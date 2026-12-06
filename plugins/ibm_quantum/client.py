"""IBM Quantum 用戶端：token 存取、送出工作、查狀態、取回計數。**不碰 Qt**，可以單獨測試。

安全（鐵則 11，最重要）：
- token 只存在 Windows 認證管理員（透過 `keyring`），不寫進設定、日誌、匯出的設定檔、工作紀錄、環境變數。
- **絕不呼叫 `QiskitRuntimeService.save_account`**：它會把 token 寫進 `~/.qiskit/qiskit-ibm.json`。
  每次都直接傳 `token=`（套件在這種情況下不會寫檔，已讀過原始碼確認）。
- 拿到 token 的那一刻就 `secrets.register(token)`：之後它若出現在例外訊息裡，日誌與錯誤視窗都會把它洗成 `***`。
- 例外往外丟之前先洗過，而且用 `from None` 切斷原例外（原例外的訊息可能帶著 token）。

兩種用戶端，介面一樣：
- `RuntimeClient`：真正連 IBM Quantum（Open Plan 只能用「工作模式」，不能開 Session）。送出後排隊，
  可能幾分鐘到幾小時；所以工作紀錄存檔，關掉程式再打開還能取回。
- `LocalClient`：示範模式。用 `qiskit_ibm_runtime.fake_provider` 的假後端在本機用 Aer 跑，同一條
  `SamplerV2` 程式路徑、不需要網路和帳號、立刻完成。拿來練習介面，或確認流程沒問題。

硬體只認「ISA 電路」（轉成該後端的基底閘與連線），所以送出前一定要轉譯。這裡用
`generate_preset_pass_manager`（固定 `seed_transpiler`，結果可重現），最佳化等級可以選，預設 1，
並記錄在工作紀錄裡。這和鐵則 9 不衝突：鐵則 9 是模擬時要保護雜訊套用的位置；真機的雜訊是真的，
轉譯得越好，結果越準。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from qcs.app.secrets import register as register_secret
from qcs.app.secrets import scrub
from qcs.core.convert import measured_circuit, to_qiskit
from qcs.core.model.circuit import CircuitModel
from qcs.core.noise.fake import fake_backend_names, import_ibm_runtime

from .texts import msg

KEYRING_SERVICE = "QircuitStudio-IBMQuantum"
KEYRING_ACCOUNT = "api-token"
TRANSPILE_SEED = 1234
DEFAULT_LEVEL = 1  # 轉譯的最佳化等級預設值（介面可以改 0～3）
FINAL_STATES = ("DONE", "CANCELLED", "ERROR")
DEMO_BACKENDS = ("FakeManilaV2", "FakeQuitoV2", "FakeSherbrooke", "FakeBrisbane")


def _cause_chain(exc: BaseException, depth: int = 3) -> str:
    """例外底下的原因（`raise … from …`），最多 3 層。例如套件把「網路連不上」「API key 找不到」
    都包成同一句「請確認 token 有效」，真正的原因在這裡。回傳的文字會再洗過 token。"""
    parts: list[str] = []
    cause = exc.__cause__ or exc.__context__
    while cause is not None and len(parts) < depth:
        detail = str(cause).strip().replace(chr(10), " ")[:300]
        parts.append(f"{type(cause).__name__}: {detail}" if detail else type(cause).__name__)
        cause = cause.__cause__ or cause.__context__
    return scrub(" ← ".join(parts))


class IBMError(ValueError):
    """白話的錯誤訊息（已洗掉 token），可以直接顯示給使用者。"""


# ── token ─────────────────────────────────────────────────────────────────
ALLOWED_TOKEN_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
TOKEN_LENGTH = 44  # IBM Cloud API key 的長度（只有英數字與 - _）


def clean_token(raw: str) -> str:
    """貼上的文字整理成 token：拿掉所有空白與換行（API key 裡沒有空白；從換行顯示的地方複製時會夾進來）、
    前後成對的引號。"""
    text = "".join(raw.split())
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"', "`"):
        text = text[1:-1]
    return text


def token_looks_valid(token: str) -> bool:
    """長度與字元看起來像不像 IBM Cloud 的 API key。**只看形狀**，不會也不能確認它真的有效。"""
    return len(token) == TOKEN_LENGTH and set(token) <= ALLOWED_TOKEN_CHARS


class TokenStore:
    """API token 的存取：只經過 keyring（Windows 認證管理員）。

    keyring 的模組可以注入（測試用記憶體版，不碰真正的認證管理員）。"""

    def __init__(self, keyring_module: Any | None = None) -> None:
        self._keyring = keyring_module

    def _kr(self) -> Any:
        if self._keyring is None:
            import keyring

            self._keyring = keyring
        return self._keyring

    def get(self) -> str | None:
        try:
            token = self._kr().get_password(KEYRING_SERVICE, KEYRING_ACCOUNT)
        except Exception as exc:  # keyring 的錯誤種類很多，統一說白話
            raise IBMError(msg("keyring_read", kind=type(exc).__name__)) from None
        register_secret(token)
        return token or None

    def set(self, token: str) -> None:
        token = clean_token(token)
        if not token:
            raise IBMError(msg("token_empty"))
        register_secret(token)  # 先登記，之後任何錯誤訊息都會洗掉它
        try:
            self._kr().set_password(KEYRING_SERVICE, KEYRING_ACCOUNT, token)
        except Exception as exc:
            raise IBMError(msg("keyring_write", kind=type(exc).__name__)) from None

    def delete(self) -> None:
        try:
            self._kr().delete_password(KEYRING_SERVICE, KEYRING_ACCOUNT)
        except Exception as exc:
            if type(exc).__name__ != "PasswordDeleteError":  # 本來就沒有存：不算錯
                raise IBMError(msg("keyring_delete", kind=type(exc).__name__)) from None

    def shape(self) -> tuple[int, bool] | None:
        """已存的 token 的（長度，看起來正常嗎）；沒有就是 None。不會把內容交出去。"""
        token = self.get()
        return None if not token else (len(token), token_looks_valid(token))

    def has(self) -> bool:
        try:
            return bool(self._kr().get_password(KEYRING_SERVICE, KEYRING_ACCOUNT))
        except Exception:
            return False


# ── 資料 ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class BackendInfo:
    name: str
    num_qubits: int
    pending_jobs: int
    operational: bool = True


@dataclass(frozen=True)
class Submission:
    job_id: str
    backend: str
    level: int
    depth: int  # 轉譯後的深度
    two_qubit: int  # 轉譯後的雙位元閘數
    counts: dict[str, int] | None = None  # 示範模式立刻有；真機要之後再取


@dataclass(frozen=True)
class JobState:
    status: str  # INITIALIZING / QUEUED / RUNNING / DONE / CANCELLED / ERROR
    error: str = ""

    @property
    def final(self) -> bool:
        return self.status in FINAL_STATES


class Client(Protocol):
    demo: bool

    def list_backends(self) -> list[BackendInfo]: ...
    def submit(self, circuit: Any, backend: str, shots: int, level: int) -> Submission: ...
    def status(self, job_id: str) -> JobState: ...
    def counts(self, job_id: str) -> dict[str, int]: ...
    def cancel(self, job_id: str) -> None: ...


# ── 電路 ──────────────────────────────────────────────────────────────────
def hardware_circuit(model: CircuitModel) -> Any:
    """要送出的電路（還沒轉譯成該後端的基底閘）。有測量就用使用者畫的，沒有就全部位元測量。

    中途測量、重置、條件（動態電路）不支援：Open Plan 的真機不保證能跑，結果也和模擬不好對照。"""
    if model.state_blocker() is not None:
        raise IBMError(msg("dynamic"))
    qc = to_qiskit(model)
    if not model.has_explicit_measure():
        qc = measured_circuit(qc, "Z")
    return qc


def normalize_counts(raw: dict[str, int]) -> dict[str, int]:
    """Qiskit 慣例的計數：最右邊是 q0（古典位元 c0）；拿掉暫存器之間的空格。"""
    out: dict[str, int] = {}
    for key, value in raw.items():
        bits = key.replace(" ", "")
        out[bits] = out.get(bits, 0) + int(value)
    return out


def two_qubit_count(circuit: Any) -> int:
    return sum(
        1
        for inst in circuit.data
        if inst.operation.num_qubits == 2 and inst.operation.name != "barrier"
    )


def isa_circuit(circuit: Any, backend: Any, level: int) -> Any:
    from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager

    pm = generate_preset_pass_manager(
        backend=backend, optimization_level=level, seed_transpiler=TRANSPILE_SEED
    )
    return pm.run(circuit)


def _counts_of(result: Any) -> dict[str, int]:
    """SamplerV2 的結果 → 計數。join_data 把所有古典暫存器接成一個位元字串（順序和模擬一致）。"""
    return normalize_counts(dict(result[0].join_data().get_counts()))


def _submit_via_sampler(backend: Any, circuit: Any, shots: int, level: int) -> tuple[Any, Any]:
    import_ibm_runtime()
    from qiskit_ibm_runtime import SamplerV2

    isa = isa_circuit(circuit, backend, level)
    job = SamplerV2(mode=backend).run([isa], shots=shots)
    return job, isa


# ── 示範模式（假後端，本機）──────────────────────────────────────────────
@dataclass
class LocalClient:
    """用假後端在本機跑。同一條程式路徑（轉譯成基底閘、SamplerV2、join_data），沒有網路。"""

    demo: bool = True
    _jobs: dict[str, dict[str, int]] = field(default_factory=dict)

    def list_backends(self) -> list[BackendInfo]:
        from qcs.core.noise.fake import load_fake_backend

        names = [n for n in DEMO_BACKENDS if n in fake_backend_names()]
        return [BackendInfo(n, load_fake_backend(n).num_qubits, 0) for n in names]

    def submit(self, circuit: Any, backend: str, shots: int, level: int) -> Submission:
        from qcs.core.noise.fake import load_fake_backend

        be = load_fake_backend(backend)
        try:
            job, isa = _submit_via_sampler(be, circuit, shots, level)
            counts = _counts_of(job.result())
        except Exception as exc:
            raise IBMError(scrub(f"{type(exc).__name__}: {exc}")) from None
        job_id = f"demo-{uuid.uuid4()}"
        self._jobs[job_id] = counts
        return Submission(job_id, backend, level, isa.depth(), two_qubit_count(isa), counts)

    def status(self, job_id: str) -> JobState:
        return JobState("DONE")  # 示範的工作送出時就做完了

    def counts(self, job_id: str) -> dict[str, int]:
        if job_id not in self._jobs:
            raise IBMError(msg("demo_gone"))
        return self._jobs[job_id]

    def cancel(self, job_id: str) -> None:
        return None


# ── 真機 ──────────────────────────────────────────────────────────────────
class RuntimeClient:
    """真正連 IBM Quantum。每個方法都會連網路，**只能在背景執行緒呼叫**。"""

    demo = False

    def __init__(self, token: str, instance: str = "") -> None:
        register_secret(token)
        self._token = token
        self._instance = instance.strip()
        self._svc: Any = None

    def _service(self) -> Any:
        if self._svc is None:
            import_ibm_runtime()
            from qiskit_ibm_runtime import QiskitRuntimeService

            kwargs: dict[str, Any] = {"channel": "ibm_quantum_platform", "token": self._token}
            if self._instance:
                kwargs["instance"] = self._instance  # CRN 或服務名稱；不是祕密
            else:
                kwargs["plans_preference"] = ["open"]  # 沒指定就優先用 Open Plan（免費）
            self._svc = QiskitRuntimeService(**kwargs)  # 絕不用 save_account（會把 token 寫進檔案）
        return self._svc

    def _wrap(self, action: str, exc: Exception) -> IBMError:
        text = msg("act_wrap", action=action, kind=type(exc).__name__, detail=exc)
        cause = _cause_chain(exc)
        if cause:
            text += msg("act_cause", cause=cause)  # 套件常把真正的原因包在裡面，一起顯示
        if type(exc).__name__ == "InvalidAccountError":
            text += msg("hint_account")
        return IBMError(scrub(text))

    def list_backends(self) -> list[BackendInfo]:
        try:
            out = []
            for be in self._service().backends(simulator=False, operational=True):
                status = be.status()
                out.append(BackendInfo(be.name, be.num_qubits, int(status.pending_jobs), True))
            return sorted(out, key=lambda b: (b.pending_jobs, b.name))
        except Exception as exc:
            raise self._wrap(msg("act_backends"), exc) from None

    def submit(self, circuit: Any, backend: str, shots: int, level: int) -> Submission:
        try:
            be = self._service().backend(backend)
            job, isa = _submit_via_sampler(be, circuit, shots, level)
            return Submission(job.job_id(), backend, level, isa.depth(), two_qubit_count(isa))
        except Exception as exc:
            raise self._wrap(msg("act_submit"), exc) from None

    def status(self, job_id: str) -> JobState:
        try:
            job = self._service().job(job_id)
            state = str(job.status())
            error = ""
            if state == "ERROR":
                error = scrub(str(job.error_message() or ""))
            return JobState(state, error)
        except Exception as exc:
            raise self._wrap(msg("act_status"), exc) from None

    def counts(self, job_id: str) -> dict[str, int]:
        try:
            return _counts_of(self._service().job(job_id).result())
        except Exception as exc:
            raise self._wrap(msg("act_result"), exc) from None

    def cancel(self, job_id: str) -> None:
        try:
            self._service().job(job_id).cancel()
        except Exception as exc:
            raise self._wrap(msg("act_cancel"), exc) from None


def make_client(token: str | None, instance: str, demo: bool) -> Client:
    """示範模式不需要 token；真機沒有 token 就用白話說明。"""
    if demo:
        return LocalClient()
    if not token:
        raise IBMError(msg("no_token"))
    return RuntimeClient(token, instance)
