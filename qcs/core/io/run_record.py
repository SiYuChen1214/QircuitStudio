"""執行紀錄：一筆結果（或一份還沒執行的設定）是用什麼算出來的。

有結果時，內容全部取自 `SimResult`，也就是執行當下的實驗設定與套件版本，不看目前的設定。之後改了
shots、停用外掛，或開著隨機種子，紀錄仍然是那一次的。

紀錄會被貼出去或寫進腳本，所以不放檔案路徑、使用者名稱與電腦名稱。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from qcs.core.io.codegen import one_line
from qcs.core.messages import lmsg
from qcs.core.model.experiment import ALL_1Q, ALL_2Q, Experiment, NoiseProfile, NoiseRule
from qcs.core.noise.channels import rule_params
from qcs.core.noise.fake import fake_backend_name
from qcs.core.sim.backends import SAMPLING_BACKENDS
from qcs.core.sim.versions import runtime_versions

if TYPE_CHECKING:
    from qcs.core.model.circuit import CircuitModel
    from qcs.core.sim.service import SimResult
    from qcs.core.sim.truncation import MpsFidelity

HASH_LENGTH = 12  # 指紋只用來比對是不是同一份設定，印前幾碼就夠
_NOT_PIP = ("Qircuit Studio", "Python")

Rows = list[tuple[str, str]]


@dataclass(frozen=True)
class RunRecord:
    experiment: Experiment
    versions: dict[str, str]
    num_qubits: int
    depth: int
    finished_at: float | None = None  # None＝還沒執行
    config_hash: str = ""
    mps_fidelity: MpsFidelity | None = None

    @classmethod
    def from_result(cls, result: SimResult) -> RunRecord | None:
        """這筆結果的紀錄。結果沒有帶實驗設定（不是模擬服務算出來的）就沒有紀錄可給。"""
        if result.experiment is None:
            return None
        return cls(
            result.experiment,
            result.versions,
            result.num_qubits,
            result.depth,
            result.finished_at,
            result.config_hash,
            result.mps_fidelity,
        )

    @classmethod
    def planned(cls, model: CircuitModel, experiment: Experiment) -> RunRecord:
        """還沒執行的設定：版本是目前安裝的。"""
        return cls(experiment, runtime_versions(experiment), model.num_qubits, model.depth())


def _backend_text(backend_id: str, title: str | None) -> str:
    backend = SAMPLING_BACKENDS.get(backend_id)  # 結果還在、外掛已停用時是 None
    name = title or (backend.title_literal if backend is not None else None) or backend_id
    if backend is None or backend.aer_options is None:
        return lmsg("core.io.run_record.13", backend=name)
    if not backend.aer_options:
        return name
    options = ", ".join(f"{key}={value}" for key, value in backend.aer_options)
    return lmsg("core.io.run_record.14", backend=name, options=options)


def _fidelity_rows(record: RunRecord) -> Rows:
    """MPS 截斷後的估計保真度。該檢查而沒有做完也要說，不然看起來像沒有失真。"""
    if record.mps_fidelity is not None:
        text = record.mps_fidelity.describe()
    else:
        backend = SAMPLING_BACKENDS.get(record.experiment.backend)
        if record.finished_at is None or backend is None:
            return []
        if not backend.may_truncate(record.num_qubits):
            return []
        text = lmsg("core.io.run_record.26")
    return [(lmsg("core.io.run_record.25"), text)]


def _rule_text(rule: NoiseRule) -> str:
    """通道與參數用程式裡的名稱（和雜訊設定檔、Aer 的函式一致），才不會因為翻譯而對不上。"""
    params = ", ".join(f"{name}={value!r}" for name, value in rule_params(rule).items())
    gates = {ALL_1Q: lmsg("core.io.run_record.18"), ALL_2Q: lmsg("core.io.run_record.19")}.get(
        rule.gates if isinstance(rule.gates, str) else "", ", ".join(rule.gates)
    )
    qubits = (
        lmsg("core.io.run_record.20")
        if rule.qubits is None
        else ", ".join(f"q{q}" for q in rule.qubits)
    )
    return lmsg("core.io.run_record.17", channel=rule.channel, params=params, gates=gates, q=qubits)


def _noise_rows(noise: NoiseProfile) -> Rows:
    label = lmsg("core.io.run_record.08")
    if not noise.enabled:
        return [(label, lmsg("core.io.run_record.09"))]
    fake = fake_backend_name(noise.source)
    if fake is not None:  # 假後端不套用快速設定與規則，列出來會讓人以為有作用
        return [(label, lmsg("core.io.run_record.10", backend=fake))]
    quick = lmsg("core.io.run_record.11", p1=noise.p1, p2=noise.p2, readout=noise.readout)
    active = [rule for rule in noise.rules if rule.enabled]
    return [
        (label, quick),
        *((lmsg("core.io.run_record.12", n=i), _rule_text(r)) for i, r in enumerate(active, 1)),
    ]


def record_rows(record: RunRecord, *, backend_title: str | None = None) -> Rows:
    """（項目, 內容）的清單，每一格都是單獨一行。backend_title：取樣後端在介面上的名稱。"""
    exp = record.experiment
    if record.finished_at is None:
        finished = lmsg("core.io.run_record.03")
    else:
        finished = datetime.fromtimestamp(record.finished_at).astimezone()
        finished = finished.isoformat(timespec="seconds")
    rows: Rows = [
        (lmsg("core.io.run_record.02"), finished),
        (
            lmsg("core.io.run_record.04"),
            lmsg("sep.list").join(f"{name} {value}" for name, value in record.versions.items()),
        ),
        (
            lmsg("core.io.run_record.05"),
            lmsg("core.io.run_record.06", n=record.num_qubits, depth=record.depth),
        ),
        (lmsg("core.io.run_record.07"), _backend_text(exp.backend, backend_title)),
        *_fidelity_rows(record),
        ("shots", str(exp.shots)),
        ("seed", str(exp.seed)),
        (lmsg("core.io.run_record.15"), ", ".join(exp.bases)),
        *_noise_rows(exp.noise),
        (lmsg("core.io.run_record.16"), "optimization_level=0"),
    ]
    if record.config_hash:
        digest = record.config_hash[:HASH_LENGTH]
        rows.append((lmsg("core.io.run_record.21"), lmsg("core.io.run_record.24", digest=digest)))
    return [(one_line(label), one_line(value)) for label, value in rows]


def record_text(rows: Rows) -> str:
    """純文字，一行一項，給剪貼簿與腳本檔頭用。"""
    return "\n".join(lmsg("core.io.run_record.22", label=k, value=v) for k, v in rows)


def script_with_record(code: str, record: RunRecord, *, backend_title: str | None = None) -> str:
    """把紀錄寫成註解，放在腳本最前面，並附上安裝相同版本的指令。"""
    packages = " ".join(f"{k}=={v}" for k, v in record.versions.items() if k not in _NOT_PIP)
    head = [
        lmsg("core.io.run_record.01"),
        *record_text(record_rows(record, backend_title=backend_title)).split("\n"),
        lmsg("core.io.run_record.23", packages=packages),
    ]
    return "".join(f"# {one_line(line)}\n" for line in head) + "#\n" + code
