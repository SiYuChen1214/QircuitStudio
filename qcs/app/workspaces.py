"""工作區（Workspace）：把「目前的面板版面」存起來、之後一鍵切換。不需要 Qt。

- 內建四組（編輯、分析、報告截圖、程式碼）只是「要顯示哪些面板」的描述，不存成檔案；
  實際套用版面由 gui 層的 DockingHost 負責。
- 使用者自己存的工作區：`data\\workspaces\\<名稱>.json`，內容是 DockingHost.save_state() 的結果，
  原樣放在 `layout` 欄位（本層不解讀）。`last.json` 是「上次的版面」，不算工作區。
- 工作區可以帶 `overrides`（設定覆寫，例如報告截圖模式固定用淺色主題）。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qcs.app.settings import write_json
from qcs.core.events import Signal
from qcs.core.messages import lmsg

FORMAT_VERSION = 1
LAST_FILE = "last.json"
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

ALL_PANELS = (
    "circuit.canvas",
    "app.toolbar",
    "gates.palette",
    "gate.inspector",
    "code.view",
    "experiment.card",
    "results.histogram",
    "results.statevector",
    "results.numbers",
    "results.bloch",
    "results.advanced",
    "results.info",
    "results.compare",
    "results.steps",
    "results.scan",
    "results.transpile",
    "noise.editor",
)


@dataclass(frozen=True)
class BuiltinWorkspace:
    id: str  # "builtin.edit"
    title_key: str
    panels: tuple[str, ...]  # 要顯示的面板，其餘隱藏
    overrides: dict[str, Any] = field(default_factory=dict, compare=False)
    # 全部面板都顯示（含外掛加的面板，所以不靠 panels 清單）。預設版面就是這一組
    everything: bool = False
    # 切換過來時，畫布占中央欄高度的比例（None＝不動）。分析要看圖表，結果區一開始就要夠大
    canvas_ratio: float | None = None
    # 外掛加的面板（不在 ALL_PANELS 裡）：使用者開著的，切換時要不要留著。報告截圖模式要乾淨，不留
    keep_plugin_panels: bool = True


BUILTINS: tuple[BuiltinWorkspace, ...] = (
    BuiltinWorkspace(
        "builtin.edit",
        "workspace.builtin.edit",
        (
            "app.toolbar",
            "circuit.canvas",
            "gates.palette",
            "gate.inspector",
            "experiment.card",
            "noise.editor",
        ),  # 編輯時預設收合程式碼（要看用「程式碼」工作區）
    ),
    BuiltinWorkspace(
        "builtin.analysis",
        "workspace.builtin.analysis",
        (
            "app.toolbar",
            "circuit.canvas",
            "experiment.card",
            "results.histogram",
            "results.statevector",
            "results.numbers",
            "results.bloch",
            "results.advanced",
            "results.info",
            "results.compare",
            "results.steps",
            "results.scan",
            "results.transpile",
            "noise.editor",
        ),
        canvas_ratio=0.40,  # 結果區約占 60%（原本的預設只有 22%；0.55 時功能區變高，圖表仍被壓扁）
    ),
    BuiltinWorkspace(
        "builtin.report",
        "workspace.builtin.report",
        ("circuit.canvas", "results.histogram", "results.statevector"),
        overrides={"appearance.theme": "paper"},  # 報告截圖用紙本主題：白底、黑字、無半透明
        keep_plugin_panels=False,
    ),
    # 放在最後：Ctrl+Alt+1～3 的編號（編輯、分析、報告）不變
    BuiltinWorkspace(
        "builtin.code",
        "workspace.builtin.code",
        ("app.toolbar", "circuit.canvas", "code.view"),
    ),
    # 放在最後：Ctrl+Alt+1～4 的編號不變，「全面」是 Ctrl+Alt+5。也是第一次啟動、重設版面的預設
    BuiltinWorkspace("builtin.all", "workspace.builtin.all", ALL_PANELS, everything=True),
)

DEFAULT_WORKSPACE = "builtin.all"


@dataclass
class UserWorkspace:
    name: str
    layout: dict[str, Any]
    overrides: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return f"user.{self.name}"


def slugify(name: str) -> str:
    slug = _BAD_CHARS.sub("", name).strip().strip(".")
    if not slug or slug.lower() in ("last", "con", "nul", "prn", "aux"):
        raise ValueError(lmsg("app.workspaces.01"))
    return slug[:60]


class WorkspaceStore:
    def __init__(self, folder: Path, reserved: Callable[[], set[str]] | None = None) -> None:
        self.folder = folder
        self.reserved = reserved or (lambda: set())  # 內建工作區的顯示名稱，不能被使用者撞名
        self.changed = Signal()

    def _path(self, name: str) -> Path:
        return self.folder / f"{slugify(name)}.json"

    def list_user(self) -> tuple[list[UserWorkspace], list[str]]:
        """讀全部使用者工作區；壞掉的檔案略過並回傳警告。依名稱排序。"""
        found: list[UserWorkspace] = []
        warnings: list[str] = []
        if not self.folder.is_dir():
            return found, warnings
        for path in sorted(self.folder.glob("*.json")):
            if path.name == LAST_FILE:
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if int(data.get("format_version", 0)) > FORMAT_VERSION:
                    raise ValueError(lmsg("app.workspaces.02"))
                layout = data["layout"]
                if not isinstance(layout, dict):
                    raise ValueError(lmsg("app.workspaces.03"))
                overrides = data.get("overrides", {})
                found.append(UserWorkspace(str(data["name"]), layout, dict(overrides)))
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                warnings.append(lmsg("app.noise_profiles.04", name=path.name, exc=exc))
        found.sort(key=lambda w: w.name.lower())
        return found, warnings

    def get(self, name: str) -> UserWorkspace | None:
        return next((w for w in self.list_user()[0] if w.name == name), None)

    def save(
        self, name: str, layout: dict[str, Any], overrides: dict[str, Any] | None = None
    ) -> Path:
        name = name.strip()
        if name in self.reserved():
            raise ValueError(lmsg("app.workspaces.04", name=name))
        path = self._path(name)
        write_json(
            path,
            {
                "format_version": FORMAT_VERSION,
                "name": name,
                "layout": layout,
                "overrides": overrides or {},
            },
        )
        self.changed.emit()
        return path

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)
        self.changed.emit()

    def rename(self, old: str, new: str) -> None:
        new = new.strip()
        workspace = self.get(old)
        if workspace is None:
            raise ValueError(lmsg("app.workspaces.05", old=old))
        if new == old:
            return
        if self.get(new) is not None or new in self.reserved():
            raise ValueError(lmsg("app.workspaces.06", new=new))
        self.save(new, workspace.layout, workspace.overrides)
        self._path(old).unlink(missing_ok=True)
        self.changed.emit()
