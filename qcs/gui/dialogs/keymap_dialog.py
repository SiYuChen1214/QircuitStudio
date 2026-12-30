"""快捷鍵設定：搜尋命令、按下按鍵就錄製、衝突提示、恢復預設。改了立即生效並存檔。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from qcs.app.commands import Command
from qcs.app.context import AppContext
from qcs.app.keymap import keys_conflict
from qcs.app.search import best_score
from qcs.core.messages import lmsg
from qcs.gui.dialogs import release_when_closed
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets.data_table import NAME, TEXT, DataTable
from qcs.gui.widgets.elided_label import ElidedLabel


class KeymapDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("KeymapDialog")
        self.setWindowTitle(ctx.tr("keymap.title"))
        self.resize(780, 560)
        layout = QVBoxLayout(self)

        self.search = QLineEdit()
        self.search.setObjectName("KeymapSearch")
        self.search.setPlaceholderText(ctx.tr("keymap.search"))
        self.search.textChanged.connect(self.fill)
        layout.addWidget(self.search)

        self.table = DataTable(
            ctx,
            "KeymapTable",
            [
                (ctx.tr("keymap.col.command"), NAME),
                (ctx.tr("keymap.col.category"), TEXT),
                (ctx.tr("keymap.col.keys"), TEXT),
                (ctx.tr("keymap.col.default"), TEXT),
            ],
            stretch=0,
        )
        self.table.currentCellChanged.connect(lambda *_: self._on_select())
        layout.addWidget(self.table, 1)

        # 自己一行、放不下就縮略：命令名稱長短差很多，和按鈕擠同一行會把整個視窗撐寬
        self.target = ElidedLabel(ctx.tr("keymap.pick"))
        layout.addWidget(self.target)

        edit_row = QHBoxLayout()
        self.editor = QKeySequenceEdit()
        self.editor.setObjectName("KeymapEditor")
        self.editor.setMaximumSequenceLength(2)  # 最多兩段，例如 Ctrl+K, Ctrl+S
        self.editor.setClearButtonEnabled(True)
        self.apply_button = self._button("keymap.apply", self.apply_edit, "KeymapApply")
        self.clear_button = self._button("keymap.clear", self.clear_keys, "KeymapClear")
        self.reset_button = self._button("keymap.reset", self.reset_selected, "KeymapReset")
        edit_row.addWidget(self.editor, 1)
        for b in (self.apply_button, self.clear_button, self.reset_button):
            edit_row.addWidget(b)
        layout.addLayout(edit_row)
        line = self.editor.findChild(QLineEdit)
        line.ensurePolished()  # 套上樣式表之後，字級與留白才是真的
        metrics = line.fontMetrics()
        padding = line.minimumSizeHint().width() - metrics.maxWidth()
        prompt = metrics.horizontalAdvance(ctx.tr("keymap.press"))
        self.editor.setMinimumWidth(prompt + padding)  # 大字級時按鈕很寬，提示仍要看得完

        bottom = QHBoxLayout()
        self.message = QLabel("")
        self.message.setObjectName("KeymapMessage")
        self.message.setWordWrap(True)
        self.message.setProperty("qcsRole", "muted")
        self.reset_all_button = self._button("keymap.reset_all", self.reset_all, "KeymapResetAll")
        bottom.addWidget(self.message, 1)
        bottom.addWidget(self.reset_all_button)
        layout.addLayout(bottom)
        self.editor.keySequenceChanged.connect(self._preview_conflicts)
        self.editor.keySequenceChanged.connect(self._show_prompt)
        self.editor.editingFinished.connect(self._show_prompt)
        self.rows: list[Command] = []
        self.fill()

    def _button(self, key: str, handler, name: str) -> QPushButton:
        b = QPushButton(self.ctx.tr(key))
        b.setObjectName(name)
        b.clicked.connect(lambda _c=False: handler())
        return b

    # ── 清單 ───────────────────────────────────────────
    def fill(self, *_args, select: str | None = None) -> None:
        ctx = self.ctx
        query = self.search.text().strip()
        keymap = ctx.keymap
        commands = []
        for cmd in ctx.commands:
            texts = [
                ctx.command_title(cmd),
                cmd.id,
                ctx.tr(cmd.category),
                *cmd.keywords,
                *keymap.keys_for(cmd),
            ]
            if not query or best_score(query, texts) is not None:
                commands.append(cmd)
        commands.sort(key=lambda c: (ctx.tr(c.category), ctx.command_title(c)))
        conflicting = {cid for ids in keymap.conflicts().values() for cid in ids}
        self.rows = commands
        with self.table.filling():
            self.table.setRowCount(len(commands))
            for row, cmd in enumerate(commands):
                keys = ", ".join(keymap.keys_for(cmd)) or "—"
                default = ", ".join(cmd.default_keys) or "—"
                if cmd.id in keymap.overrides:
                    keys += " " + ctx.tr("keymap.changed_mark")
                if cmd.id in conflicting:
                    keys = f"⚠ {keys}"
                cells = (ctx.command_title(cmd), ctx.tr(cmd.category), keys, default)
                for col, text in enumerate(cells):
                    self.table.put(row, col, text).setData(Qt.ItemDataRole.UserRole, cmd.id)
                if select == cmd.id:
                    self.table.selectRow(row)
        if self.rows and self.table.currentRow() < 0:
            self.table.selectRow(0)
        self._on_select()

    def selected_command(self) -> Command | None:
        row = self.table.currentRow()
        return self.rows[row] if 0 <= row < len(self.rows) else None

    def _on_select(self) -> None:
        cmd = self.selected_command()
        has = cmd is not None
        for w in (self.editor, self.apply_button, self.clear_button, self.reset_button):
            w.setEnabled(has)
        if cmd is None:
            self.target.setText(self.ctx.tr("keymap.pick"))
            return
        self.target.setText(self.ctx.command_title(cmd))
        keys = self.ctx.keymap.keys_for(cmd)
        self.editor.blockSignals(True)
        self.editor.setKeySequence(QKeySequence(keys[0]) if keys else QKeySequence())
        self.editor.blockSignals(False)
        self._show_prompt()
        self.message.setText("")

    def _show_prompt(self, *_args) -> None:
        """Qt 每次重設欄位都會換回自己的提示，用詞和介面其他地方不同。"""
        self.editor.findChild(QLineEdit).setPlaceholderText(self.ctx.tr("keymap.press"))

    # ── 衝突 ───────────────────────────────────────────
    def _typed(self) -> str:
        return self.editor.keySequence().toString(QKeySequence.SequenceFormat.PortableText)

    def conflicts_of(self, cmd: Command, key: str) -> list[Command]:
        if not key:
            return []
        return [
            other
            for other in self.ctx.commands
            if other.id != cmd.id
            and any(keys_conflict(key, k) for k in self.ctx.keymap.keys_for(other))
        ]

    def _preview_conflicts(self) -> None:
        cmd = self.selected_command()
        key = self._typed()
        if cmd is None or not key:
            return
        clash = self.conflicts_of(cmd, key)
        if clash:
            names = lmsg("app.style.themes.05").join(self.ctx.command_title(c) for c in clash)
            self.message.setText(self.ctx.tr("keymap.conflict", shortcut=key, names=names))
        else:
            self.message.setText("")

    # ── 動作 ───────────────────────────────────────────
    def apply_edit(self, *, resolve: str | None = None) -> bool:
        """套用輸入的按鍵。有衝突時問使用者：從其他命令拿走這個按鍵，或取消。
        resolve（測試用）："steal" 直接拿走、"cancel" 取消。"""
        cmd = self.selected_command()
        if cmd is None:
            return False
        key = self._typed()
        if not key:
            return self.clear_keys()
        clash = self.conflicts_of(cmd, key)
        if clash:
            choice = resolve or self._ask_conflict(key, clash)
            if choice != "steal":
                return False
            for other in clash:
                keys = self.ctx.keymap.keys_for(other)
                remaining = [k for k in keys if not keys_conflict(k, key)]
                self.ctx.keymap.set_keys(other.id, remaining)
        self.ctx.keymap.set_keys(cmd.id, [key])
        self._saved(cmd.id)
        return True

    def _ask_conflict(self, key: str, clash: list[Command]) -> str:
        names = lmsg("app.style.themes.05").join(self.ctx.command_title(c) for c in clash)
        box = QMessageBox(self)
        release_when_closed(box)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(self.ctx.tr("keymap.conflict.title"))
        box.setText(self.ctx.tr("keymap.conflict.body", shortcut=key, names=names))
        steal = box.addButton(
            self.ctx.tr("keymap.conflict.steal"), QMessageBox.ButtonRole.AcceptRole
        )
        box.addButton(self.ctx.tr("template.dialog.close"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return "steal" if box.clickedButton() is steal else "cancel"

    def clear_keys(self) -> bool:
        cmd = self.selected_command()
        if cmd is None:
            return False
        self.ctx.keymap.set_keys(cmd.id, [])
        self._saved(cmd.id)
        return True

    def reset_selected(self) -> None:
        cmd = self.selected_command()
        if cmd is not None:
            self.ctx.keymap.reset(cmd.id)
            self._saved(cmd.id)

    def reset_all(self, *, confirm: bool = True) -> None:
        if confirm:
            answer = QMessageBox.question(
                self,
                self.ctx.tr("keymap.reset_all"),
                self.ctx.tr("keymap.reset_all.confirm"),
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.ctx.keymap.reset_all()
        self._saved(None)

    def _saved(self, select: str | None) -> None:
        try:
            self.ctx.keymap.save()
        except OSError as exc:
            self.message.setText(str(exc))
        self.fill(select=select)
