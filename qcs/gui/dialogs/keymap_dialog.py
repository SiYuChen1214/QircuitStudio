"""快捷鍵設定：搜尋命令、按下按鍵就錄製、衝突提示、恢復預設。改了立即生效並存檔。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qcs.app.commands import Command
from qcs.app.context import AppContext
from qcs.app.search import best_score
from qcs.core.messages import lmsg
from qcs.gui.dialogs import release_when_closed
from qcs.gui.motion import MotionDialog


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

        self.table = QTableWidget(0, 4)
        self.table.setObjectName("KeymapTable")
        self.table.setHorizontalHeaderLabels(
            [
                ctx.tr("keymap.col.command"),
                ctx.tr("keymap.col.category"),
                ctx.tr("keymap.col.keys"),
                ctx.tr("keymap.col.default"),
            ]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.currentCellChanged.connect(lambda *_: self._on_select())
        layout.addWidget(self.table, 1)

        edit_row = QHBoxLayout()
        self.target = QLabel(ctx.tr("keymap.pick"))
        self.editor = QKeySequenceEdit()
        self.editor.setObjectName("KeymapEditor")
        self.editor.setMaximumSequenceLength(2)  # 最多兩段，例如 Ctrl+K, Ctrl+S
        self.editor.setClearButtonEnabled(True)
        self.apply_button = self._button("keymap.apply", self.apply_edit, "KeymapApply")
        self.clear_button = self._button("keymap.clear", self.clear_keys, "KeymapClear")
        self.reset_button = self._button("keymap.reset", self.reset_selected, "KeymapReset")
        edit_row.addWidget(self.target, 1)
        edit_row.addWidget(self.editor)
        for b in (self.apply_button, self.clear_button, self.reset_button):
            edit_row.addWidget(b)
        layout.addLayout(edit_row)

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
        self.table.setRowCount(len(commands))
        for row, cmd in enumerate(commands):
            keys = ", ".join(keymap.keys_for(cmd)) or "—"
            default = ", ".join(cmd.default_keys) or "—"
            if cmd.id in keymap.overrides:
                keys += " " + ctx.tr("keymap.changed_mark")
            for col, text in enumerate(
                (ctx.command_title(cmd), ctx.tr(cmd.category), keys, default)
            ):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, cmd.id)
                if cmd.id in conflicting and col == 2:
                    item.setText(f"⚠ {text}")
                self.table.setItem(row, col, item)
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
        self.message.setText("")

    # ── 衝突 ───────────────────────────────────────────
    def _typed(self) -> str:
        return self.editor.keySequence().toString(QKeySequence.SequenceFormat.PortableText)

    def conflicts_of(self, cmd: Command, key: str) -> list[Command]:
        if not key:
            return []
        out = []
        for other in self.ctx.commands:
            if other.id != cmd.id and key in self.ctx.keymap.keys_for(other):
                out.append(other)
        return out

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
                remaining = [k for k in self.ctx.keymap.keys_for(other) if k != key]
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

    def reset_all(self) -> None:
        self.ctx.keymap.reset_all()
        self._saved(None)

    def _saved(self, select: str | None) -> None:
        try:
            self.ctx.keymap.save()
        except OSError as exc:
            self.message.setText(str(exc))
        self.fill(select=select)
