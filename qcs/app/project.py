"""專案檔的操作（新增、開啟、儲存、匯入 QASM）。不依賴 Qt，所以可以直接測試。

介面層（檔案對話框、未存檔提示）在 qcs.gui.file_actions，它只負責問使用者、再呼叫這裡。
"""

from __future__ import annotations

from pathlib import Path

from qcs.app.context import AppContext
from qcs.app.edits import ReplaceCircuit
from qcs.app.experiment import apply_experiment, experiment_from_settings
from qcs.app.physics_model import model_of
from qcs.app.step_inspector import inspector_of
from qcs.core.inspector.checks import InspectorData
from qcs.core.io.project import EXTENSION, Project, load_project, save_project
from qcs.core.io.qasm import from_qasm, qasm_version, renamed_parameters, renamed_registers
from qcs.core.model import CircuitModel


def app_version() -> str:
    try:
        from qcs import __version__

        return str(__version__)
    except ImportError:
        return ""


def current_project(ctx: AppContext) -> Project:
    model = CircuitModel.from_snapshot(ctx.document.model.snapshot())
    return Project(
        model,
        experiment_from_settings(ctx.settings),
        inspector_of(ctx).export_data(),
        model_of(ctx).spec,
    )


def ensure_extension(path: Path) -> Path:
    return path if path.suffix.lower() == EXTENSION else path.with_name(path.name + EXTENSION)


def save_project_to(ctx: AppContext, path: Path) -> Path:
    path = ensure_extension(Path(path))
    save_project(path, current_project(ctx), app_version())
    ctx.project_path = path
    ctx.document.mark_saved()
    ctx.recent_files.add(str(path))
    return path


def open_project_from(ctx: AppContext, path: Path) -> None:
    path = Path(path)
    project = load_project(path)  # 讀不開就在這裡丟例外，目前的電路完全不動
    apply_experiment(ctx.settings, project.experiment)
    ctx.project_path = path  # 要在載入電路之前：載入的通知會更新視窗標題
    ctx.results.clear_sample_result()
    ctx.document.load(project.model.snapshot())
    inspector_of(ctx).load_data(project.inspector)  # 要在電路載入之後（基準要從電路找步驟）
    model_of(ctx).load(project.hamiltonian)
    ctx.selection.clear()
    ctx.recent_files.add(str(path))


def new_project(ctx: AppContext) -> None:
    ctx.project_path = None
    ctx.results.clear_sample_result()
    ctx.document.load(CircuitModel(num_qubits=2).snapshot())
    inspector_of(ctx).load_data(InspectorData())
    model_of(ctx).load(None)
    ctx.selection.clear()


def import_qasm_text(
    ctx: AppContext,
    text: str,
    written_from: CircuitModel | None = None,
    *,
    drop_unused_variables: bool = False,
) -> list[str]:
    """用 QASM 文字取代目前的閘（可復原）。回傳匯入時的提醒。讀不懂就丟 QasmError，電路不動。

    written_from：寫出這份文字的電路，文字裡改寫過的名稱（t 寫成 t_0）照它換回來。省略時照目前的電路。"""
    source = written_from or ctx.document.model
    registers = renamed_registers(source, qasm_version(text))
    result = from_qasm(text, renamed_parameters(source), register_names=registers)
    snapshot = result.model.snapshot()
    current = ctx.document.model
    stale = drop_unused_variables and any(
        name not in result.model.variables and not result.model.variable_in_use(name)
        for name in current.variables
    )
    if snapshot != current.snapshot() or stale:  # 一模一樣就不算編輯：不進 Undo、不標成已修改
        ctx.document.execute(ReplaceCircuit(snapshot, drop_unused=drop_unused_variables))
    return result.warnings


def project_display_name(ctx: AppContext, untitled: str) -> str:
    return ctx.project_path.name if ctx.project_path is not None else untitled
