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
from pathlib import Path, PureWindowsPath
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
    "physics.model",
    "results.vqe",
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
        canvas_ratio=0.40,  # 主角是結果圖：原本只分到兩成，1280×720 時整張圖都在畫面外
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
    # 入門（Ctrl+Alt+6）：新手只看到畫布、閘清單、閘參數、Bloch 球與機率直方圖。
    # 閘清單不分級（作者 2026-12-17 決定），所以要留著閘參數面板，旋轉閘才改得了角度。
    # 其餘面板收起，仍可從命令面板與「檢視」選單的面板清單打開
    BuiltinWorkspace(
        "builtin.beginner",
        "workspace.builtin.beginner",
        (
            "app.toolbar",
            "circuit.canvas",
            "gates.palette",
            "gate.inspector",
            "results.histogram",
            "results.bloch",
        ),
        canvas_ratio=0.40,  # 入門者先看結果，還沒執行就給結果區六成
    ),
)

DEFAULT_WORKSPACE = "builtin.all"
REPORT_WORKSPACE = "builtin.report"  # 沒有功能區：要靠 Esc（workspace.leave_report）離開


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
    # CON、COM1 這類裝置名稱在 Windows 上不管副檔名都不是檔案：寫得進去，但檔案不會出現
    if not slug or slug.lower() == "last" or PureWindowsPath(f"{slug}.json").is_reserved():
        raise ValueError(lmsg("app.workspaces.01"))
    return slug[:60]


class WorkspaceStore:
    def __init__(self, folder: Path, reserved: Callable[[], set[str]] | None = None) -> None:
        self.folder = folder
        self.reserved = reserved or (lambda: set())  # 內建工作區的顯示名稱，不能被使用者撞名
        self.changed = Signal()

    def _path(self, name: str) -> Path:
        return self.folder / f"{slugify(name)}.json"

    def _records(self) -> tuple[list[tuple[Path, UserWorkspace]], list[str]]:
        """保留實際來源檔；顯示名稱去特殊字元、截短後不一定對應唯一檔名。"""
        found: list[tuple[Path, UserWorkspace]] = []
        warnings: list[str] = []
        if not self.folder.is_dir():
            return found, warnings
        for path in sorted(self.folder.glob("*.json")):
            if path.name.casefold() == LAST_FILE:
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if int(data.get("format_version", 0)) > FORMAT_VERSION:
                    raise ValueError(lmsg("app.workspaces.02"))
                layout = data["layout"]
                if not isinstance(layout, dict):
                    raise ValueError(lmsg("app.workspaces.03"))
                overrides = data.get("overrides", {})
                found.append((path, UserWorkspace(str(data["name"]), layout, dict(overrides))))
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                warnings.append(lmsg("app.noise_profiles.04", name=path.name, exc=exc))
        found.sort(key=lambda item: item[1].name.lower())
        return found, warnings

    def list_user(self) -> tuple[list[UserWorkspace], list[str]]:
        """讀全部使用者工作區；壞掉的檔案略過並回傳警告。依名稱排序。"""
        records, warnings = self._records()
        return [workspace for _, workspace in records], warnings

    def _record(self, name: str) -> tuple[Path, UserWorkspace] | None:
        return next((item for item in self._records()[0] if item[1].name == name), None)

    def get(self, name: str) -> UserWorkspace | None:
        record = self._record(name)
        return record[1] if record else None

    @staticmethod
    def _write(path: Path, workspace: UserWorkspace) -> None:
        write_json(
            path,
            {
                "format_version": FORMAT_VERSION,
                "name": workspace.name,
                "layout": workspace.layout,
                "overrides": workspace.overrides,
            },
        )

    def save(
        self, name: str, layout: dict[str, Any], overrides: dict[str, Any] | None = None
    ) -> Path:
        name = name.strip()
        if name in self.reserved():
            raise ValueError(lmsg("app.workspaces.04", name=name))
        path = self._path(name)
        record = self._record(name)
        if record is not None:
            path = record[0]  # 只覆寫使用者依完整名稱選定的那一份
        elif path.exists() or path.is_symlink():
            # 不同名稱撞到同一個檔案，或該檔案無法讀取；都不能當成全新工作區。
            if path.stem != name:
                raise ValueError(lmsg("app.workspaces.07", name=name, slug=path.stem))
            raise ValueError(lmsg("app.workspaces.06", new=path.stem))
        self._write(path, UserWorkspace(name, layout, overrides or {}))
        self.changed.emit()
        return path

    def delete(self, name: str) -> None:
        record = self._record(name)
        if record is not None:
            record[0].unlink(missing_ok=True)
            self.changed.emit()

    def rename(self, old: str, new: str) -> None:
        new = new.strip()
        record = self._record(old)
        if record is None:
            raise ValueError(lmsg("app.workspaces.05", old=old))
        if new == old:
            return
        if self.get(new) is not None or new in self.reserved():
            raise ValueError(lmsg("app.workspaces.06", new=new))
        source, workspace = record
        target = self._path(new)
        # Windows 只改大小寫、或兩名稱清理後相同，必須直接更新內容，不能再刪原檔。
        same_file = target.exists() and target.samefile(source)
        if not same_file and (target.exists() or target.is_symlink()):
            if target.stem != new:
                raise ValueError(lmsg("app.workspaces.07", name=new, slug=target.stem))
            raise ValueError(lmsg("app.workspaces.06", new=target.stem))
        renamed = UserWorkspace(new, workspace.layout, workspace.overrides)
        self._write(source if same_file else target, renamed)
        if not same_file:
            source.unlink(missing_ok=True)
        self.changed.emit()
