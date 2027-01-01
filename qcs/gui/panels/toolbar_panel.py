"""工具列面板：Word 式功能區（上方分頁、下方展開長方形），左邊有復原、重做、執行、取消的快速存取鈕，
右邊是工作區切換。和其他卡片一樣能拖曳、縮放、關閉。"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QToolButton, QVBoxLayout, QWidget

from qcs.app.context import AppContext
from qcs.gui.metrics import space
from qcs.gui.ribbon_layout import hidden_setting_key
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.layouts import discard_item
from qcs.gui.widgets.ribbon import ITEM_HEIGHT, Ribbon, font_extra
from qcs.gui.widgets.ribbon_icons import command_icon, glyph_icon
from qcs.gui.widgets.styling import repolish

TOOLBAR_COMMANDS = ("edit.undo", "edit.redo", "sim.run", "sim.cancel")
# 切換鈕 → 內建工作區（命令 view.workspace.<key>）。「報告截圖」是特殊用途，仍從檢視選單進去。
# 「全面」（全部面板，預設）放最左邊
MODE_WORKSPACES = {
    "all": "builtin.all",
    "edit": "builtin.edit",
    "analysis": "builtin.analysis",
    "code": "builtin.code",
}
# 這些設定一改，功能區就要重建（ui.mode 換了，要用另一份隱藏清單、膠囊也要跟著亮）
RIBBON_SETTINGS = (
    "ribbon.custom",
    "ribbon.mode",
    "ribbon.hidden",
    "ribbon.hidden.beginner",
    "ui.mode",
)
UI_MODES = ("beginner", "research")  # 膠囊的兩段：入門、完整


class ToolbarPanel(QWidget):
    """上面一排分頁、下面展開功能區（Word 式）。最左邊是常駐的快速存取鈕，最右邊是工作區切換。"""

    height_changed = Signal()  # 展開／收合時，停靠區要跟著調整高度
    outline_changed = Signal()  # 選中的分頁換了：外框的凸起要跟著移動

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setObjectName("ToolbarPanel")
        self._actions: dict = {}
        self.mode_control: SegmentedControl | None = None
        self.ui_mode_control: SegmentedControl | None = None  # 入門｜完整 膠囊
        self.ribbon: Ribbon | None = None
        self._workspaces_disconnect = None
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(space(self.ctx, 1), 0, space(self.ctx, 1), 0)
        self._column.setSpacing(0)
        self._current_tab: str | None = None
        self._collapsed = False
        self._reserve = 124  # 視窗按鈕佔的寬度，由主視窗量好後設定
        ctx.settings.changed.connect(
            lambda key: self.rebuild() if key in RIBBON_SETTINGS and self._actions else None
        )
        ctx.results.run_state_changed.connect(self.sync_run_state)
        theme = ctx.services.get("theme")
        if theme is not None:  # 換主題時圖示要重畫成新的顏色
            theme.changed.connect(lambda _t: self.rebuild())

    def populate(self, actions: dict) -> None:
        """由主視窗在命令動作建好後呼叫；命令增減（外掛）時會再呼叫一次。"""
        self._actions = actions
        self.rebuild()

    def set_right_reserve(self, width: int) -> None:
        self._reserve = width
        if self.ribbon is not None:
            self.ribbon.set_reserve(width)

    def _fix_height(self) -> None:
        """功能區只有兩種高度：展開、收合。高度固定成剛好需要的，面板才不會比停靠區高
        （捲動區出現、底緣淡出），停靠區也不能比它矮或高（不然只會把下面的面板往下壓）。"""
        if self.ribbon is not None:
            self.setFixedHeight(self.ribbon.needed_height())

    def folder_geometry(self):
        """停靠區外框用（座標是這個面板的）：卡片是功能區的展開區，分頁凸起在選中的分頁上。"""
        if self.ribbon is None:
            return None
        from PySide6.QtCore import QPoint, QRect

        found = self.ribbon.folder_geometry()
        if found is None:
            return None
        card, tab = found
        origin = self.ribbon.mapTo(self, QPoint(0, 0))
        card = QRect(card.topLeft() + origin, card.size())
        if tab is not None:
            tab = (tab[0] + origin.x(), tab[1] + origin.x(), tab[2] + origin.y())
        return card, tab

    def needed_height(self) -> int:
        return self.ribbon.needed_height() if self.ribbon is not None else 0

    def rebuild(self) -> None:
        if self.ribbon is not None:  # 重建後回到原本的分頁與展開狀態
            self._current_tab = self.ribbon.current
            self._collapsed = self.ribbon.collapsed
        while self._column.count():
            widget = discard_item(self._column, 0)
            if widget is not None:
                # 這裡只移出版面。下一輪才 deleteLater，期間不能讓舊按鈕擋住新功能區。
                widget.hide()
                widget.deleteLater()
        for act in list(super().actions()):
            self.removeAction(act)
        quick: list[QWidget] = []
        for command_id in TOOLBAR_COMMANDS:
            action = self._actions.get(command_id)
            if action is None:
                continue
            icon = self._icon(command_id)
            if icon is not None:
                action.setIcon(icon)
            action.setToolTip(action.text().replace("&", ""))
            self.addAction(action)
            button = QToolButton()
            button.setDefaultAction(action)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setIconSize(QSize(20, 20))
            button.setFixedHeight(ITEM_HEIGHT + font_extra(self.ctx))
            button.setObjectName("ToolbarButton")
            if command_id == "sim.run":
                button.setProperty("qcsVariant", "primary")
            quick.append(button)
        # 工作區切換：全面、編輯、看結果、看程式碼，一鍵可達（不用記快捷鍵、不用開命令面板）
        height = ITEM_HEIGHT + font_extra(self.ctx)
        modes = [(key, self.ctx.tr(f"toolbar.mode.{key}")) for key in MODE_WORKSPACES]
        self.mode_control = SegmentedControl(modes, chip_gap=2)
        self.mode_control.setObjectName("ToolbarModes")
        # 分頁列裡放得下，下緣不會被切掉；每顆鈕也要明確給高度，不然會縮成一小條、圓角就變方的
        self.mode_control.setFixedHeight(height)
        for segment in self.mode_control._buttons.values():
            segment.setFixedHeight(height)
        self.mode_control.setToolTip(self.ctx.tr("toolbar.mode.tip"))
        self.mode_control.changed.connect(lambda key: self.ctx.run_command(f"view.workspace.{key}"))
        # 入門｜完整 膠囊：介面模式（功能區顯示什麼、結果怎麼呈現），不是面板版面，所以放在工作區切換旁邊
        ui_mode = str(self.ctx.settings.get("ui.mode"))
        self.ui_mode_control = SegmentedControl(
            [(key, self.ctx.tr(f"toolbar.ui_mode.{key}")) for key in UI_MODES],
            ui_mode if ui_mode in UI_MODES else "research",
            chip_gap=2,
        )
        self.ui_mode_control.setObjectName("ToolbarUiMode")
        self.ui_mode_control.setFixedHeight(height)
        for segment in self.ui_mode_control._buttons.values():
            segment.setFixedHeight(height)
        self.ui_mode_control.setToolTip(self.ctx.tr("toolbar.ui_mode.tip"))
        self.ui_mode_control.changed.connect(lambda key: self.ctx.run_command(f"ui.mode.{key}"))
        self.ribbon = Ribbon(
            self.ctx,
            self._actions,
            leading=quick,
            trailing=[self.ui_mode_control, self.mode_control],
            icon_for=self._icon,
            glyph_for=self._glyph,
            mode=str(self.ctx.settings.get("ribbon.mode")),
            current=self._current_tab or "home",
            collapsed=self._collapsed,
            reserve=self._reserve,
            custom_ids=list(self.ctx.settings.get("ribbon.custom")),
            hidden=list(self.ctx.settings.get(hidden_setting_key(ui_mode))),
        )
        self.ribbon.height_changed.connect(self._fix_height)
        # 訊號直接接訊號：接 .emit 的話，每次重建都會多留一份 Python 回呼
        self.ribbon.height_changed.connect(self.height_changed)
        self.ribbon.outline_changed.connect(self.outline_changed)
        self._column.addWidget(self.ribbon)
        self._column.addStretch(1)
        self._fix_height()
        self.height_changed.emit()
        self._connect_workspaces()
        self.sync_mode()
        self.sync_run_state()

    def _tokens(self):
        theme = self.ctx.services.get("theme")
        if theme is None or not theme.tokens:
            return None
        return theme.tokens

    def _icon(self, command_id: str):
        t = self._tokens()
        if t is None:
            return None
        running = bool(getattr(self.ctx.results, "running", False))
        color = t["color.text"]
        if command_id == "sim.run":
            color = t["color.on-accent"]
        elif command_id == "sim.cancel" and running:
            color = t["color.on-error"]  # 只有真的在算的時候，停止鈕才是紅底白圖示
        disabled = t["color.text-disabled"]
        return command_icon(command_id, color, disabled)

    def _glyph(self, name: str):
        t = self._tokens()
        if t is None:
            return None
        return glyph_icon(name, t["color.text"], t["color.text-disabled"])

    def sync_run_state(self) -> None:
        """執行是主要操作；停止鈕平常低調，只有模擬在跑的時候才轉成紅色。"""
        running = bool(getattr(self.ctx.results, "running", False))
        action = self._actions.get("sim.cancel")
        if action is not None:
            icon = self._icon("sim.cancel")
            if icon is not None:
                action.setIcon(icon)
        for button in self.findChildren(QToolButton):
            if button.defaultAction() is not None and button.defaultAction() is action:
                button.setProperty("qcsVariant", "danger" if running else "")
                repolish(button)

    # ── 工作區三段切換跟著目前的工作區 ───────────────────────
    def _workspaces(self):
        return self.ctx.services.get("workspaces")

    def _connect_workspaces(self) -> None:
        """工作區管理員比工具列晚建立：第一次有的時候才接上，之後切換工作區會通知這裡。"""
        manager = self._workspaces()
        if manager is None or self._workspaces_disconnect is not None:
            return
        self._workspaces_disconnect = manager.changed.connect(self.sync_mode)
        self.destroyed.connect(lambda *_a, d=self._workspaces_disconnect: d())

    def sync_mode(self) -> None:
        control = self.mode_control
        if control is None:
            return
        self._connect_workspaces()
        manager = self._workspaces()
        current = getattr(manager, "current", None)
        for key, workspace_id in MODE_WORKSPACES.items():
            if workspace_id == current:
                control.set_value(key)
                return
        control.clear_value()  # 報告模式、使用者自己的工作區：全都不亮
