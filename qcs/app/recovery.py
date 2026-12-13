"""自動儲存與當機復原（不依賴 Qt）。

為什麼需要：Undo/Redo 和「關閉時問要不要存」都擋不住程式當掉或斷電，那種時候沒存的電路就沒了。
這裡把「有未存變更的電路」定期寫到 `data\\recovery\\autosave.json`；正常結束（存檔、不存檔、新增、
開啟別的檔案）會刪掉它，所以**下次啟動時它還在，就代表上次沒有正常結束**，這時問使用者要不要復原。

幾個刻意的選擇：
- **絕不改使用者自己的 .qcs 檔**：復原檔是另外一個檔案。使用者按「儲存」才會寫回原檔。
- 寫入用「先寫暫存檔再改名」：寫到一半當機，不會把上一份好的復原檔弄壞。
- 內容就是專案檔（`core.io.project.to_dict`）外面包一層：存檔格式、驗證、版本升級都用同一套，
  不另外發明格式。外層自己也帶 `format_version`。
- 沒有祕密值：專案檔不含 token（見 CONVENTIONS.md 鐵則 11）。
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from qcs.app.context import AppContext
from qcs.app.experiment import apply_experiment
from qcs.app.physics_model import model_of
from qcs.app.project import app_version, current_project
from qcs.app.step_inspector import inspector_of
from qcs.core.io.migrations import FormatError
from qcs.core.io.project import Project, from_dict, to_dict
from qcs.core.messages import lmsg

log = logging.getLogger(__name__)

FORMAT_VERSION = 1
FILE_NAME = "autosave.json"
BAD_NAME = "autosave.bad.json"  # 讀不回來的復原檔：留著給人檢查，不要默默刪掉
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


@dataclass(frozen=True)
class RecoveryInfo:
    saved_at: datetime
    project_path: Path | None  # 當時正在編輯的檔案；沒有存過的新電路是 None
    project: Project

    @property
    def num_qubits(self) -> int:
        return self.project.model.num_qubits

    @property
    def num_gates(self) -> int:
        return len(self.project.model.operations)

    @property
    def saved_at_text(self) -> str:
        return self.saved_at.strftime(TIME_FORMAT)


class RecoveryStore:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    @property
    def path(self) -> Path:
        return self.folder / FILE_NAME

    @property
    def bad_path(self) -> Path:
        return self.folder / BAD_NAME

    def exists(self) -> bool:
        return self.path.is_file()

    def write(self, ctx: AppContext) -> None:
        """把目前的電路與實驗設定存成復原檔。失敗（磁碟滿了、沒有權限）會丟 OSError，由呼叫的人決定怎麼處理。"""
        payload: dict[str, Any] = {
            "format_version": FORMAT_VERSION,
            "kind": "autosave",
            "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "project_path": str(ctx.project_path) if ctx.project_path is not None else None,
            "project": to_dict(current_project(ctx), app_version()),
        }
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)  # 同一個資料夾內改名是原子的

    def read(self) -> RecoveryInfo | None:
        """沒有復原檔回傳 None；有但讀不回來丟 FormatError（訊息是白話文）。"""
        if not self.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise FormatError(lmsg("app.recovery.01", exc=exc)) from exc
        if not isinstance(data, dict) or data.get("kind") != "autosave":
            raise FormatError(lmsg("app.recovery.01", exc="kind"))
        version = data.get("format_version")
        if version != FORMAT_VERSION:  # 目前只有第 1 版；之後改格式時在這裡加升級函式
            raise FormatError(lmsg("app.recovery.02", version=version))
        raw_path = data.get("project_path")
        if raw_path is not None and not isinstance(raw_path, str):
            raise FormatError(lmsg("app.recovery.01", exc="project_path"))
        if not isinstance(data.get("project"), dict):
            raise FormatError(lmsg("app.recovery.01", exc="project"))
        try:
            saved_at = datetime.fromisoformat(str(data["saved_at"]))
            project = from_dict(data["project"])  # 專案檔自己的驗證與版本升級
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, FormatError):
                raise
            raise FormatError(lmsg("app.recovery.01", exc=exc)) from exc
        return RecoveryInfo(saved_at, Path(raw_path) if raw_path else None, project)

    def clear(self) -> None:
        for path in (self.path, self.path.with_name(self.path.name + ".tmp")):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                log.warning("刪不掉復原檔：%s", path, exc_info=True)

    def quarantine(self) -> Path | None:
        """讀不回來的復原檔改名成 autosave.bad.json（蓋掉更舊的壞檔），回傳新位置。"""
        try:
            os.replace(self.path, self.bad_path)
        except OSError:
            log.warning("壞掉的復原檔改名失敗：%s", self.path, exc_info=True)
            return None
        return self.bad_path


def restore_into(ctx: AppContext, info: RecoveryInfo) -> None:
    """把復原檔的內容放回編輯器，並且標成「有未存變更」（它確實還沒存進任何檔案）。

    原本的檔案還在就接回去：使用者按「儲存」會寫回原檔，和 Word 的復原一樣；
    原檔不見了（被刪、被搬走）就當成沒存過的新電路，讓使用者重新選位置。
    """
    apply_experiment(ctx.settings, info.project.experiment)
    ctx.document.load(info.project.model.snapshot())
    inspector_of(ctx).load_data(info.project.inspector)
    model_of(ctx).load(info.project.hamiltonian)
    ctx.selection.clear()
    ctx.project_path = (
        info.project_path if info.project_path is not None and info.project_path.exists() else None
    )
    ctx.document.mark_dirty()
