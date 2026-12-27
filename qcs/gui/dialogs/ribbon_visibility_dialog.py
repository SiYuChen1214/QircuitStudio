"""選擇功能區要顯示哪些分頁、群組、按鈕。

樹狀清單：分頁 → 群組 → 按鈕，打勾＝顯示。按「確定」才寫進設定 `ribbon.hidden`（沒打勾的路徑），
功能區會立刻重建。藏起來的只是功能區上的入口，命令本身還在，命令面板與快捷鍵照常能用。
「執行」和「自訂功能區」永遠不能藏（ribbon_layout.PROTECTED_COMMANDS），避免把自己鎖在外面。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.gui.motion import MotionDialog
from qcs.gui.ribbon_layout import (
    MINE_GROUP_KEY,
    PROTECTED_COMMANDS,
    Item,
    hidden_path,
    hidden_setting_key,
    is_item_hidden,
    item_key,
    resolved_tabs,
)

PATH_ROLE = Qt.ItemDataRole.UserRole


class RibbonVisibilityDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("RibbonVisibilityDialog")
        self.setWindowTitle(ctx.tr("ribbon.visibility.title"))
        self.resize(520, 560)
        self._titles = {c.id: ctx.command_title(c).replace("&", "") for c in ctx.commands}
        # 入門與完整模式各記一份隱藏清單：編輯的是目前這個模式的那份
        self.mode = str(ctx.settings.get("ui.mode"))
        self.key = hidden_setting_key(self.mode)

        root = QVBoxLayout(self)
        root.addWidget(QLabel(ctx.tr(f"ribbon.visibility.mode.{self.mode}")))
        root.addWidget(QLabel(ctx.tr("ribbon.visibility.hint")))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setObjectName("RibbonVisibilityTree")
        self.tree.itemChanged.connect(self._keep_locked_checked)
        root.addWidget(self.tree, 1)
        self._fill(ctx.settings.get(self.key))
        self.tree.expandAll()

        self.reset_button = QPushButton(ctx.tr("ribbon.visibility.reset"))
        self.reset_button.clicked.connect(lambda _c=False: self.reset_to_default())
        root.addWidget(self.reset_button)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ctx.tr("dialog.ok"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(ctx.tr("dialog.cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ── 清單 ────────────────────────────────────────────
    def _fill(self, paths: list[str]) -> None:
        hidden = frozenset(paths)
        parent_flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
        for tab in resolved_tabs(
            self.ctx.commands, self._titles, self.ctx.settings.get("ribbon.custom")
        ):
            tab_item = QTreeWidgetItem([self.ctx.tr(f"ribbon.tab.{tab.key}")])
            tab_item.setFlags(parent_flags | Qt.ItemFlag.ItemIsAutoTristate)
            tab_item.setData(0, PATH_ROLE, tab.key)
            for group in tab.groups:
                if group.key == MINE_GROUP_KEY:
                    continue  # 「我的功能」在自訂功能區視窗管理
                key = f"ribbon.group.{group.key}"
                title = self.ctx.tr(key if self.ctx.catalog.has(key) else group.key)
                group_item = QTreeWidgetItem([title])
                group_item.setFlags(parent_flags | Qt.ItemFlag.ItemIsAutoTristate)
                group_item.setData(0, PATH_ROLE, hidden_path(tab.key, group.key))
                for item in group.items:
                    if isinstance(item, Item):
                        title = self._titles[item.command]
                    else:
                        title = self.ctx.tr(item.label_key)
                    leaf = QTreeWidgetItem([title])
                    leaf.setData(0, PATH_ROLE, hidden_path(tab.key, group.key, item_key(item)))
                    locked = isinstance(item, Item) and item.command in PROTECTED_COMMANDS
                    if locked:  # 不能取消打勾；用提示說明原因
                        leaf.setFlags(Qt.ItemFlag.ItemIsEnabled)
                        leaf.setToolTip(0, self.ctx.tr("ribbon.visibility.locked"))
                    else:
                        leaf.setFlags(parent_flags)
                    shown = not is_item_hidden(hidden, tab.key, group.key, item)
                    group_item.addChild(leaf)
                    leaf.setCheckState(
                        0, Qt.CheckState.Checked if shown else Qt.CheckState.Unchecked
                    )
                if group_item.childCount():
                    tab_item.addChild(group_item)
            if tab_item.childCount():
                self.tree.addTopLevelItem(tab_item)
        # 使用者可能只暫時關閉外掛；編輯其他群組時要保留樹上沒有的路徑。
        known = {node.data(0, PATH_ROLE) for row in self._leaves() for node in row}
        self._unlisted = [p for p in paths if p not in known]
        self._original = list(paths)
        self._initial = self._collect_hidden()

    @staticmethod
    def _keep_locked_checked(item: QTreeWidgetItem, column: int) -> None:
        # Qt 對上層打勾時會連不可點的子項目一起改。維持鎖定按鈕的勾選與父節點的半選狀態。
        if (
            not item.flags() & Qt.ItemFlag.ItemIsUserCheckable
            and item.checkState(column) != Qt.CheckState.Checked
        ):
            item.setCheckState(column, Qt.CheckState.Checked)

    def _leaves(self):
        for t in range(self.tree.topLevelItemCount()):
            tab_item = self.tree.topLevelItem(t)
            for g in range(tab_item.childCount()):
                group_item = tab_item.child(g)
                for i in range(group_item.childCount()):
                    yield tab_item, group_item, group_item.child(i)

    def show_all(self) -> None:
        self._unlisted.clear()
        for _tab, _group, leaf in self._leaves():
            if leaf.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                leaf.setCheckState(0, Qt.CheckState.Checked)

    def reset_to_default(self) -> None:
        """還原這個模式的預設：完整模式是全部顯示，入門模式是入門版功能區。"""
        default = list(self.ctx.settings.specs.get(self.key).default)
        self.tree.clear()
        self._fill(default)
        self.tree.expandAll()

    def hidden_paths(self) -> list[str]:
        paths = self._collect_hidden()
        return self._original.copy() if paths == self._initial else paths

    def _collect_hidden(self) -> list[str]:
        """沒打勾的路徑。整個群組、整個分頁都沒打勾就只記上層（清單短、之後新增的按鈕也跟著藏）。"""
        paths: list[str] = self._unlisted.copy()
        for t in range(self.tree.topLevelItemCount()):
            tab_item = self.tree.topLevelItem(t)
            if _unchecked(tab_item):
                paths.append(tab_item.data(0, PATH_ROLE))
                continue
            for g in range(tab_item.childCount()):
                group_item = tab_item.child(g)
                if _unchecked(group_item):
                    paths.append(group_item.data(0, PATH_ROLE))
                    continue
                leaves = (group_item.child(i) for i in range(group_item.childCount()))
                paths += [leaf.data(0, PATH_ROLE) for leaf in leaves if _unchecked(leaf)]
        return paths

    def accept(self) -> None:
        self.ctx.settings.set(self.key, self.hidden_paths())
        super().accept()


def _unchecked(item: QTreeWidgetItem) -> bool:
    return item.checkState(0) == Qt.CheckState.Unchecked
