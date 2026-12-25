"""命令 → QAction → 選單。選單、快捷鍵都從命令註冊表產生，這裡不放任何「自己的」動作。"""

from __future__ import annotations

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMainWindow, QMenu

from qcs.app.context import AppContext
from qcs.core.events import Signal
from qcs.gui.widgets.field_state import finish_typing

# 選單順序；沒列到的分類（外掛新增的）排在後面
MENU_ORDER = [
    "cat.file",
    "cat.edit",
    "cat.circuit",
    "cat.view",
    "cat.workspace",
    "cat.settings",
    "cat.plugins",
    "cat.help",
]


class CommandActions:
    """為每個命令建立一個 QAction，掛在主視窗上（快捷鍵才會在整個視窗生效）。"""

    def __init__(self, window: QMainWindow, ctx: AppContext) -> None:
        self.window = window
        self.ctx = ctx
        self.actions: dict[str, QAction] = {}
        self.menus: dict[str, QMenu] = {}
        self._conditional_actions: dict[str, QAction] = {}
        self.rebuilt = Signal()  # 動作重建後通知（工具列要跟著重建）
        ctx.commands.changed.connect(self.rebuild)
        ctx.keymap.changed.connect(self.rebuild)
        ctx.document.changed.connect(lambda _rev: self.refresh_enabled())
        ctx.selection.changed.connect(self.refresh_enabled)
        ctx.qiskit_ready_changed.connect(self.refresh_enabled)
        self.rebuild()

    def rebuild(self) -> None:
        for action in self.actions.values():
            self.window.removeAction(action)
            action.deleteLater()
        self.actions.clear()
        self._conditional_actions.clear()
        bar = self.window.menuBar()
        bar.clear()
        self.menus.clear()

        categories: dict[str, list] = {}
        for cmd in self.ctx.commands:
            action = QAction(self.ctx.command_title(cmd), self.window)
            action.setObjectName(f"action:{cmd.id}")
            tip_key = f"{cmd.title_key}.tip"
            if self.ctx.catalog.has(tip_key):
                action.setWhatsThis(self.ctx.tr(tip_key))
            keys = self.ctx.keymap.keys_for(cmd)
            if keys:
                action.setShortcuts([QKeySequence(k) for k in keys])
            action.triggered.connect(lambda _checked=False, cid=cmd.id: self._trigger(cid))
            self.window.addAction(action)
            self.actions[cmd.id] = action
            if cmd.when is not None:
                self._conditional_actions[cmd.id] = action
            if cmd.in_menu:
                categories.setdefault(cmd.category, []).append(cmd)

        ordered = [c for c in MENU_ORDER if c in categories]
        ordered += [c for c in categories if c not in MENU_ORDER]
        for category in ordered:
            menu = bar.addMenu(self.ctx.tr(category))
            menu.setObjectName(f"menu:{category}")
            self.menus[category] = menu
            for cmd in categories[category]:
                menu.addAction(self.actions[cmd.id])
            menu.aboutToShow.connect(self.refresh_enabled)
        self.refresh_enabled()
        self.rebuilt.emit()

    def _trigger(self, command_id: str) -> None:
        finish_typing()
        self.ctx.run_command(command_id)
        self.refresh_enabled()

    def refresh_enabled(self) -> None:
        cc = self.ctx.command_context
        # 框選可能頻繁更新，只重算有啟用條件的動作。
        for cid, action in self._conditional_actions.items():
            enabled = self.ctx.commands.is_enabled(cid, cc)
            if action.isEnabled() != enabled:
                action.setEnabled(enabled)
