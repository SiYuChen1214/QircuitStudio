"""工作紀錄：送出過的工作存在 `data\\ibm_jobs.json`，關掉程式再打開還能取回（真機排隊可能要幾小時）。

**不含 token**：紀錄只有工作代號、後端、shots、最佳化等級、狀態、當時送出的電路（snapshot）和取回的計數。
存電路（`CircuitModel.file_snapshot()`）的原因：之後要和模擬並排比較時，比的是「當時送出的電路」，不是編輯器裡現在的電路。

格式帶 `format_version`（鐵則 8）；檔案壞掉或版本太新時，不蓋掉它：改名備份，從空白開始。
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .texts import msg

FORMAT_VERSION = 1
MAX_JOBS = 100  # 最多留幾筆（舊的先丟）


@dataclass
class JobRecord:
    job_id: str
    backend: str
    shots: int
    level: int  # 轉譯的最佳化等級
    created: float  # time.time()
    status: str = "QUEUED"
    demo: bool = False  # 示範模式（假後端，本機）
    depth: int = 0
    two_qubit: int = 0
    circuit: dict[str, Any] = field(default_factory=dict)  # CircuitModel.file_snapshot()
    counts: dict[str, int] | None = None  # 取回後存在這裡；之後不必再連網路
    error: str = ""

    @property
    def final(self) -> bool:
        return self.status in ("DONE", "CANCELLED", "ERROR")


class JobStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.jobs: list[JobRecord] = []
        self.warning = ""  # 讀檔時的問題（給介面顯示）
        self.load()

    def load(self) -> None:
        self.jobs, self.warning = [], ""
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            version = data["format_version"]
            if not isinstance(version, int) or version > FORMAT_VERSION:
                raise ValueError(f"format_version {version!r} 太新")
            self.jobs = [JobRecord(**item) for item in data["jobs"]]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            backup = self.path.with_name(self.path.stem + f".broken-{int(time.time())}.json")
            try:
                self.path.rename(backup)
            except OSError:
                backup = self.path
            self.jobs = []
            self.warning = msg("store_broken", kind=type(exc).__name__, name=backup.name)

    def save(self) -> None:
        del self.jobs[:-MAX_JOBS]
        payload = {"format_version": FORMAT_VERSION, "jobs": [asdict(j) for j in self.jobs]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)  # 先寫暫存檔再換名：中途當掉不會留下半個檔案

    def add(self, record: JobRecord) -> None:
        self.jobs.append(record)
        self.save()

    def get(self, job_id: str) -> JobRecord | None:
        return next((j for j in self.jobs if j.job_id == job_id), None)

    def update(self, job_id: str, **changes: Any) -> None:
        record = self.get(job_id)
        if record is not None:
            for key, value in changes.items():
                setattr(record, key, value)
            self.save()

    def remove(self, job_id: str) -> None:
        self.jobs = [j for j in self.jobs if j.job_id != job_id]
        self.save()

    def pending(self) -> list[JobRecord]:
        return [j for j in self.jobs if not j.final]
