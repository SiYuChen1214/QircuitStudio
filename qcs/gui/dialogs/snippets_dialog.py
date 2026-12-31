"""樣式片段管理頁：開關每個片段、新增範例、開啟資料夾、重新載入、一鍵停用全部。

片段本身由主題引擎載入與套用（`gui/theme/engine.py`）；這裡只是它的操作介面。
改了立刻生效；編輯片段用記事本，存檔後由檔案監看自動重新套用。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.style.snippets import QSS_SUFFIX, TOKENS_SUFFIX, Kind, Snippet, SnippetError
from qcs.core.messages import lmsg
from qcs.gui.dialogs import release_when_closed
from qcs.gui.metrics import SNIPPETS_DETAIL_MIN_HEIGHT
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets.data_table import MARK, NAME, TEXT, DataTable

COL_ON, COL_NAME, COL_KIND, COL_STATUS, COL_EDIT = range(5)


def open_in_editor(path: Path) -> None:
    """用記事本開啟。.qss 在 Windows 上沒有預設的開啟程式，交給系統會跳出「要用什麼開啟」。"""
    if sys.platform == "win32":
        subprocess.Popen(["notepad.exe", str(path)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class SnippetsDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.engine = ctx.services["theme"]
        self.setObjectName("SnippetsDialog")
        self.setWindowTitle(ctx.tr("snippets.title"))
        self.resize(760, 520)
        self._syncing = False

        layout = QVBoxLayout(self)
        intro = QLabel(ctx.tr("snippets.intro"))
        intro.setObjectName("SnippetsIntro")
        intro.setWordWrap(True)
        intro.setProperty("qcsRole", "muted")
        layout.addWidget(intro)

        self.safe_banner = QLabel(ctx.tr("snippets.safe_banner"))
        self.safe_banner.setObjectName("SnippetsSafeBanner")
        self.safe_banner.setWordWrap(True)
        self.safe_banner.setProperty("qcsRole", "warning")
        # 先放進對話框再決定顯不顯示：還沒有父元件就設成可見，會先開成獨立的視窗
        layout.addWidget(self.safe_banner)
        self.safe_banner.setVisible(self.engine.safe_mode)

        buttons = QHBoxLayout()
        self.new_button = QPushButton(ctx.tr("snippets.new"))
        self.new_button.setObjectName("SnippetsNew")
        menu = QMenu(self.new_button)
        menu.addAction(ctx.tr("snippets.new.qss")).triggered.connect(
            lambda _c=False: self.prompt_new("qss")
        )
        menu.addAction(ctx.tr("snippets.new.tokens")).triggered.connect(
            lambda _c=False: self.prompt_new("tokens")
        )
        self.new_button.setMenu(menu)
        self.folder_button = self._button(
            "snippets.open_folder", "SnippetsOpenFolder", self.open_folder
        )
        self.reload_button = self._button("snippets.reload", "SnippetsReload", self.reload)
        self.disable_button = self._button(
            "snippets.disable_all", "SnippetsDisableAll", self.disable_all
        )
        buttons.addWidget(self.new_button)
        buttons.addWidget(self.folder_button)
        buttons.addWidget(self.reload_button)
        buttons.addStretch(1)
        buttons.addWidget(self.disable_button)
        layout.addLayout(buttons)

        self.table = DataTable(
            ctx,
            "SnippetsTable",
            [
                (ctx.tr("snippets.col.on"), MARK),
                (ctx.tr("snippets.col.name"), NAME),
                (ctx.tr("snippets.col.kind"), TEXT),
                (ctx.tr("snippets.col.status"), TEXT),
                ("", TEXT),
            ],
            stretch=COL_NAME,
        )
        self.table.itemChanged.connect(self._item_changed)
        self.table.currentCellChanged.connect(lambda *_: self._show_detail())
        layout.addWidget(self.table, 1)

        self.empty_label = QLabel(ctx.tr("snippets.empty"))
        self.empty_label.setObjectName("SnippetsEmpty")
        self.empty_label.setWordWrap(True)
        self.empty_label.setProperty("qcsRole", "muted")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_label)

        self.detail = QLabel(ctx.tr("snippets.detail.hint"))
        self.detail.setObjectName("SnippetsDetail")
        self.detail.setWordWrap(True)
        self.detail.setProperty("qcsRole", "muted")
        self.detail.setMinimumHeight(SNIPPETS_DETAIL_MIN_HEIGHT)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.detail)

        self.message = QLabel("")
        self.message.setObjectName("SnippetsMessage")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setProperty("qcsRole", "muted")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        self.engine.snippets_changed.connect(self.refresh)
        self.refresh()

    def _button(self, key: str, name: str, handler) -> QPushButton:
        button = QPushButton(self.ctx.tr(key))
        button.setObjectName(name)
        button.clicked.connect(lambda _c=False: handler())
        return button

    # ── 清單 ───────────────────────────────────────────
    def status_of(self, snippet: Snippet) -> tuple[str, str]:
        """（狀態代號, 顯示文字）。代號給測試與樣式用：applied／off／error／safe。"""
        tr = self.ctx.tr
        if snippet.enabled and self.engine.safe_mode:
            return "safe", tr("snippets.status.safe")
        if snippet.error:
            return "error", tr("snippets.status.error")
        if snippet.applied and snippet.warnings:
            return "applied", tr("snippets.status.applied_warn", n=len(snippet.warnings))
        if snippet.applied:
            return "applied", tr("snippets.status.applied")
        return "off", tr("snippets.status.off")

    def refresh(self) -> None:
        """依主題引擎目前的片段清單重畫（保留選取的那一列）。"""
        selected = self.selected_name()
        snippets = self.engine.snippets
        self._syncing = True
        try:
            with self.table.filling():
                self.table.setRowCount(len(snippets))
                for row, snippet in enumerate(snippets):
                    on = self.table.put_check(row, COL_ON, snippet.enabled)
                    on.setData(Qt.ItemDataRole.UserRole, snippet.name)
                    name = self.table.put(row, COL_NAME, snippet.name)
                    name.setToolTip(str(snippet.path))
                    self.table.put(row, COL_KIND, self.ctx.tr(f"snippets.kind.{snippet.kind}"))
                    code, text = self.status_of(snippet)
                    status = self.table.put(row, COL_STATUS, text)
                    status.setData(Qt.ItemDataRole.UserRole, code)
                    edit = QPushButton(self.ctx.tr("snippets.edit"))
                    edit.setObjectName(f"SnippetEdit_{snippet.name}")
                    edit.clicked.connect(lambda _c=False, p=snippet.path: open_in_editor(p))
                    self.table.put_widget(row, COL_EDIT, edit)
            self.empty_label.setVisible(not snippets)
            self.table.setVisible(bool(snippets))
            self.safe_banner.setVisible(self.engine.safe_mode)
            self.disable_button.setEnabled(any(s.enabled for s in snippets))
            if selected is not None:
                self.select(selected)
        finally:
            self._syncing = False
        self._show_detail()

    def row_of(self, name: str) -> int:
        for row in range(self.table.rowCount()):
            if self.table.item(row, COL_ON).data(Qt.ItemDataRole.UserRole) == name:
                return row
        return -1

    def select(self, name: str) -> None:
        row = self.row_of(name)
        if row >= 0:
            self.table.selectRow(row)
            self.table.setCurrentCell(row, COL_NAME)

    def selected_name(self) -> str | None:
        row = self.table.currentRow()
        if row < 0 or row >= self.table.rowCount():
            return None
        return self.table.item(row, COL_ON).data(Qt.ItemDataRole.UserRole)

    def _snippet(self, name: str | None) -> Snippet | None:
        return next((s for s in self.engine.snippets if s.name == name), None)

    def _show_detail(self) -> None:
        snippet = self._snippet(self.selected_name())
        if snippet is None:
            self.detail.setText(self.ctx.tr("snippets.detail.hint"))
            return
        lines = [snippet.error, *snippet.warnings] if snippet.error else list(snippet.warnings)
        self.detail.setText("\n".join(lines) if lines else self.ctx.tr("snippets.detail.ok"))

    # ── 動作 ───────────────────────────────────────────
    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._syncing or item.column() != COL_ON:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        self.engine.set_snippet_enabled(name, item.checkState() == Qt.CheckState.Checked)

    def prompt_new(self, kind: Kind) -> None:
        name, ok = QInputDialog.getText(
            self, self.ctx.tr("snippets.new"), self.ctx.tr("snippets.new.prompt")
        )
        if ok:
            self.create(name, kind, open_editor=True)

    def create(self, raw_name: str, kind: Kind, *, open_editor: bool = False) -> Path | None:
        try:
            path = self.engine.create_snippet(raw_name, kind)
        except SnippetError as exc:
            box = QMessageBox(self)
            release_when_closed(box)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(self.ctx.tr("snippets.new.failed"))
            box.setText(self.ctx.tr("snippets.new.failed"))
            box.setInformativeText(str(exc))
            box.open()
            self.message.setText(
                lmsg(
                    "gui.dialogs.appearance_dialog.01",
                    v=self.ctx.tr("snippets.new.failed"),
                    exc=exc,
                )
            )
            return None
        self.select(path.name)
        name = raw_name.strip()
        suffix = TOKENS_SUFFIX if kind == "tokens" else QSS_SUFFIX
        if path.name in (name, name + suffix):
            message = self.ctx.tr("snippets.new.done", name=path.name)
        else:
            message = self.ctx.tr("snippets.new.renamed", original=name, name=path.name)
        self.message.setText(message)
        if open_editor:
            open_in_editor(path)
        return path

    def open_folder(self) -> None:
        self.engine.snippets_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.engine.snippets_dir)))

    def reload(self) -> None:
        self.engine.apply()
        self.message.setText(self.ctx.tr("snippets.reloaded", n=len(self.engine.snippets)))

    def disable_all(self) -> None:
        self.engine.disable_all_snippets()
        self.message.setText(self.ctx.tr("snippets.disabled_all"))
