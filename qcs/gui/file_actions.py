"""檔案相關的介面動作：新增、開啟、儲存、另存、匯入／匯出 OpenQASM、最近開啟、未存檔提示。

對話框都包成幾個小方法（pick_*、prompt_unsaved），測試時直接換掉它們，不會真的跳出視窗。
真正的檔案讀寫都在 qcs.app.project／qcs.core.io，這裡只負責「問使用者」和「回報結果」。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QWidget

from qcs.app.context import AppContext
from qcs.app.project import (
    import_qasm_text,
    new_project,
    open_project_from,
    project_display_name,
    save_project_to,
)
from qcs.app.run_record import script_file_text
from qcs.core.exporters import EXPORTERS
from qcs.core.io.latex import LatexError, to_latex
from qcs.core.io.qasm import QasmError, to_qasm2, to_qasm3
from qcs.core.messages import lmsg
from qcs.gui.dialogs import release_when_closed
from qcs.gui.widgets.field_state import finish_typing

SAVE, DISCARD, CANCEL = "save", "discard", "cancel"


def _flush_pending_code(ctx: AppContext) -> None:
    code_panel = ctx.services.get("code_panel")
    if code_panel is not None:
        code_panel.flush_pending()


class FileController:
    def __init__(self, window: QWidget, ctx: AppContext) -> None:
        self.window, self.ctx = window, ctx
        ctx.document.changed.connect(lambda _rev: self.update_title())
        self.update_title()

    # ── 標題：名稱＋有未存檔變更時加 * ─────────────────
    def title(self) -> str:
        name = project_display_name(self.ctx, self.ctx.tr("file.untitled"))
        return self.ctx.tr("window.title", name=name, mark="*" if self.ctx.document.dirty else "")

    def update_title(self) -> None:
        self.window.setWindowTitle(self.title())  # 工作列、Alt+Tab 用
        bar = getattr(self.window, "title_bar", None)
        if bar is not None:  # 自製標題列中間也顯示
            bar.set_title(self.title())

    # ── 對話框（測試時會被換掉）─────────────────────────
    def prompt_unsaved(self) -> str:
        box = QMessageBox(self.window)
        release_when_closed(box)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self.ctx.tr("file.unsaved.title"))
        # 和 Word 一樣：直接寫出是哪個檔案，預設按鈕是「儲存」，Esc ＝ 取消
        name = project_display_name(self.ctx, self.ctx.tr("file.untitled"))
        box.setText(self.ctx.tr("file.unsaved.body", name=name))
        save = box.addButton(self.ctx.tr("file.unsaved.save"), QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton(
            self.ctx.tr("file.unsaved.discard"), QMessageBox.ButtonRole.DestructiveRole
        )
        cancel = box.addButton(
            self.ctx.tr("file.unsaved.cancel"), QMessageBox.ButtonRole.RejectRole
        )
        box.setDefaultButton(save)
        box.setEscapeButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        return SAVE if clicked is save else DISCARD if clicked is discard else CANCEL

    def pick_open_path(self, title_key: str, filter_key: str) -> Path | None:
        path, _ = QFileDialog.getOpenFileName(
            self.window, self.ctx.tr(title_key), self._start_dir(), self.ctx.tr(filter_key)
        )
        return Path(path) if path else None

    def pick_save_path(
        self, title_key: str, filter_key: str, suggested: str, *, export: bool = False
    ) -> Path | None:
        """export=True（匯出）：從桌面開始；存專案則從專案所在的資料夾開始。"""
        start = self.ctx.export_start_dir() if export else Path(self._start_dir())
        path, _ = QFileDialog.getSaveFileName(
            self.window,
            self.ctx.tr(title_key),
            str(start / suggested),
            self.ctx.tr(filter_key),
        )
        if path and export:
            self.ctx.remember_export_folder(Path(path).parent)
        return Path(path) if path else None

    def pick_recent(self, items: list[str]) -> str | None:
        item, ok = QInputDialog.getItem(
            self.window,
            self.ctx.tr("file.dialog.recent"),
            self.ctx.tr("file.recent.pick"),
            items,
            0,
            False,
        )
        return item if ok else None

    def _start_dir(self) -> str:
        if self.ctx.project_path is not None:
            return str(self.ctx.project_path.parent)
        return str(self.ctx.paths.output_dir)

    # ── 未存檔的處理：回傳 True 表示可以繼續 ────────────
    def confirm_discard(self) -> bool:
        finish_typing()  # 剛打的字也算未存檔的變更，不然關閉視窗時不會問就不見了
        _flush_pending_code(self.ctx)
        if not self.ctx.document.dirty:
            return True
        answer = self.prompt_unsaved()
        if answer == SAVE:
            return self.save()
        return answer == DISCARD

    # ── 專案檔 ─────────────────────────────────────────
    def new(self) -> None:
        if self.confirm_discard():
            new_project(self.ctx)

    def open(self, path: Path | None = None) -> None:
        if not self.confirm_discard():
            return
        path = path or self.pick_open_path("file.dialog.open", "file.filter.project")
        if path is None:
            return
        try:
            open_project_from(self.ctx, path)
        except (ValueError, OSError) as exc:
            self.ctx.report_error("file.open", exc)
            return
        self._notify("status.project_opened", path=str(path))

    def open_recent(self) -> None:
        items = [p for p in self.ctx.recent_files.items if Path(p).exists()]
        if not items:
            self._notify("file.recent.empty")
            return
        chosen = self.pick_recent(items)
        if chosen:
            self.open(Path(chosen))

    def save(self) -> bool:
        _flush_pending_code(self.ctx)
        if self.ctx.project_path is None:
            return self.save_as()
        return self._save_to(self.ctx.project_path)

    def save_as(self) -> bool:
        _flush_pending_code(self.ctx)
        suggested = (self.ctx.project_path or Path(self.ctx.tr("file.untitled") + ".qcs")).name
        path = self.pick_save_path("file.dialog.save", "file.filter.project", suggested)
        return path is not None and self._save_to(path)

    def _save_to(self, path: Path) -> bool:
        try:
            saved = save_project_to(self.ctx, path)
        except OSError as exc:
            self.ctx.report_error("file.save", exc)
            return False
        self.update_title()
        self._notify("status.project_saved", path=str(saved))
        return True

    # ── OpenQASM ───────────────────────────────────────
    def import_qasm(self) -> None:
        path = self.pick_open_path("file.dialog.import_qasm", "file.filter.qasm")
        if path is None:
            return
        try:
            text = path.read_text(encoding="utf-8")
            warnings = import_qasm_text(self.ctx, text, drop_unused_variables=True)
        except UnicodeDecodeError as exc:
            error = ValueError(lmsg("gui.file_actions.02"))
            error.__cause__ = exc
            self.ctx.report_error("file.import_qasm", error)
            return
        except (QasmError, OSError) as exc:
            self.ctx.report_error("file.import_qasm", exc)
            return
        self._notify("status.qasm_imported", path=str(path))
        if warnings:
            self._notify(
                "status.qasm_warnings", warnings=lmsg("gui.file_actions.01").join(warnings)
            )

    def export_qasm(self, version: int) -> None:
        _flush_pending_code(self.ctx)
        suggested = (self.ctx.project_path or Path(self.ctx.tr("file.untitled"))).stem + ".qasm"
        path = self.pick_save_path(
            "file.dialog.export_qasm", f"file.filter.qasm{version}", suggested, export=True
        )
        if path is None:
            return
        model = self.ctx.document.model
        try:
            path.write_text(to_qasm2(model) if version == 2 else to_qasm3(model), encoding="utf-8")
        except (QasmError, OSError) as exc:
            self.ctx.report_error("file.export_qasm", exc)
            return
        self._notify("status.qasm_exported", path=str(path))

    def export_latex(self) -> None:
        _flush_pending_code(self.ctx)
        suggested = (self.ctx.project_path or Path(self.ctx.tr("file.untitled"))).stem + ".tex"
        path = self.pick_save_path(
            "file.dialog.export_latex", "file.filter.latex", suggested, export=True
        )
        if path is None:
            return
        try:
            path.write_text(to_latex(self.ctx.document.model), encoding="utf-8")
        except (LatexError, OSError) as exc:
            self.ctx.report_error("file.export_latex", exc)
            return
        self._notify("status.latex_exported", path=str(path))

    def export_script(self) -> None:
        """把完整的 Qiskit 腳本存成 .py，開頭附上執行紀錄。"""
        _flush_pending_code(self.ctx)
        stem = (self.ctx.project_path or Path(self.ctx.tr("file.untitled"))).stem
        path = self.pick_save_path(
            "file.dialog.export_script",
            "file.filter.script",
            f"{stem}_script.py",  # 專案叫 qiskit 時不能存成 qiskit.py，不然腳本會匯入到它自己
            export=True,
        )
        if path is None:
            return
        try:
            path.write_text(script_file_text(self.ctx), encoding="utf-8")
        except (ValueError, OSError) as exc:
            self.ctx.report_error("file.export_script", exc)
            return
        self._notify("status.script_exported", path=str(path))

    def export_format(self, format_id: str) -> Path | None:
        """外掛註冊的匯出格式：跳出存檔視窗、寫檔、顯示結果。格式的 `build` 丟的 ValueError
        （這個電路轉不成這個格式）和寫檔失敗，都走白話的錯誤說明。回傳存好的路徑（取消或失敗是 None）。"""
        _flush_pending_code(self.ctx)
        fmt = EXPORTERS.get(format_id)
        if fmt is None:
            self.ctx.report_error(
                "file.export_format", ValueError(lmsg("core.exporters.02", format=format_id))
            )
            return None
        title = (
            self.ctx.tr(fmt.title_key)
            if self.ctx.catalog.has(fmt.title_key)
            else (fmt.title_literal or fmt.id)
        )
        try:
            content = fmt.build(self.ctx.document.model)
        except ValueError as exc:  # 轉不成這個格式：先說明，不用等使用者選完檔名
            self.ctx.report_error("file.export_format", exc)
            return None
        suggested = (
            self.ctx.project_path or Path(self.ctx.tr("file.untitled"))
        ).stem + fmt.extension
        path, _ = QFileDialog.getSaveFileName(
            self.window,
            self.ctx.tr("file.dialog.export_format", title=title),
            str(self.ctx.export_start_dir() / suggested),
            self.ctx.tr("file.filter.export_format", title=title, extension=fmt.extension),
        )
        if not path:
            return None
        try:
            Path(path).write_text(content, encoding="utf-8")
        except OSError as exc:
            self.ctx.report_error("file.export_format", exc)
            return None
        self.ctx.remember_export_folder(Path(path).parent)
        self._notify("status.exported", title=title, path=path)
        return Path(path)

    def _notify(self, key: str, **kwargs: str) -> None:
        notify = self.ctx.services.get("notify_status")
        if notify is not None:
            notify(key, **kwargs)


__all__ = ["CANCEL", "DISCARD", "SAVE", "FileController"]
