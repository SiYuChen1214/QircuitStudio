"""內建的 GUI 層命令與面板。和外掛用同一套 PluginAPI 註冊（owner = "builtin"）。

命令的 handler 只呼叫 ctx.services 裡的函式；主視窗建好時才把實作放進去，
這樣命令可以先註冊（命令面板、快捷鍵都先有），視窗晚一點才存在也沒關係。

預設版面參考 IBM Quantum Composer：左邊閘清單、中間畫布、右邊程式碼與實驗設定、下方結果。
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from qcs.app.commands import Command, CommandContext
from qcs.app.panels import PanelSpec
from qcs.app.paths import free_path
from qcs.app.plugins import PluginAPI
from qcs.app.run_record import result_rows
from qcs.app.workspaces import REPORT_WORKSPACE
from qcs.core.io.exports import numbers_rows, write_csv
from qcs.core.io.run_record import record_text
from qcs.gui.canvas.view import CircuitView
from qcs.gui.corners import CANVAS_FRAME_MARGIN
from qcs.gui.dialogs.export_dialog import ExportDialog
from qcs.gui.panels import noise_panel
from qcs.gui.panels.advanced_figures import AdvancedFiguresPanel
from qcs.gui.panels.code_panel import CodePanel, qasm_code, qiskit_code
from qcs.gui.panels.compare_panel import ComparePanel
from qcs.gui.panels.experiment_card import ExperimentCard
from qcs.gui.panels.gate_palette import GatePalette
from qcs.gui.panels.inspector import InspectorPanel
from qcs.gui.panels.model_panel import ModelPanel
from qcs.gui.panels.noise_panel import NoisePanel
from qcs.gui.panels.quantum_info import QuantumInfoPanel
from qcs.gui.panels.results import BlochPanel, HistogramPanel, NumbersPanel, StatevectorPanel
from qcs.gui.panels.scan_panel import ScanPanel
from qcs.gui.panels.step_inspector import StepInspectorPanel
from qcs.gui.panels.toolbar_panel import ToolbarPanel
from qcs.gui.panels.transpile_panel import TranspilePanel
from qcs.gui.panels.vqe import VqePanel
from qcs.gui.widgets.cards import Card


def _service(name: str) -> Callable[[CommandContext], None]:
    def handler(ctx: CommandContext) -> None:
        fn = ctx.app.services.get(name)
        if fn is not None:
            fn()

    return handler


def _layout_ratio(preset: str) -> Callable[[CommandContext], None]:
    def handler(ctx: CommandContext) -> None:
        fn = ctx.app.services.get("set_layout_preset")
        if fn is not None:
            fn(preset)

    return handler


def _show_panel(panel_id: str) -> Callable[[CommandContext], None]:
    def handler(ctx: CommandContext) -> None:
        fn = ctx.app.services.get("show_panel")
        if fn is not None:
            fn(panel_id)

    return handler


def make_canvas(ctx) -> QWidget:
    holder = QWidget()
    holder.setObjectName("CanvasPanel")
    layout = QVBoxLayout(holder)
    margin = CANVAS_FRAME_MARGIN
    layout.setContentsMargins(margin, margin, margin, margin)
    card = Card(object_name="CanvasCard")
    card.body.setContentsMargins(0, 0, 0, 0)
    card.body.addWidget(CircuitView(ctx))
    layout.addWidget(card)
    return holder


# (id, 標題鍵, 工廠, 方向, 相對於哪個面板)。註冊順序＝建立順序，所以被參照的面板要排前面。
PANELS = (
    ("circuit.canvas", "panel.circuit.canvas", make_canvas, "center", None),
    ("gates.palette", "panel.gates.palette", GatePalette, "left", None),
    ("app.toolbar", "panel.app.toolbar", ToolbarPanel, "top", "root"),
    ("gate.inspector", "panel.gate.inspector", InspectorPanel, "bottom", "gates.palette"),
    ("code.view", "panel.code.view", CodePanel, "right", None),
    ("experiment.card", "panel.experiment.card", ExperimentCard, "bottom", "code.view"),
    # 結果分頁的順序＝分頁列由左到右：最常用的在前面（直方圖、數值、狀態向量、布洛赫球），
    # 其次是逐步檢視與進階圖表／量子資訊，最後是比較、掃描、轉譯這幾個工具；分頁列放不下時，
    # 被捲到外面的是最少用的
    ("results.histogram", "panel.results.histogram", HistogramPanel, "bottom", None),
    ("results.numbers", "panel.results.numbers", NumbersPanel, "center", "results.histogram"),
    (
        "results.statevector",
        "panel.results.statevector",
        StatevectorPanel,
        "center",
        "results.histogram",
    ),
    ("results.bloch", "panel.results.bloch", BlochPanel, "center", "results.histogram"),
    ("results.steps", "panel.results.steps", StepInspectorPanel, "center", "results.histogram"),
    (
        "results.advanced",
        "panel.results.advanced",
        AdvancedFiguresPanel,
        "center",
        "results.histogram",
    ),
    ("results.info", "panel.results.info", QuantumInfoPanel, "center", "results.histogram"),
    ("results.compare", "panel.results.compare", ComparePanel, "center", "results.histogram"),
    ("results.scan", "panel.results.scan", ScanPanel, "center", "results.histogram"),
    ("results.transpile", "panel.results.transpile", TranspilePanel, "center", "results.histogram"),
    # VQE 可直接使用專案的哈密頓量，先放定義模型的分頁。
    ("physics.model", "panel.physics.model", ModelPanel, "center", "results.histogram"),
    ("results.vqe", "panel.results.vqe", VqePanel, "center", "results.histogram"),
    ("noise.editor", "panel.noise.editor", NoisePanel, "center", "experiment.card"),
)


def _open_export_dialog(ctx: CommandContext) -> None:
    window = ctx.app.services.get("window")
    dialog = ExportDialog(ctx.app, window)
    ctx.app.services["export_dialog"] = dialog
    dialog.open()


def _open_ribbon_customize(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.ribbon_custom_dialog import RibbonCustomDialog

    RibbonCustomDialog(ctx.app, ctx.app.services.get("window")).exec()


def _open_ribbon_visibility(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.ribbon_visibility_dialog import RibbonVisibilityDialog

    RibbonVisibilityDialog(ctx.app, ctx.app.services.get("window")).exec()


def _make_custom_gate(ctx: CommandContext) -> None:
    from PySide6.QtWidgets import QInputDialog

    from qcs.app.edits import CreateCompositeGate

    app = ctx.app
    name, ok = QInputDialog.getText(
        app.services.get("window"), app.tr("custom.make.title"), app.tr("custom.make.prompt")
    )
    if not ok or not name.strip():
        return
    edit = CreateCompositeGate(name, set(app.selection.ids))
    try:
        app.document.execute(edit)
    except ValueError as exc:
        app.report_error("custom.make", exc)
        return
    if edit.created_id is not None:
        app.selection.set({edit.created_id})


def _assign_qubits(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.assign_qubits_dialog import AssignQubitsDialog

    (op_id,) = ctx.app.selection.ids
    dialog = AssignQubitsDialog(ctx.app, op_id, ctx.app.services.get("window"))
    ctx.app.services["assign_qubits_dialog"] = dialog
    dialog.open()


def _new_matrix_gate(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.matrix_gate_dialog import MatrixGateDialog

    dialog = MatrixGateDialog(ctx.app, ctx.app.services.get("window"))
    ctx.app.services["matrix_dialog"] = dialog
    dialog.open()


def _selected_custom_composite(ctx: CommandContext) -> bool:
    model = ctx.app.document.model
    ids = ctx.app.selection.ids
    if len(ids) != 1:
        return False
    op = next((o for o in model.operations if o.id in ids), None)
    return (
        op is not None
        and op.gate.startswith("custom:")
        and model.definitions[op.gate.removeprefix("custom:")]["kind"] == "composite"
    )


def _expand_custom_gate(ctx: CommandContext) -> None:
    from qcs.app.edits import ExpandCustomGate

    (op_id,) = ctx.app.selection.ids
    try:
        ctx.app.document.execute(ExpandCustomGate(op_id))
    except ValueError as exc:
        ctx.app.report_error("custom.expand", exc)


def _delete_custom_gate(ctx: CommandContext) -> None:
    from PySide6.QtWidgets import QInputDialog

    from qcs.app.edits import DeleteCustomGate

    app = ctx.app
    names = list(app.document.model.definitions)
    title, prompt = app.tr("custom.delete.title"), app.tr("custom.delete.prompt")
    name, ok = QInputDialog.getItem(app.services.get("window"), title, prompt, names, 0, False)
    if not ok:
        return
    try:
        app.document.execute(DeleteCustomGate(name))
    except ValueError as exc:
        app.report_error("custom.delete", exc)


def _register_choices(app) -> dict[str, tuple[str, str]]:
    """顯示文字 → (種類, 名稱)。"""
    model = app.document.model
    out: dict[str, tuple[str, str]] = {}
    for name, size in model.effective_qregs():
        out[app.tr("register.item.q", name=name, size=size)] = ("q", name)
    for name, size in model.effective_cregs():
        out[app.tr("register.item.c", name=name, size=size)] = ("c", name)
    return out


def _add_register(kind: str):
    def handler(ctx: CommandContext) -> None:
        from PySide6.QtWidgets import QInputDialog

        from qcs.app.edits import AddRegister, check_new_register

        app, window = ctx.app, ctx.app.services.get("window")
        title = app.tr(f"register.add.{kind}.title")
        name, prompt = "", app.tr("register.name")
        while True:  # 名稱打完就檢查，不要等填完大小才說不行
            name, ok = QInputDialog.getText(window, title, prompt, text=name)
            if not ok or not name.strip():
                return
            try:
                check_new_register(app.document.model, name.strip(), 1)
                break
            except ValueError as exc:
                prompt = f"{exc}\n\n{app.tr('register.name')}"
        size, ok = QInputDialog.getInt(window, title, app.tr("register.size"), 1, 1, 64)
        if not ok:
            return
        try:
            app.document.execute(AddRegister(kind, name, size))
        except ValueError as exc:
            app.report_error("register.add", exc)

    return handler


def _delete_register(ctx: CommandContext) -> None:
    from PySide6.QtWidgets import QInputDialog

    from qcs.app.edits import DeleteRegister

    app = ctx.app
    choices = _register_choices(app)
    title = app.tr("register.delete.title")
    text, ok = QInputDialog.getItem(
        app.services.get("window"), title, app.tr("register.delete.prompt"), list(choices), 0, False
    )
    if not ok:
        return
    kind, name = choices[text]
    try:
        app.document.execute(DeleteRegister(kind, name))
    except ValueError as exc:
        app.report_error("register.delete", exc)


def _rename_register(ctx: CommandContext) -> None:
    from PySide6.QtWidgets import QInputDialog

    from qcs.app.edits import RenameRegister

    app, window = ctx.app, ctx.app.services.get("window")
    choices = _register_choices(app)
    title = app.tr("register.rename.title")
    text, ok = QInputDialog.getItem(
        window, title, app.tr("register.rename.prompt"), list(choices), 0, False
    )
    if not ok:
        return
    kind, old = choices[text]
    new, ok = QInputDialog.getText(window, title, app.tr("register.name"), text=old)
    if not ok or not new.strip():
        return
    try:
        app.document.execute(RenameRegister(kind, old, new))
    except ValueError as exc:
        app.report_error("register.rename", exc)


def _workspace_manager(ctx: CommandContext):
    return ctx.app.services["workspaces"]


def _in_report(ctx: CommandContext) -> bool:
    # 建立 QAction 的第一次檢查早於主視窗註冊工作區服務。
    manager = ctx.app.services.get("workspaces")
    return manager is not None and manager.current == REPORT_WORKSPACE


def _set_ui_mode(mode: str):
    """與設定視窗共用同一條路徑。版面由 WorkspaceManager 監聽設定變更。"""

    def handler(ctx: CommandContext) -> None:
        ctx.app.settings.set("ui.mode", mode)

    return handler


def _toggle_ui_mode(ctx: CommandContext) -> None:
    mode = "research" if ctx.app.settings.get("ui.mode") == "beginner" else "beginner"
    _set_ui_mode(mode)(ctx)


def _switch_workspace_n(n: int):
    def handler(ctx: CommandContext) -> None:
        entry = _workspace_manager(ctx).entry_at(n - 1)
        if entry is not None:
            _workspace_manager(ctx).switch(entry.id)

    return handler


def _manage_workspaces(ctx: CommandContext) -> None:
    from qcs.gui.workspaces import WorkspaceDialog

    dialog = WorkspaceDialog(_workspace_manager(ctx), ctx.app.services.get("window"))
    ctx.app.services["workspace_dialog"] = dialog
    dialog.open()


BLOCH_VIEWS = ("standard", "x", "y", "z")


def _set_bloch_view(name: str):
    """把所有布洛赫球轉到某個預設視角。面板被關掉（沒有建立）時什麼都不做。"""

    def handler(ctx: CommandContext) -> None:
        window = ctx.app.services.get("window")
        dock = window.docking.docks.get("results.bloch") if window is not None else None
        if dock is not None and dock.widget() is not None:
            dock.widget().set_view_preset(name)

    return handler


def _open_appearance_dialog(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.appearance_dialog import AppearanceDialog

    dialog = AppearanceDialog(ctx.app, ctx.app.services.get("window"))
    ctx.app.services["appearance_dialog"] = dialog
    dialog.open()


def _open_snippets_dialog(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.snippets_dialog import SnippetsDialog

    dialog = SnippetsDialog(ctx.app, ctx.app.services.get("window"))
    ctx.app.services["snippets_dialog"] = dialog
    dialog.open()


def _reload_snippets(ctx: CommandContext) -> None:
    ctx.app.services["theme"].apply()  # 重新掃描資料夾並套用


def _disable_all_snippets(ctx: CommandContext) -> None:
    ctx.app.services["theme"].disable_all_snippets()


def _open_settings_dialog(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.settings_dialog import SettingsDialog

    dialog = SettingsDialog(ctx.app, ctx.app.services.get("window"))
    ctx.app.services["settings_dialog"] = dialog
    dialog.open()


def _open_plugins_dialog(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.plugins_dialog import PluginsDialog

    dialog = PluginsDialog(ctx.app, ctx.app.services.get("window"))
    ctx.app.services["plugins_dialog"] = dialog
    dialog.open()


def _export_profile(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.profile_dialog import export_profile

    export_profile(ctx.app, ctx.app.services.get("window"))


def _import_profile(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.profile_dialog import import_profile

    import_profile(ctx.app, ctx.app.services.get("window"))


def _open_keymap_dialog(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.keymap_dialog import KeymapDialog

    dialog = KeymapDialog(ctx.app, ctx.app.services.get("window"))
    ctx.app.services["keymap_dialog"] = dialog
    dialog.open()


def _zoom(factor: float | None):
    def handler(ctx: CommandContext) -> None:
        view = ctx.app.services.get("canvas_view")
        if view is not None:
            view.glide_zoom(factor)

    return handler


def _open_template_dialog(ctx: CommandContext) -> None:
    from qcs.gui.dialogs.template_dialog import TemplateDialog

    dialog = TemplateDialog(ctx.app, ctx.app.services.get("window"))
    ctx.app.services["template_dialog"] = dialog
    dialog.open()


def _save_current_as_template(ctx: CommandContext) -> None:
    from PySide6.QtWidgets import QInputDialog, QMessageBox

    from qcs.core.templates.user import TemplateExists, refresh_user_templates, save_user_template
    from qcs.gui.widgets import hold_confirm

    app = ctx.app
    name, ok = QInputDialog.getText(
        app.services.get("window"), app.tr("template.save.title"), app.tr("template.save.prompt")
    )
    if not ok or not name.strip():
        return
    try:
        try:
            save_user_template(app.paths.templates_dir, name, app.document.model, overwrite=False)
        except TemplateExists:
            if not hold_confirm.confirm_hold(
                app,
                app.services.get("window"),
                app.tr("template.save.title"),
                app.tr("template.save.replace", name=name.strip()),
                app.tr("template.save.confirm"),
            ):
                return
            save_user_template(app.paths.templates_dir, name, app.document.model)
    except ValueError as exc:
        QMessageBox.warning(app.services.get("window"), app.tr("template.save.title"), str(exc))
        return
    except OSError as exc:
        app.report_error("template.save", exc)
        return
    refresh_user_templates(app.paths.templates_dir)
    app.services.get("notify_status", lambda *_a, **_k: None)("status.template_saved", name=name)


def _noise_action(fn_name: str) -> Callable[[CommandContext], None]:
    """雜訊面板的動作（新增規則、挑假後端、存讀設定檔…）；按鈕與命令共用 noise_panel 的函式。"""

    def handler(ctx: CommandContext) -> None:
        getattr(noise_panel, fn_name)(ctx.app, ctx.app.services.get("window"))

    return handler


def _run_compare(ctx: CommandContext) -> None:
    """打開「比較」面板並執行比較。"""
    show = ctx.app.services.get("show_panel")
    window = ctx.app.services.get("window")
    if show is not None:
        show("results.compare")
    dock = window.docking.docks.get("results.compare") if window is not None else None
    if dock is not None and dock.widget() is not None:
        dock.widget().run()


def _scan_panel(ctx: CommandContext):
    window = ctx.app.services.get("window")
    dock = window.docking.docks.get("results.scan") if window is not None else None
    return dock.widget() if dock is not None else None


def _run_scan(ctx: CommandContext) -> None:
    """打開「掃描」面板並執行掃描。"""
    show = ctx.app.services.get("show_panel")
    if show is not None:
        show("results.scan")
    panel = _scan_panel(ctx)
    if panel is not None:
        panel.run()


def _transpile_panel(ctx: CommandContext):
    window = ctx.app.services.get("window")
    dock = window.docking.docks.get("results.transpile") if window is not None else None
    return dock.widget() if dock is not None else None


def _run_transpile(ctx: CommandContext) -> None:
    """打開「轉譯」面板並轉譯目前的電路。"""
    show = ctx.app.services.get("show_panel")
    if show is not None:
        show("results.transpile")
    panel = _transpile_panel(ctx)
    if panel is not None:
        panel.run()


def _export_transpile_csv(ctx: CommandContext) -> None:
    panel = _transpile_panel(ctx)
    if panel is not None:
        panel.export_csv()


def _export_scan_csv(ctx: CommandContext) -> None:
    panel = _scan_panel(ctx)
    if panel is not None:
        panel.export_csv()


def _has_fake_backend(ctx: CommandContext) -> bool:
    return bool(ctx.app.settings.get("sim.noise_source"))


def _copy_numbers(ctx: CommandContext) -> None:
    """把「數值」分頁的內容複製到剪貼簿（Tab 分隔，可以直接貼進 Excel 或筆記）。"""
    from PySide6.QtGui import QGuiApplication

    rows = numbers_rows(ctx.app.results.result)
    QGuiApplication.clipboard().setText("\n".join("\t".join(row) for row in rows))
    ctx.app.services.get("notify_status", lambda *_a, **_k: None)("status.numbers_copied")


def _export_csv(ctx: CommandContext) -> None:
    result = ctx.app.results.result
    path = free_path(ctx.app.export_start_dir() / "numbers.csv")  # 桌面上已經有就加編號，不蓋掉
    write_csv(path, numbers_rows(result))
    ctx.app.services.get("notify_status", lambda *_a, **_k: None)(
        "status.csv_saved", path=str(path)
    )


def _copy(text_fn: Callable[[object], str]) -> Callable[[CommandContext], None]:
    def handler(ctx: CommandContext) -> None:
        QApplication.clipboard().setText(text_fn(ctx.app))
        ctx.app.services.get("notify_status", lambda *_a, **_k: None)("status.copied")

    return handler


def _model_command(action: str) -> Callable[[CommandContext], None]:
    def run(cc: CommandContext) -> None:
        if action in {"ground", "scan", "entropy", "circuit"}:
            _show_panel("physics.model")(cc)
        panel = cc.app.services.get("phase8_model_panel")
        if panel is not None:
            panel.start(action)

    return run


def _model_enabled(action: str) -> Callable[[CommandContext], bool]:
    """功能區、命令面板和物理模型面板的按鈕同一個啟用狀態；不能用時不要點了沒反應。"""

    def when(cc: CommandContext) -> bool:
        panel = cc.app.services.get("phase8_model_panel")
        return panel is None or panel.buttons[action].isEnabled()

    return when


def register(api: PluginAPI) -> None:
    assert api.gui is not None, "GUI 內建功能只能在有介面的環境註冊"
    for panel_id, title_key, factory, area, relative_to in PANELS:
        api.gui.panels.register(
            PanelSpec(
                id=panel_id,
                title_key=title_key,
                factory=factory,
                default_area=area,  # type: ignore[arg-type]
                relative_to=relative_to,
            )
        )

    c = api.commands
    for action in ("ground", "scan", "entropy", "circuit", "export", "cancel"):
        c.register(Command(
            id=f"physics.{action}", title_key=f"physics.action.{action}", category="cat.model",
            handler=_model_command(action), when=_model_enabled(action),
        ))  # fmt: skip
    for cid, service, keys, words in (
        ("file.new", "file_new", ("Ctrl+N",), ("new", "新增", "新檔", "專案")),
        ("file.open", "file_open", ("Ctrl+O",), ("open", "開啟", "開檔", "專案")),
        ("file.open_recent", "file_open_recent", (), ("recent", "最近", "開啟")),
        ("file.save", "file_save", ("Ctrl+S",), ("save", "儲存", "存檔")),
        ("file.save_as", "file_save_as", ("Ctrl+Shift+S",), ("save as", "另存", "存檔")),
        ("file.import_qasm", "file_import_qasm", (), ("import", "qasm", "匯入", "openqasm")),
        ("file.export_qasm3", "file_export_qasm3", (), ("export", "qasm", "匯出", "openqasm")),
        ("file.export_qasm2", "file_export_qasm2", (), ("export", "qasm", "匯出", "openqasm")),
        (
            "file.export_latex",
            "file_export_latex",
            (),
            ("export", "latex", "tex", "匯出", "論文", "qcircuit"),
        ),
    ):
        c.register(Command(
            id=cid, title_key=f"cmd.{cid}", category="cat.file",
            handler=_service(service), default_keys=keys, keywords=words,
        ))  # fmt: skip
    c.register(Command(
        id="file.export_script", title_key="cmd.file.export_script", category="cat.file",
        handler=_service("file_export_script"),
        when=lambda ctx: ctx.app.qiskit_ready,  # 腳本要向 Aer 查支援的閘，Qiskit 載入完才產生得出來
        keywords=(
            "export", "save", "python", "script", "qiskit", "reproduce", "匯出", "另存", "腳本", "程式碼", "重現",
        ),
    ))  # fmt: skip
    c.register(Command(
        id="file.quit", title_key="cmd.file.quit", category="cat.file",
        handler=_service("quit"), default_keys=("Ctrl+Q",),
        keywords=("quit", "exit", "結束", "離開", "關閉程式"),
    ))  # fmt: skip
    c.register(Command(
        id="ribbon.customize", title_key="cmd.ribbon.customize", category="cat.settings",
        handler=_open_ribbon_customize,
        keywords=("ribbon", "customize", "toolbar", "自訂", "功能區", "工具列", "按鈕"),
    ))  # fmt: skip
    c.register(Command(
        id="ribbon.visibility", title_key="cmd.ribbon.visibility", category="cat.settings",
        handler=_open_ribbon_visibility,
        keywords=("ribbon", "hide", "show", "visible", "顯示", "隱藏", "功能區", "按鈕", "分頁"),
    ))  # fmt: skip
    c.register(Command(
        id="app.restart", title_key="cmd.app.restart", category="cat.file",
        handler=_service("restart"), default_keys=("Ctrl+Shift+R",),
        keywords=("reset", "restart", "reload", "update", "重置", "重新啟動", "重開", "更新", "套用更新"),
    ))  # fmt: skip
    c.register(Command(
        id="export.figures", title_key="cmd.export.figures", category="cat.file",
        handler=_open_export_dialog, default_keys=("Ctrl+E",),
        keywords=("export", "png", "svg", "pdf", "匯出", "圖片", "報告", "存圖"),
    ))  # fmt: skip
    c.register(Command(
        id="gate.make_custom", title_key="cmd.gate.make_custom", category="cat.circuit",
        handler=_make_custom_gate, when=lambda ctx: bool(ctx.app.selection.ids),
        keywords=("custom", "composite", "subcircuit", "自訂閘", "複合閘", "包成"),
    ))  # fmt: skip
    c.register(Command(
        id="gate.assign_qubits", title_key="cmd.gate.assign_qubits", category="cat.circuit",
        handler=_assign_qubits, when=lambda ctx: len(ctx.app.selection.ids) == 1,
        keywords=("qubit", "wire", "assign", "control", "target", "位元", "指定", "線", "控制", "目標"),
    ))  # fmt: skip
    c.register(Command(
        id="gate.new_matrix", title_key="cmd.gate.new_matrix", category="cat.circuit",
        handler=_new_matrix_gate, keywords=("custom", "matrix", "unitary", "矩陣", "自訂閘", "么正"),
    ))  # fmt: skip
    c.register(Command(
        id="gate.expand_custom", title_key="cmd.gate.expand_custom", category="cat.circuit",
        handler=_expand_custom_gate, when=_selected_custom_composite,
        keywords=("custom", "expand", "展開", "自訂閘", "複合閘"),
    ))  # fmt: skip
    c.register(Command(
        id="gate.delete_custom", title_key="cmd.gate.delete_custom", category="cat.circuit",
        handler=_delete_custom_gate, when=lambda ctx: bool(ctx.app.document.model.definitions),
        keywords=("custom", "delete", "刪除", "自訂閘", "定義"),
    ))  # fmt: skip
    for kind in ("q", "c"):
        c.register(Command(
            id=f"register.add_{kind}", title_key=f"cmd.register.add_{kind}", category="cat.circuit",
            handler=_add_register(kind),
            keywords=("register", "qubit", "bit", "暫存器", "新增", "位元", "分組"),
        ))  # fmt: skip
    c.register(Command(
        id="register.rename", title_key="cmd.register.rename", category="cat.circuit",
        handler=_rename_register, keywords=("register", "rename", "暫存器", "重新命名", "改名"),
    ))  # fmt: skip
    c.register(Command(
        id="register.delete", title_key="cmd.register.delete", category="cat.circuit",
        handler=_delete_register, keywords=("register", "delete", "暫存器", "刪除"),
    ))  # fmt: skip
    c.register(Command(
        id="workspace.save", title_key="cmd.workspace.save", category="cat.workspace",
        handler=lambda ctx: _workspace_manager(ctx).prompt_and_save(),
        keywords=("workspace", "layout", "save", "工作區", "版面", "儲存"),
    ))  # fmt: skip
    c.register(Command(
        id="workspace.switch", title_key="cmd.workspace.switch", category="cat.workspace",
        handler=lambda ctx: _workspace_manager(ctx).prompt_and_switch(),
        keywords=("workspace", "layout", "switch", "工作區", "版面", "切換"),
    ))  # fmt: skip
    c.register(Command(
        id="workspace.manage", title_key="cmd.workspace.manage", category="cat.workspace",
        handler=_manage_workspaces,
        keywords=("workspace", "manage", "rename", "delete", "工作區", "管理", "重新命名", "刪除"),
    ))  # fmt: skip
    # 報告截圖模式沒有功能區，沒有按鈕可以切回去：Esc 回到進來之前的工作區（只在該模式下啟用）
    c.register(Command(
        id="workspace.leave_report", title_key="cmd.workspace.leave_report", category="cat.workspace",
        handler=lambda ctx: _workspace_manager(ctx).leave_report(), default_keys=("Esc",),
        when=_in_report, in_menu=False,
        keywords=("report", "screenshot", "leave", "exit", "esc", "報告", "截圖", "離開", "返回"),
    ))  # fmt: skip
    for n in range(1, 10):
        c.register(Command(
            id=f"workspace.switch_{n}", title_key=f"cmd.workspace.switch_{n}", category="cat.workspace",
            handler=_switch_workspace_n(n), default_keys=(f"Ctrl+Alt+{n}",), in_menu=False,
            keywords=("workspace", "工作區", "切換", str(n)),
        ))  # fmt: skip
    # 內建工作區也列在「檢視」選單裡（編輯、分析、報告截圖、程式碼、全面；工具列的切換也走這些命令），不必記快捷鍵或先開命令面板
    for workspace_id in ("edit", "analysis", "report", "code", "all", "beginner"):
        c.register(Command(
            id=f"view.workspace.{workspace_id}", title_key=f"cmd.view.workspace.{workspace_id}",
            category="cat.view",
            handler=lambda ctx, w=f"builtin.{workspace_id}": _workspace_manager(ctx).switch(w),
            keywords=("workspace", "mode", "layout", "工作區", "模式", "版面", "切換",
                      workspace_id),
        ))  # fmt: skip
    # 介面模式：功能區右上角的「入門｜完整」膠囊走這些命令；其餘只放命令面板（in_menu=False）
    for mode in ("beginner", "research"):
        c.register(Command(
            id=f"ui.mode.{mode}", title_key=f"cmd.ui.mode.{mode}", category="cat.view",
            handler=_set_ui_mode(mode), in_menu=False,
            keywords=("mode", "beginner", "learn", "research", "full", "studio", "模式", "入門",
                      "完整", "學習", "研究", mode),
        ))  # fmt: skip
    c.register(Command(
        id="ui.toggle_mode", title_key="cmd.ui.toggle_mode", category="cat.view",
        handler=_toggle_ui_mode, in_menu=False,
        keywords=("mode", "toggle", "beginner", "research", "模式", "切換", "入門", "完整"),
    ))  # fmt: skip
    for view in BLOCH_VIEWS:
        c.register(Command(
            id=f"bloch.view.{view}", title_key=f"cmd.bloch.view.{view}", category="cat.view",
            handler=_set_bloch_view(view), in_menu=False,
            keywords=("bloch", "sphere", "view", "camera", "布洛赫球", "球", "視角", "觀察",
                      "角度", view),
        ))  # fmt: skip
    c.register(Command(
        id="settings.open", title_key="cmd.settings.open", category="cat.settings",
        handler=_open_settings_dialog, default_keys=("Ctrl+,",),
        keywords=("settings", "preferences", "options", "設定", "偏好", "選項", "搜尋設定"),
    ))  # fmt: skip
    c.register(Command(
        id="settings.plugins", title_key="cmd.settings.plugins", category="cat.settings",
        handler=_open_plugins_dialog,
        keywords=("plugin", "extension", "addon", "外掛", "擴充", "套件", "啟用", "停用", "增益集"),
    ))  # fmt: skip
    c.register(Command(
        id="settings.profile_export", title_key="cmd.settings.profile_export",
        category="cat.settings", handler=_export_profile,
        keywords=("profile", "export", "backup", "settings", "設定檔", "匯出", "備份", "搬家",
                  "qcsprofile", "分享"),
    ))  # fmt: skip
    c.register(Command(
        id="settings.profile_import", title_key="cmd.settings.profile_import",
        category="cat.settings", handler=_import_profile,
        keywords=("profile", "import", "restore", "settings", "設定檔", "匯入", "還原", "復原",
                  "qcsprofile", "備份"),
    ))  # fmt: skip
    c.register(Command(
        id="settings.appearance", title_key="cmd.settings.appearance", category="cat.settings",
        handler=_open_appearance_dialog,
        keywords=("appearance", "theme", "accent", "font", "scale", "radius", "外觀", "主題",
                  "強調色", "字型", "縮放", "圓角", "動態", "高對比", "紙本", "閘顏色"),
    ))  # fmt: skip
    c.register(Command(
        id="settings.snippets", title_key="cmd.settings.snippets", category="cat.settings",
        handler=_open_snippets_dialog,
        keywords=("snippet", "css", "qss", "style", "樣式", "片段", "樣式片段", "自訂外觀", "開關"),
    ))  # fmt: skip
    c.register(Command(
        id="settings.snippets_reload", title_key="cmd.settings.snippets_reload",
        category="cat.settings", handler=_reload_snippets,
        keywords=("snippet", "reload", "css", "qss", "片段", "更新"),
    ))  # fmt: skip
    c.register(Command(
        id="settings.snippets_disable_all", title_key="cmd.settings.snippets_disable_all",
        category="cat.settings", handler=_disable_all_snippets,
        keywords=("snippet", "disable", "safe", "片段", "停用", "全部", "救援", "壞掉"),
    ))  # fmt: skip
    c.register(Command(
        id="settings.keymap", title_key="cmd.settings.keymap", category="cat.settings",
        handler=_open_keymap_dialog,
        keywords=("keymap", "shortcut", "keys", "快捷鍵", "按鍵", "熱鍵", "衝突"),
    ))  # fmt: skip
    for cid, factor in (("view.zoom_in", 1.2), ("view.zoom_out", 1 / 1.2)):
        c.register(Command(
            id=cid, title_key=f"cmd.{cid}", category="cat.view",
            handler=_zoom(factor), default_keys=("Ctrl+=" if factor > 1 else "Ctrl+-",),
            keywords=("zoom", "縮放", "放大", "縮小", "電路圖"),
        ))  # fmt: skip
    c.register(Command(
        id="view.zoom_reset", title_key="cmd.view.zoom_reset", category="cat.view",
        handler=_zoom(None), default_keys=("Ctrl+0",),
        keywords=("zoom", "reset", "縮放", "100%", "電路圖"),
    ))  # fmt: skip
    c.register(Command(
        id="template.browse", title_key="cmd.template.browse", category="cat.template",
        handler=_open_template_dialog, default_keys=("Ctrl+Shift+T",),
        keywords=("template", "library", "ghz", "grover", "qft", "範本", "範本庫", "演算法"),
    ))  # fmt: skip
    c.register(Command(
        id="template.save_current", title_key="cmd.template.save_current", category="cat.template",
        handler=_save_current_as_template,
        when=lambda ctx: bool(ctx.app.document.model.operations),
        keywords=("template", "save", "範本", "存成範本", "儲存"),
    ))  # fmt: skip
    c.register(Command(
        id="export.csv", title_key="cmd.export.csv", category="cat.file", handler=_export_csv,
        when=lambda ctx: ctx.app.results.result is not None,
        keywords=("csv", "export", "匯出", "數值", "excel"),
    ))  # fmt: skip
    c.register(Command(
        id="numbers.copy", title_key="cmd.numbers.copy", category="cat.simulation",
        handler=_copy_numbers,
        when=lambda ctx: ctx.app.results.result is not None,
        keywords=("copy", "numbers", "複製", "數值", "剪貼簿", "保真度"),
    ))  # fmt: skip
    c.register(Command(
        id="record.copy", title_key="cmd.record.copy", category="cat.simulation",
        handler=_copy(lambda app: record_text(result_rows(app))),
        when=lambda ctx: (r := ctx.app.results.result) is not None and r.experiment is not None,
        keywords=("copy", "record", "version", "seed", "reproduce", "複製", "執行紀錄", "版本", "種子", "重現"),
    ))  # fmt: skip
    for cid, fn, words in (
        ("noise.add_rule", "add_rule", ("rule", "add", "規則", "新增", "通道")),
        (
            "noise.pick_backend",
            "pick_fake_backend",
            ("backend", "fake", "ibm", "假後端", "真機", "選擇"),
        ),
        ("noise.save_profile", "save_profile", ("save", "profile", "儲存", "雜訊設定")),
        ("noise.load_profile", "load_profile", ("load", "profile", "載入", "雜訊設定")),
        ("noise.import_profile", "import_profile_file", ("import", "profile", "匯入", "雜訊設定")),
        ("noise.export_profile", "export_profile_file", ("export", "profile", "匯出", "雜訊設定")),
    ):
        c.register(Command(
            id=cid, title_key=f"cmd.{cid}", category="cat.simulation",
            handler=_noise_action(fn),
            when=(lambda ctx: not _has_fake_backend(ctx)) if cid == "noise.add_rule" else None,
            keywords=("noise", "雜訊", *words),
        ))  # fmt: skip
    c.register(Command(
        id="compare.run", title_key="cmd.compare.run", category="cat.simulation",
        handler=_run_compare,
        keywords=("compare", "noise", "比較", "並排", "雜訊", "理想", "假後端"),
    ))  # fmt: skip
    c.register(Command(
        id="scan.run", title_key="cmd.scan.run", category="cat.simulation", handler=_run_scan,
        keywords=("scan", "sweep", "parameter", "掃描", "參數", "曲線", "保真度", "雜訊強度"),
    ))  # fmt: skip
    c.register(Command(
        id="transpile.run", title_key="cmd.transpile.run", category="cat.simulation",
        handler=_run_transpile,
        keywords=("transpile", "basis", "coupling", "layout", "轉譯", "基底閘", "連線", "最佳化", "深度"),
    ))  # fmt: skip
    c.register(Command(
        id="transpile.export_csv", title_key="cmd.transpile.export_csv", category="cat.file",
        handler=_export_transpile_csv,
        when=lambda ctx: (p := _transpile_panel(ctx)) is not None and p._result is not None,
        keywords=("transpile", "csv", "export", "轉譯", "匯出", "excel"),
    ))  # fmt: skip
    c.register(Command(
        id="scan.export_csv", title_key="cmd.scan.export_csv", category="cat.file",
        handler=_export_scan_csv,
        when=lambda ctx: (p := _scan_panel(ctx)) is not None and p._result is not None,
        keywords=("scan", "csv", "export", "掃描", "匯出", "excel"),
    ))  # fmt: skip
    c.register(Command(
        id="noise.toggle_mitigation", title_key="cmd.noise.toggle_mitigation",
        category="cat.simulation",
        handler=lambda ctx: ctx.app.settings.set(
            "sim.mitigate_readout", not ctx.app.settings.get("sim.mitigate_readout")
        ),
        keywords=("noise", "雜訊", "mitigation", "readout", "緩解", "讀取錯誤", "校正", "開關"),
    ))  # fmt: skip
    c.register(Command(
        id="noise.clear_source", title_key="cmd.noise.clear_source", category="cat.simulation",
        handler=lambda ctx: noise_panel.clear_source(ctx.app), when=_has_fake_backend,
        keywords=("noise", "雜訊", "backend", "clear", "假後端", "清除", "自訂"),
    ))  # fmt: skip
    c.register(Command(
        id="sim.run", title_key="cmd.sim.run", category="cat.simulation",
        handler=_service("run_simulation"), default_keys=("F5",),
        when=lambda ctx: not ctx.app.results.running,
        keywords=("run", "simulate", "執行", "模擬", "計算", "go"),
    ))  # fmt: skip
    c.register(Command(
        id="sim.cancel", title_key="cmd.sim.cancel", category="cat.simulation",
        handler=_service("cancel_simulation"), default_keys=("Ctrl+.",),
        when=lambda ctx: ctx.app.results.running,
        keywords=("cancel", "stop", "取消", "停止", "中止"),
    ))  # fmt: skip
    c.register(Command(
        id="code.copy_qiskit", title_key="cmd.code.copy_qiskit", category="cat.edit",
        handler=_copy(qiskit_code), keywords=("copy", "code", "python", "複製", "程式碼"),
    ))  # fmt: skip
    c.register(Command(
        id="code.copy_qasm", title_key="cmd.code.copy_qasm", category="cat.edit",
        handler=_copy(qasm_code), keywords=("copy", "qasm", "openqasm", "複製"),
    ))  # fmt: skip
    c.register(Command(
        id="view.command_palette", title_key="cmd.view.command_palette", category="cat.view",
        handler=_service("open_palette"), default_keys=("Ctrl+P",),
        keywords=("command", "palette", "命令", "面板", "搜尋", "search"),
    ))  # fmt: skip
    c.register(Command(
        id="view.reset_layout", title_key="cmd.view.reset_layout", category="cat.view",
        handler=_service("reset_layout"), keywords=("layout", "reset", "版面", "重設", "還原"),
    ))  # fmt: skip
    for key, title in (
        ("circuit", "layout_circuit"),
        ("balanced", "layout_balanced"),
        ("results", "layout_results"),
    ):
        c.register(Command(
            id=f"view.{title}", title_key=f"cmd.view.{title}", category="cat.view",
            handler=_layout_ratio(key), keywords=("layout", "ratio", "版面", "比例", "電路", "結果"),
        ))  # fmt: skip
    c.register(Command(
        id="view.toggle_fullscreen", title_key="cmd.view.toggle_fullscreen", category="cat.view",
        handler=_service("toggle_fullscreen"), default_keys=("F11",),
        keywords=("fullscreen", "full screen", "全螢幕", "滿版", "蓋住工作列"),
    ))  # fmt: skip
    c.register(Command(
        id="view.toggle_canvas_max", title_key="cmd.view.toggle_canvas_max", category="cat.view",
        handler=_service("toggle_canvas_max"), keywords=("canvas", "maximize", "畫布", "最大化", "還原"),
    ))  # fmt: skip
    c.register(Command(
        id="view.toggle_results_max", title_key="cmd.view.toggle_results_max", category="cat.view",
        handler=_service("toggle_results_max"),
        keywords=("results", "histogram", "enlarge", "結果", "直方圖", "放大", "還原"),
    ))  # fmt: skip
    c.register(Command(
        id="view.toggle_code_max", title_key="cmd.view.toggle_code_max", category="cat.view",
        handler=_service("toggle_code_max"), keywords=("code", "maximize", "程式碼", "展開", "最大化"),
    ))  # fmt: skip
    for panel_id, *_ in PANELS:
        c.register(Command(
            id=f"view.show_panel.{panel_id}", title_key=f"cmd.view.show_panel.{panel_id}",
            category="cat.view", handler=_show_panel(panel_id),
            keywords=("panel", "show", "面板", "顯示", "開啟"),
        ))  # fmt: skip
    c.register(Command(
        id="settings.open_folder", title_key="cmd.settings.open_folder", category="cat.settings",
        handler=_service("open_data_folder"), keywords=("folder", "data", "資料夾", "設定檔", "開啟"),
    ))  # fmt: skip
    c.register(Command(
        id="help.about", title_key="cmd.help.about", category="cat.help",
        handler=_service("about"), keywords=("about", "version", "關於", "版本"),
    ))  # fmt: skip
    c.register(Command(
        id="help.whats_new", title_key="cmd.help.whats_new", category="cat.help",
        handler=_service("whats_new"),
        keywords=("what's new", "changelog", "release", "update", "version", "更新內容", "更新日誌",
                  "新功能", "版本", "改了什麼"),
    ))  # fmt: skip
    # 手動檢查套件有沒有新版（不看每天一次的限制）；只放命令面板
    c.register(Command(
        id="help.check_updates", title_key="cmd.help.check_updates", category="cat.help",
        handler=_service("check_updates"), in_menu=False,
        keywords=("update", "upgrade", "version", "qiskit", "pypi", "更新", "升級", "新版", "版本",
                  "檢查", "套件"),
    ))  # fmt: skip
