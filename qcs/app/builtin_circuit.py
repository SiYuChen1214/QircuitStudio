"""內建的電路編輯、範本、實驗設定與匯出設定（不需要 Qt）。"""

from __future__ import annotations

from qcs.app.commands import Command, CommandContext
from qcs.app.edits import (
    ClearCircuit,
    CompactColumns,
    DeleteColumn,
    InsertColumn,
    PasteOperations,
    RemoveOperations,
    SwapControlTarget,
)
from qcs.app.plugins import PluginAPI
from qcs.app.settings import SettingSpec
from qcs.core.model.layout import compute_columns
from qcs.core.templates import TEMPLATES

SECTION_SIM = "section.simulation"
SECTION_EXPORT = "section.export"


def _settings(api: PluginAPI) -> None:
    s = api.settings
    s.register(SettingSpec(
        id="sim.basis", type="enum", default="Z", choices=("Z", "X"),
        title_key="setting.sim.basis", description_key="setting.sim.basis.desc",
        section=SECTION_SIM, tags=("basis", "measure", "測量", "基底", "Z", "X"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="sim.run_both_bases", type="bool", default=True,
        title_key="setting.sim.run_both_bases", description_key="setting.sim.run_both_bases.desc",
        section=SECTION_SIM, tags=("basis", "both", "基底", "兩種", "報告"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="sim.shots", type="int", default=4096, minimum=1, maximum=1_000_000,
        title_key="setting.sim.shots", description_key="setting.sim.shots.desc",
        section=SECTION_SIM, tags=("shots", "取樣", "次數"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="sim.seed", type="int", default=42, minimum=0, maximum=2**31 - 1,
        title_key="setting.sim.seed", description_key="setting.sim.seed.desc",
        section=SECTION_SIM, tags=("seed", "random", "亂數", "種子"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="sim.random_seed", type="bool", default=False,
        title_key="setting.sim.random_seed", description_key="setting.sim.random_seed.desc",
        section=SECTION_SIM, tags=("seed", "random", "亂數", "種子", "隨機"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="sim.mitigate_readout", type="bool", default=False,
        title_key="setting.sim.mitigate_readout",
        description_key="setting.sim.mitigate_readout.desc",
        section=SECTION_SIM, tags=("mitigation", "readout", "緩解", "讀取錯誤", "校正"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="sim.noise_enabled", type="bool", default=True,
        title_key="setting.sim.noise_enabled", description_key="setting.sim.noise_enabled.desc",
        section=SECTION_SIM, tags=("noise", "雜訊", "開關"),
    ))  # fmt: skip
    for key, default, tags in (
        ("p1", 0.01, ("p1", "depolarizing", "去極化", "單位元", "雜訊")),
        ("p2", 0.05, ("p2", "depolarizing", "去極化", "雙位元", "雜訊")),
        ("readout", 0.03, ("readout", "讀取", "讀取錯誤", "e", "雜訊")),
    ):
        s.register(SettingSpec(
            id=f"sim.{key}", type="float", default=default, minimum=0.0, maximum=1.0,
            title_key=f"setting.sim.{key}", description_key=f"setting.sim.{key}.desc",
            section=SECTION_SIM, tags=tags,
        ))  # fmt: skip
    # 進階雜訊規則與假後端名稱：由「雜訊」面板管理，不出現在設定視窗
    s.register(SettingSpec(
        id="sim.noise_rules", type="list", default=[], validator=_valid_noise_rules,
        title_key="setting.sim.noise_rules", description_key="setting.sim.noise_rules.desc",
        section=SECTION_SIM, tags=("noise", "雜訊", "規則"), hidden=True,
    ))  # fmt: skip
    s.register(SettingSpec(
        id="sim.noise_source", type="str", default="",
        title_key="setting.sim.noise_source", description_key="setting.sim.noise_source.desc",
        section=SECTION_SIM, tags=("noise", "雜訊", "假後端"), hidden=True,
    ))  # fmt: skip
    s.register(SettingSpec(
        id="sim.backend", type="str", default="aer",
        title_key="setting.sim.backend", description_key="setting.sim.backend.desc",
        section=SECTION_SIM, tags=("backend", "sampler", "後端", "取樣"), hidden=True,
    ))  # fmt: skip
    s.register(SettingSpec(
        id="sim.process_over_qubits", type="int", default=18, minimum=2, maximum=30,
        title_key="setting.sim.process_over_qubits", description_key="setting.sim.process_over_qubits.desc",
        section=SECTION_SIM, tags=("process", "worker", "行程", "取消"), advanced=True,
    ))  # fmt: skip
    s.register(SettingSpec(
        id="export.preset", type="enum", default="a4",
        choices=("journal_single", "journal_double", "a4", "slides"),
        title_key="setting.export.preset", description_key="setting.export.preset.desc",
        section=SECTION_EXPORT, tags=("export", "匯出", "期刊", "論文", "A4", "投影片", "報告"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="export.custom_presets", type="list", default=[],
        title_key="setting.export.custom_presets", description_key="setting.export.custom_presets.desc",
        section=SECTION_EXPORT, tags=("export", "preset", "自訂", "預設組"),
        validator=_valid_export_presets, hidden=True,
    ))  # fmt: skip
    s.register(SettingSpec(
        id="export.dpi", type="int", default=200, minimum=72, maximum=1200,
        title_key="setting.export.dpi", description_key="setting.export.dpi.desc",
        section=SECTION_EXPORT, tags=("dpi", "解析度", "匯出"),
    ))  # fmt: skip
    s.register(SettingSpec(
        id="export.last_folder", type="str", default="",
        title_key="setting.export.last_folder", description_key="setting.export.last_folder.desc",
        section=SECTION_EXPORT, tags=("folder", "資料夾", "匯出", "路徑"), hidden=True, local=True,
    ))  # fmt: skip
    s.register(SettingSpec(
        id="export.theme", type="enum", default="paper", choices=("paper", "follow"),
        title_key="setting.export.theme", description_key="setting.export.theme.desc",
        section=SECTION_EXPORT, tags=("theme", "paper", "紙本", "匯出主題"),
    ))  # fmt: skip


def _valid_export_presets(value: object) -> bool:
    """自訂匯出預設組清單：每筆都要有合法名稱、尺寸、字型、字級、線寬與 DPI。"""
    from qcs.app.export_presets import custom_presets_from_list

    try:
        custom_presets_from_list(value)
    except (ValueError, TypeError):
        return False
    return True


def _valid_noise_rules(value: object) -> bool:
    """設定檔是人手改得到的：每條規則都要能通過檢查，不然整份退回預設（沒有進階規則）。"""
    from qcs.core.noise.profile_io import rules_from_list

    try:
        rules_from_list(value)
    except (ValueError, TypeError):
        return False
    return True


def _delete_selection(ctx: CommandContext) -> None:
    ctx.app.document.execute(RemoveOperations(set(ctx.app.selection.ids)))


def _selected_column(ctx: CommandContext) -> int | None:
    model = ctx.app.document.model
    ids = ctx.app.selection.ids
    cols = compute_columns(model.operations)
    picked = [c for op, c in zip(model.operations, cols, strict=True) if op.id in ids]
    return min(picked) if picked else None


def _insert_column(ctx: CommandContext) -> None:
    column = _selected_column(ctx)
    if column is not None:
        ctx.app.document.execute(InsertColumn(column))


def _delete_column(ctx: CommandContext) -> None:
    column = _selected_column(ctx)
    if column is not None:
        ctx.app.document.execute(DeleteColumn(column))


def _swap_control_target(ctx: CommandContext) -> None:
    ids = sorted(ctx.app.selection.ids)
    ctx.app.document.execute(SwapControlTarget(ids[0]))


def _selected_two_qubit(ctx: CommandContext) -> bool:
    doc, ids = ctx.app.document, ctx.app.selection.ids
    if len(ids) != 1:
        return False
    return any(op.id in ids and len(op.qubits) == 2 for op in doc.model.operations)


def _select_all(ctx: CommandContext) -> None:
    ctx.app.selection.set({op.id for op in ctx.app.document.model.operations})


def _selected_ops(ctx: CommandContext) -> list:
    """選取的閘，依電路裡的順序排列。"""
    ids = ctx.app.selection.ids
    return [op for op in ctx.app.document.model.operations if op.id in ids]


def _item(op) -> tuple:
    return (op.gate, op.qubits, op.params, op.clbits, op.condition)


def _copy(ctx: CommandContext) -> None:
    ctx.app.clipboard = [_item(op) for op in _selected_ops(ctx)]


def _cut(ctx: CommandContext) -> None:
    _copy(ctx)
    _delete_selection(ctx)


def _paste(ctx: CommandContext) -> None:
    edit = PasteOperations(list(ctx.app.clipboard))
    ctx.app.document.execute(edit)
    ctx.app.selection.set(set(edit.created_ids))


def _duplicate(ctx: CommandContext) -> None:
    items = [_item(op) for op in _selected_ops(ctx)]
    edit = PasteOperations(items)
    ctx.app.document.execute(edit)
    ctx.app.selection.set(set(edit.created_ids))


def _load_template(template_id: str):
    def handler(ctx: CommandContext) -> None:
        ctx.app.load_template(template_id)

    return handler


def _commands(api: PluginAPI) -> None:
    c = api.commands
    c.register(Command(
        id="circuit.delete_selection", title_key="cmd.circuit.delete_selection", category="cat.circuit",
        handler=_delete_selection, default_keys=("Delete",),
        when=lambda ctx: bool(ctx.app.selection.ids),
        keywords=("delete", "remove", "gate", "刪除", "閘"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.swap_control_target", title_key="cmd.circuit.swap_control_target", category="cat.circuit",
        handler=_swap_control_target, default_keys=("Ctrl+Shift+X",), when=_selected_two_qubit,
        keywords=("control", "target", "控制", "目標", "對調", "cnot"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.insert_column", title_key="cmd.circuit.insert_column", category="cat.circuit",
        handler=_insert_column, when=lambda ctx: bool(ctx.app.selection.ids),
        keywords=("column", "insert", "插入", "欄", "空欄"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.delete_column", title_key="cmd.circuit.delete_column", category="cat.circuit",
        handler=_delete_column, when=lambda ctx: bool(ctx.app.selection.ids),
        keywords=("column", "delete", "刪除", "欄"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.compact_columns", title_key="cmd.circuit.compact_columns", category="cat.circuit",
        handler=lambda ctx: ctx.app.document.execute(CompactColumns()),
        when=lambda ctx: any(op.column for op in ctx.app.document.model.operations),
        keywords=("column", "compact", "空欄", "靠左", "整理"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.select_all", title_key="cmd.circuit.select_all", category="cat.edit",
        handler=_select_all, default_keys=("Ctrl+A",), keywords=("select", "全選", "選取"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.copy", title_key="cmd.circuit.copy", category="cat.edit",
        handler=_copy, default_keys=("Ctrl+C",), when=lambda ctx: bool(ctx.app.selection.ids),
        keywords=("copy", "複製", "閘"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.cut", title_key="cmd.circuit.cut", category="cat.edit",
        handler=_cut, default_keys=("Ctrl+X",), when=lambda ctx: bool(ctx.app.selection.ids),
        keywords=("cut", "剪下", "閘"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.paste", title_key="cmd.circuit.paste", category="cat.edit",
        handler=_paste, default_keys=("Ctrl+V",), when=lambda ctx: bool(ctx.app.clipboard),
        keywords=("paste", "貼上", "閘"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.duplicate", title_key="cmd.circuit.duplicate", category="cat.edit",
        handler=_duplicate, default_keys=("Ctrl+D",), when=lambda ctx: bool(ctx.app.selection.ids),
        keywords=("duplicate", "複製一份", "重複", "閘"),
    ))  # fmt: skip
    c.register(Command(
        id="circuit.clear", title_key="cmd.circuit.clear", category="cat.circuit",
        handler=lambda ctx: ctx.app.document.execute(ClearCircuit()),
        when=lambda ctx: bool(ctx.app.document.model.operations),
        keywords=("clear", "清除", "清空", "電路"),
    ))  # fmt: skip
    for template in TEMPLATES:
        if not template.id.startswith("bell."):  # 其他範本在「範本庫」對話框設定參數後載入
            continue
        c.register(Command(
            id=f"template.load.{template.id}", title_key=f"cmd.template.load.{template.id}",
            category="cat.template", handler=_load_template(template.id),
            keywords=("template", "bell", "範本", "糾纏", "貝爾"),
        ))  # fmt: skip


def register(api: PluginAPI) -> None:
    _settings(api)
    _commands(api)
