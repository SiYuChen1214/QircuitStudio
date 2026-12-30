"""AppContext：把應用層的各個服務放在一起，傳給命令、面板和外掛。

在 gui 層之外也能完整建立（腳本、測試），所以不含任何 Qt 物件。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from qcs.app.commands import Command, CommandContext, CommandRegistry
from qcs.app.document import Document
from qcs.app.errors import ErrorInfo, explain
from qcs.app.i18n import Catalog
from qcs.app.keymap import Keymap
from qcs.app.noise_profiles import NoiseProfileStore
from qcs.app.panels import PanelRegistry, PanelSpec
from qcs.app.paths import AppPaths
from qcs.app.recent import RecentList
from qcs.app.registry import Registry
from qcs.app.results import ResultsStore
from qcs.app.selection import Selection
from qcs.app.settings import Settings, SettingSpec
from qcs.app.workspaces import WorkspaceStore
from qcs.core.events import Signal
from qcs.core.gates import GATES
from qcs.core.sim.backends import SamplingBackend

if TYPE_CHECKING:
    from qcs.app.plugins import PluginHost

log = logging.getLogger(__name__)


class AppContext:
    def __init__(self, paths: AppPaths, *, language: str = "zh_TW") -> None:
        self.paths = paths
        self.catalog = Catalog(language)
        self.commands = CommandRegistry()
        self.panels = PanelRegistry()
        self.setting_specs: Registry[SettingSpec] = Registry("kind.setting")
        self.settings = Settings(paths.settings_file, self.setting_specs)
        self.keymap = Keymap(paths.keymap_file, self.commands)
        self.workspaces = WorkspaceStore(paths.workspaces_dir)  # 使用者存的工作區
        self.noise_profiles = NoiseProfileStore(paths.noise_profiles_dir)  # 使用者存的雜訊設定
        self.recent_commands = RecentList(paths.recent_commands_file)
        self.recent_files = RecentList(paths.recent_files_file)  # 最近開啟的專案檔
        self.project_path: Path | None = None  # 目前的專案檔；None 代表還沒存過
        self.document = Document()
        self.selection = Selection()
        # 複製的閘：[(閘代號, 位元, 參數)]。放在 app 層，命令的啟用條件才不必碰 Qt
        self.clipboard: list[tuple[str, tuple[int, ...], tuple[str, ...]]] = []
        self.results = ResultsStore()
        self.qiskit_ready = False
        self.qiskit_ready_changed = Signal()
        # 電路改變後，移除已經不存在的閘的選取
        self.document.changed.connect(
            lambda _rev: self.selection.prune({op.id for op in self.document.model.operations})
        )
        self.plugins: PluginHost | None = None
        # 載入範本之後發出：emit(範本代號, 建議基底)。面板可以跟著切到建議的基底
        self.template_loaded = Signal()
        self.error_occurred = Signal()  # emit(ErrorInfo)
        self.last_error: ErrorInfo | None = None
        self.services: dict[str, Any] = {}  # gui 層放進來的東西，例如結束程式的函式

    def load_template(self, template_id: str, values: dict[str, int] | None = None) -> None:
        """載入範本（可 Undo）。只換電路，不動實驗設定；之後通知面板建議的基底。"""
        from qcs.app.edits import LoadTemplate
        from qcs.core.templates import TEMPLATES

        self.document.execute(LoadTemplate(template_id, values))
        template = TEMPLATES.get(template_id)
        self.template_loaded.emit(template_id, template.basis if template is not None else "")

    # ── 匯出的資料夾 ──
    def export_start_dir(self) -> Path:
        """匯出視窗從哪個資料夾開始：上次匯出的資料夾（還在的話），否則桌面。"""
        last = self.settings.get("export.last_folder")
        if last and Path(last).is_dir():
            return Path(last)
        return self.paths.export_dir

    def remember_export_folder(self, folder: Path | str) -> None:
        """記住這次匯出的資料夾，下次從這裡開始（使用者每次都要重新找資料夾很煩）。"""
        folder = Path(folder)
        if folder.is_dir() and self.settings.get("export.last_folder") != str(folder):
            self.settings.set("export.last_folder", str(folder))
            self.settings.save()

    # ── 模擬結果的狀態 ──────────────────────────────────
    def current_config_hash(self) -> str:
        from qcs.app.experiment import config_hash

        return config_hash(self.document.model, self.settings)

    def current_non_noise_hash(self) -> str:
        from qcs.app.experiment import non_noise_config_hash

        return non_noise_config_hash(self.document.model, self.settings)

    def result_state(self) -> str:
        """ "none"（還沒有結果）、"running"（執行中）、"stale"（過期）或 "valid"（有效）。"""
        if self.results.running:
            return "running"
        if self.results.result is None:
            return "none"
        return "stale" if self.results.is_stale(self.current_config_hash()) else "valid"

    def stale_reason(self) -> str:
        """過期原因："noise"（只改了雜訊設定）或 "circuit"（電路或其他模擬設定已修改）。"""
        result = self.results.result
        if (
            result is not None
            and result.non_noise_hash
            and result.non_noise_hash == self.current_non_noise_hash()
        ):
            return "noise"
        return "circuit"

    # ── 文字 ───────────────────────────────────────────
    def tr(self, key: str, **params: Any) -> str:
        return self.catalog.tr(key, **params)

    def gate_full(self, gate_id: str) -> str:
        """閘的名稱（閘清單方塊的提示、屬性面板的標題）。外掛的閘通常沒有翻譯字串，退回閘的標籤。"""
        key = f"gate.full.{gate_id}"
        if self.catalog.has(key):
            return self.tr(key)
        spec = GATES.get(gate_id)
        return spec.label if spec is not None else gate_id

    def gate_name(self, gate_id: str) -> str:
        """閘的說明（滑鼠停在閘上）。沒有翻譯字串就退回名稱。"""
        key = f"gate.name.{gate_id}"
        return self.tr(key) if self.catalog.has(key) else self.gate_full(gate_id)

    def gate_hint(self, gate_id: str) -> str:
        """入門提示只在顯示時查詢，切換模式不需要重建閘清單或改動搜尋用的名稱。"""
        key = f"gate.hint.{gate_id}"
        if self.settings.get("ui.mode") == "beginner" and self.catalog.has(key):
            return self.tr(key)
        return ""

    def show_gate_matrices(self) -> bool:
        return self.settings.get("ui.mode") != "beginner" or self.settings.get(
            "ui.beginner_matrices"
        )

    def command_title(self, cmd: Command) -> str:
        if cmd.title_literal and not self.catalog.has(cmd.title_key):
            return cmd.title_literal
        return self.tr(cmd.title_key)

    def backend_title(self, backend: SamplingBackend) -> str:
        """取樣後端的顯示名稱；外掛沒有字串表就用 title_literal，再不行就用代號。"""
        if self.catalog.has(backend.title_key):
            return self.tr(backend.title_key)
        return backend.title_literal or backend.id

    def panel_title(self, spec: PanelSpec) -> str:
        if spec.title_literal and not self.catalog.has(spec.title_key):
            return spec.title_literal
        return self.tr(spec.title_key)

    # ── 命令 ───────────────────────────────────────────
    @property
    def command_context(self) -> CommandContext:
        return CommandContext(app=self)

    def run_command(self, command_id: str) -> bool:
        return self.commands.run(command_id, self.command_context)

    # ── 錯誤 ───────────────────────────────────────────
    def report_error(self, where: str, exc: BaseException) -> ErrorInfo:
        info = explain(exc)
        self.last_error = info
        # 輸入不合要求是平常事，不算程式出錯
        level = logging.WARNING if info.title_key == "error.invalid.title" else logging.ERROR
        log.log(level, "在 %s 發生錯誤：%s", where, info.detail)
        self.error_occurred.emit(info)
        return info
