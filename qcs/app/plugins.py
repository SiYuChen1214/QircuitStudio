"""外掛系統：探索、載入、啟用／停用。

- 內建功能也透過同一套 API 註冊（owner = "builtin"，不能停用），確保外掛 API 一直完整可用。
- D7：新外掛**預設停用**，使用者按「啟用」才載入。
- 外掛出錯（語法錯誤、register 丟例外）只會標記為「載入失敗」，主程式照常啟動。
"""

from __future__ import annotations

import importlib.util
import json
import logging
import re
import shutil
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from qcs.app.commands import Command
from qcs.app.registry import Registry, with_owner
from qcs.app.settings import write_json
from qcs.core.exporters import EXPORTERS
from qcs.core.gates import GATES
from qcs.core.messages import lmsg
from qcs.core.sim.backends import SAMPLING_BACKENDS

if TYPE_CHECKING:
    from qcs.app.context import AppContext

log = logging.getLogger(__name__)

API_VERSION = "1"
BUILTIN_OWNER = "builtin"

Status = Literal["disabled", "enabled", "failed", "incompatible"]


class PluginInUseError(ValueError):
    """外掛的閘還在電路裡，不能停用（停用後那些閘會消失，電路就畫不出來）。訊息是白話。"""

    def __init__(self, plugin_name: str, gates: list[str]) -> None:
        self.gates = gates
        super().__init__(
            lmsg("app.plugins.01", plugin_name=plugin_name, gates=lmsg("sep.list").join(gates))
        )


@dataclass
class PluginInfo:
    id: str
    name: str
    version: str
    api_version: str
    description: str
    gui: bool
    path: Path
    author: str = ""
    status: Status = "disabled"
    error: str | None = None
    registered: list[str] = field(default_factory=list)  # 給外掛管理頁顯示


class _OwnedRegistry:
    """包住一個註冊表，註冊時由系統蓋上擁有者章，外掛不能冒充別人。"""

    def __init__(self, registry: Registry[Any], owner: str) -> None:
        self._registry = registry
        self._owner = owner

    def register(self, item: Any) -> Any:
        return self._registry.register(with_owner(item, self._owner))


class _ExporterRegistry(_OwnedRegistry):
    """註冊匯出格式時，順便替它加一個「匯出：<格式>…」命令（擁有者也是外掛，停用時一起移除）。

    命令的處理函式在 app 層、不碰 Qt：它請 gui 層提供的服務 `export_format`（存檔視窗、寫檔、
    顯示結果）去做；沒有介面的環境沒有這個服務，命令就什麼都不做（外掛要測試格式，直接用
    `qcs.core.exporters.export_text`）。"""

    def __init__(self, ctx: AppContext, owner: str) -> None:
        super().__init__(EXPORTERS, owner)
        self._ctx = ctx

    def register(self, item: Any) -> Any:
        fmt = super().register(item)
        ctx = self._ctx
        title = fmt.title_literal if not ctx.catalog.has(fmt.title_key) else ctx.tr(fmt.title_key)
        ctx.commands.register(
            Command(
                id=f"export.format.{fmt.id}",
                title_key=f"cmd.export.format.{fmt.id}",  # 沒有這個字串，改用下面的文字
                title_literal=ctx.tr("export.plugin.command", title=title or fmt.id),
                category="cat.file",
                handler=lambda cc, format_id=fmt.id: _run_export(cc, format_id),
                keywords=(
                    "export",
                    "匯出",
                    fmt.extension.lstrip("."),
                    title or fmt.id,
                    *fmt.keywords,
                ),
                owner=self._owner,
            )
        )
        return fmt


def _run_export(cc: Any, format_id: str) -> None:
    service = cc.app.services.get("export_format")
    if service is not None:
        service(format_id)


class GuiAPI:
    """只有宣告 gui = true 且有介面的環境才拿得到。"""

    def __init__(self, ctx: AppContext, owner: str) -> None:
        self.panels = _OwnedRegistry(ctx.panels, owner)


class PluginAPI:
    def __init__(self, ctx: AppContext, owner: str, *, gui: bool) -> None:
        self._ctx = ctx
        self.owner = owner
        self.commands = _OwnedRegistry(ctx.commands, owner)
        self.settings = _OwnedRegistry(ctx.setting_specs, owner)
        self.gates = _OwnedRegistry(GATES, owner)  # GateSpec；和內建的閘用同一套
        self.backends = _OwnedRegistry(SAMPLING_BACKENDS, owner)  # SamplingBackend：取樣後端
        self.exporters = _ExporterRegistry(
            ctx, owner
        )  # ExportFormat：匯出格式（自動加一個匯出命令）
        self.gui: GuiAPI | None = GuiAPI(ctx, owner) if gui else None

    @property
    def language(self) -> str:
        """目前的介面語言代碼（"zh_TW"、"en"）。"""
        return self._ctx.catalog.language

    def add_strings(self, strings: dict[str, str], language: str | None = None) -> None:
        """外掛提供自己的介面文字（鍵建議加上外掛 id 當前綴）。

        language 給了（例如 "en"）：只在介面是那個語言時使用。每種語言各呼叫一次，
        就是雙語外掛；沒給就每種語言都用同一份。"""
        self._ctx.catalog.add(strings, language)


class PluginHost:
    def __init__(
        self,
        ctx: AppContext,
        search_dirs: list[Path],
        state_path: Path | None,
        *,
        gui_available: bool = False,
    ) -> None:
        self.ctx = ctx
        self.search_dirs = search_dirs
        self.state_path = state_path
        self.gui_available = gui_available
        self.plugins: dict[str, PluginInfo] = {}
        self._enabled: dict[str, bool] = {}
        self._modules: dict[str, str] = {}  # 外掛 id → sys.modules 裡的名稱
        self._load_state()

    # ── 內建功能 ───────────────────────────────────────
    def load_builtin(self, register: Callable[[PluginAPI], None]) -> None:
        api = PluginAPI(self.ctx, BUILTIN_OWNER, gui=self.gui_available)
        register(api)

    # ── 探索 ───────────────────────────────────────────
    def discover(self) -> list[PluginInfo]:
        found: dict[str, PluginInfo] = {}
        for base in self.search_dirs:
            if not base.is_dir():
                continue
            for manifest in sorted(base.rglob("plugin.toml")):
                info = self._read_manifest(manifest)
                if info.id not in found:
                    found[info.id] = info
        # 保留已載入外掛的狀態，其餘用新探索的結果
        for plugin_id in list(found):
            old = self.plugins.get(plugin_id)
            if old is not None and old.status == "enabled":
                found[plugin_id] = old
        self.plugins = found
        return list(found.values())

    def _read_manifest(self, manifest: Path) -> PluginInfo:
        folder = manifest.parent
        try:
            data = tomllib.loads(manifest.read_text(encoding="utf-8"))
            info = PluginInfo(
                id=str(data["id"]),
                name=str(data.get("name", data["id"])),
                version=str(data.get("version", "0")),
                api_version=str(data.get("api_version", "")),
                description=str(data.get("description", "")),
                gui=bool(data.get("gui", False)),
                path=folder,
                author=str(data.get("author", "")),
            )
        except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
            return PluginInfo(
                id=f"invalid:{folder.name}", name=folder.name, version="", api_version="",
                description="", gui=False, path=folder, status="failed",
                error=lmsg("app.plugins.10", exc=exc),
            )  # fmt: skip
        if info.api_version != API_VERSION:
            info.status = "incompatible"
            info.error = lmsg(
                "app.plugins.02", api_version=info.api_version, API_VERSION=API_VERSION
            )
        elif self._enabled.get(info.id, False):
            info.status = "disabled"  # 先標停用，load_all() 載入成功才改成 enabled
        return info

    # ── 載入／停用 ─────────────────────────────────────
    def load_all(self) -> None:
        for info in self.plugins.values():
            if self._enabled.get(info.id, False) and info.status == "disabled":
                self._load(info)

    def enable(self, plugin_id: str) -> PluginInfo:
        info = self._require(plugin_id)
        self._enabled[plugin_id] = True
        self._save_state()
        if info.status in ("disabled", "failed"):
            info.status = "disabled"
            self._load(info)
        return info

    def disable(self, plugin_id: str) -> PluginInfo:
        info = self._require(plugin_id)
        owned_gates = {g.id for g in GATES.owned_by(info.id)}
        in_use = self.gates_in_use(owned_gates)
        if in_use:
            raise PluginInUseError(info.name, in_use)  # 什麼都還沒動：外掛維持啟用
        self._enabled[plugin_id] = False
        self._save_state()
        self._unload(info)
        if owned_gates:
            # 舊的復原快照與剪貼簿裡可能還有這些閘：留著，復原或貼上就會得到畫不出來的電路
            self.ctx.document.clear_history()
            self.ctx.clipboard = [item for item in self.ctx.clipboard if item[0] not in owned_gates]
        return info

    def gates_in_use(self, gate_ids: set[str]) -> list[str]:
        """這些閘有哪些還在電路裡（含自訂閘的定義裡面），回傳排序後的閘代號。"""
        if not gate_ids:
            return []
        found: set[str] = set()

        def walk(node: Any) -> None:
            if isinstance(node, dict):
                gate = node.get("gate")
                if isinstance(gate, str) and gate in gate_ids:
                    found.add(gate)
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(self.ctx.document.model.snapshot())
        return sorted(found)

    def is_enabled(self, plugin_id: str) -> bool:
        return self._enabled.get(plugin_id, False)

    def _require(self, plugin_id: str) -> PluginInfo:
        if plugin_id not in self.plugins:
            raise KeyError(lmsg("app.plugins.03", plugin_id=plugin_id))
        return self.plugins[plugin_id]

    @staticmethod
    def _drop_stale_bytecode(folder: Path) -> None:
        """刪掉外掛資料夾裡的位元組碼快取（__pycache__），讓這次載入一定讀原始檔。

        Python 用「原始檔修改時間（整數秒）＋大小」判斷快取有沒有過期；開發外掛時很容易同一秒內
        改了同樣長度的內容（例如 "aaaa" 改成 "bbbb"），快取看起來沒過期，重新啟用還是舊的行為。
        快取只是加速用的衍生資料，刪掉最多多編譯一次；刪不掉（唯讀資料夾）就算了，不擋載入。
        另外清掉 import 系統自己記的資料夾內容快取，新加的子模組才找得到。"""
        importlib.invalidate_caches()
        try:
            caches = [p for p in folder.rglob("__pycache__") if p.is_dir()]
        except OSError:
            return
        for cache in caches:
            try:
                shutil.rmtree(cache)
            except OSError:
                log.debug("清不掉位元組碼快取：%s", cache)

    def _load(self, info: PluginInfo) -> None:
        owner = info.id
        # 用外掛代號當模組名（hash() 每次啟動都不一樣，日誌裡的 logger 名稱就沒辦法對照）
        module_name = "qcs_plugin_" + re.sub(r"\W", "_", owner)
        self._drop_stale_bytecode(info.path)
        try:
            init = info.path / "__init__.py"
            spec = importlib.util.spec_from_file_location(
                module_name, init, submodule_search_locations=[str(info.path)]
            )
            if spec is None or spec.loader is None:
                raise ImportError(lmsg("app.plugins.04", init=init))
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            register = getattr(module, "register", None)
            if not callable(register):
                raise AttributeError(lmsg("app.plugins.05"))
            api = PluginAPI(self.ctx, owner, gui=info.gui and self.gui_available)
            register(api)
        except Exception as exc:
            log.exception("外掛 %s 載入失敗", owner)
            self._remove_registrations(owner)
            self._forget_module(module_name)
            info.status = "failed"
            info.error = f"{type(exc).__name__}: {exc}"
            return
        self._modules[owner] = module_name
        info.status = "enabled"
        info.error = None
        info.registered = self._describe_registered(owner)
        self.ctx.settings.adopt_unknown()

    def _unload(self, info: PluginInfo) -> None:
        self._remove_registrations(info.id)
        module_name = self._modules.pop(info.id, None)
        if module_name:
            self._forget_module(module_name)
        if info.status in ("enabled", "failed"):
            info.status = "disabled"
        info.error = None
        info.registered = []

    @staticmethod
    def _forget_module(module_name: str) -> None:
        """連子模組一起忘掉，下次啟用才會重新讀檔（改了外掛的程式碼，重新啟用就生效）。"""
        for name in [n for n in sys.modules if n == module_name or n.startswith(module_name + ".")]:
            sys.modules.pop(name, None)

    def _remove_registrations(self, owner: str) -> None:
        self.ctx.commands.unregister_owner(owner)
        self.ctx.panels.unregister_owner(owner)
        self.ctx.setting_specs.unregister_owner(owner)
        GATES.unregister_owner(owner)
        EXPORTERS.unregister_owner(owner)
        SAMPLING_BACKENDS.unregister_owner(owner)

    def _describe_registered(self, owner: str) -> list[str]:
        out = [lmsg("app.plugins.06", id=c.id) for c in self.ctx.commands.owned_by(owner)]
        out += [lmsg("app.plugins.07", id=p.id) for p in self.ctx.panels.owned_by(owner)]
        out += [lmsg("app.plugins.08", id=s.id) for s in self.ctx.setting_specs.owned_by(owner)]
        out += [lmsg("app.plugins.09", id=g.id) for g in GATES.owned_by(owner)]
        out += [lmsg("app.plugins.11", id=e.id) for e in EXPORTERS.owned_by(owner)]
        out += [lmsg("app.plugins.12", id=b.id) for b in SAMPLING_BACKENDS.owned_by(owner)]
        return out

    # ── 開關狀態的檔案 ─────────────────────────────────
    def _load_state(self) -> None:
        if self.state_path is None or not self.state_path.exists():
            return
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            enabled = data.get("enabled", {})
            self._enabled = {str(k): bool(v) for k, v in enabled.items()}
        except (OSError, ValueError, AttributeError):
            log.warning("外掛狀態檔讀取失敗，全部視為停用")
            self._enabled = {}

    def _save_state(self) -> None:
        if self.state_path is not None:
            write_json(self.state_path, {"enabled": self._enabled})
