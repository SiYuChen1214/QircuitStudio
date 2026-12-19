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
    PROTECTED_COMMANDS,
    RIBBON_TABS,
    Item,
    hidden_path,
    hidden_setting_key,
    is_item_hidden,
    item_key,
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
        root.addWidget(self.tree, 1)
        self._fill(frozenset(ctx.settings.get(self.key)))
        self.tree.expandAll()

        self.reset_button = QPushButton(ctx.tr("ribbon.visibility.reset"))
        self.reset_button.clicked.connect(lambda _c=False: self.reset_to_default())
        root.addWidget(self.reset_button)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    # ── 清單 ────────────────────────────────────────────
    def _fill(self, hidden: frozenset[str]) -> None:
        known = set(self._titles)
        parent_flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
        for tab in RIBBON_TABS:
            tab_item = QTreeWidgetItem([self.ctx.tr(f"ribbon.tab.{tab.key}")])
            tab_item.setFlags(parent_flags | Qt.ItemFlag.ItemIsAutoTristate)
            tab_item.setData(0, PATH_ROLE, tab.key)
            for group in tab.groups:
                group_item = QTreeWidgetItem([self.ctx.tr(f"ribbon.group.{group.key}")])
                group_item.setFlags(parent_flags | Qt.ItemFlag.ItemIsAutoTristate)
                group_item.setData(0, PATH_ROLE, hidden_path(tab.key, group.key))
                for item in group.items:
                    if isinstance(item, Item):
                        if item.command not in known:
                            continue  # 命令不存在（外掛沒裝）：功能區上本來就看不到，不用列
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

    def _leaves(self):
        for t in range(self.tree.topLevelItemCount()):
            tab_item = self.tree.topLevelItem(t)
            for g in range(tab_item.childCount()):
                group_item = tab_item.child(g)
                for i in range(group_item.childCount()):
                    yield tab_item, group_item, group_item.child(i)

    def show_all(self) -> None:
        for _tab, _group, leaf in self._leaves():
            if leaf.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                leaf.setCheckState(0, Qt.CheckState.Checked)

    def reset_to_default(self) -> None:
        """還原這個模式的預設：完整模式是全部顯示，入門模式是入門版功能區。"""
        default = frozenset(self.ctx.settings.specs.get(self.key).default)
        self.tree.clear()
        self._fill(default)
        self.tree.expandAll()

    def hidden_paths(self) -> list[str]:
        """沒打勾的路徑。整個群組、整個分頁都沒打勾就只記上層（清單短、之後新增的按鈕也跟著藏）。"""
        paths: list[str] = []
        for t in range(self.tree.topLevelItemCount()):
            tab_item = self.tree.topLevelItem(t)
            tab_leaves = [leaf for _t, _g, leaf in self._leaves() if _t is tab_item]
            if tab_leaves and all(_unchecked(leaf) for leaf in tab_leaves):
                paths.append(tab_item.data(0, PATH_ROLE))
                continue
            for g in range(tab_item.childCount()):
                group_item = tab_item.child(g)
                leaves = [group_item.child(i) for i in range(group_item.childCount())]
                if all(_unchecked(leaf) for leaf in leaves):
                    paths.append(group_item.data(0, PATH_ROLE))
                    continue
                paths += [leaf.data(0, PATH_ROLE) for leaf in leaves if _unchecked(leaf)]
        return paths

    def accept(self) -> None:
        self.ctx.settings.set(self.key, self.hidden_paths())
        super().accept()


def _unchecked(leaf: QTreeWidgetItem) -> bool:
    return leaf.checkState(0) == Qt.CheckState.Unchecked
