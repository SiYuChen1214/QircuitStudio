"""命令面板（Ctrl+P）。陽春版：模糊搜尋、最近使用排前面、Enter 執行。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qcs.app.commands import Command
from qcs.app.context import AppContext
from qcs.app.search import best_score
from qcs.core.messages import lmsg
from qcs.gui.metrics import space
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets.styling import repolish

_ID_ROLE = Qt.ItemDataRole.UserRole


def _squash(text: str) -> str:
    return "".join(text.lower().split())


def name_match_bonus(query: str, command: Command, title: str) -> int:
    """查詢剛好是某個功能的「名字」時，「開啟那個功能」要排在它的子操作前面。

    實測：搜「逐步檢視」，第一個結果是「逐步檢視：上一步」。因為「逐步檢視：…」開頭的子操作有九個，
    「顯示面板：逐步檢視」的名字在後面，模糊分數比較低。顯示面板的命令標題是「顯示面板：<名字>」，
    名字和查詢完全一樣就大幅加分；查詢只是名字的開頭，小幅加分。標題完全等於查詢也一樣加分。"""
    q = _squash(query)
    if not q:
        return 0
    if _squash(title) == q:
        return 200
    if command.id.startswith("view.show_panel."):
        name = _squash(title.replace(":", "：").rsplit("：", 1)[-1])
        if name == q:
            return 200
        if name.startswith(q):
            return 40
    return 0


def rank_commands(ctx: AppContext, query: str) -> list[Command]:
    """依查詢排序可執行的命令。空查詢：最近使用的在前，其餘照分類與名稱排。"""
    cc = ctx.command_context
    candidates = [c for c in ctx.commands if ctx.commands.is_enabled(c.id, cc)]
    recent: list[str] = list(ctx.recent_commands.items)
    if not query.strip():

        def key(c: Command) -> tuple[int, int, str]:
            idx = recent.index(c.id) if c.id in recent else 999
            return (0 if c.id in recent else 1, idx, ctx.tr(c.category) + ctx.command_title(c))

        return sorted(candidates, key=key)

    scored: list[tuple[int, Command]] = []
    for c in candidates:
        title = ctx.command_title(c)
        texts = [title, c.id, ctx.tr(c.category), *c.keywords]
        score = best_score(query, texts)
        if score is not None:
            score += name_match_bonus(query, c, title)
            if c.id in recent:
                score += 5  # 最近用過的略微加分
            scored.append((score, c))
    scored.sort(key=lambda sc: (-sc[0], ctx.command_title(sc[1])))
    return [c for _, c in scored]


def remember_recent(ctx: AppContext, command_id: str) -> None:
    ctx.recent_commands.add(command_id)


class CommandPalette(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("CommandPalette")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.resize(600, 420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(
            space(self.ctx, 3), space(self.ctx, 3), space(self.ctx, 3), space(self.ctx, 3)
        )
        self.input = QLineEdit()
        self.input.setObjectName("CommandPaletteInput")
        self.input.setPlaceholderText(ctx.tr("palette.placeholder"))
        self.list = QListWidget()
        self.list.setObjectName("CommandPaletteList")
        layout.addWidget(self.input)
        layout.addWidget(self.list, 1)

        self.input.textChanged.connect(self.refresh)
        self.input.installEventFilter(self)
        self.list.itemActivated.connect(self._run_item)
        self.list.itemClicked.connect(self._run_item)
        self.list.currentRowChanged.connect(self._sync_selection)
        self.list.verticalScrollBar().valueChanged.connect(self._fill_rows)
        self._selected = -1
        self._chosen = False  # 單擊和 activated 可能為同一次操作各送一次
        self.refresh()

    # ── 內容 ───────────────────────────────────────────
    def refresh(self) -> None:
        self.list.clear()
        self._selected = -1
        results = rank_commands(self.ctx, self.input.text())
        if not results:
            empty = QListWidgetItem(self.ctx.tr("palette.empty"))
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(empty)
            return
        # 列高要明確算出來：QListWidget 不會替 setItemWidget 的元件自動撐高，文字會被切掉
        height = max(self._row(results[0]).sizeHint().height(), self.fontMetrics().height() + 20)
        for cmd in results:
            item = QListWidgetItem()
            item.setData(_ID_ROLE, cmd.id)
            item.setSizeHint(QSize(0, height))
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self._fill_rows()

    def _fill_rows(self) -> None:
        """只替看得到的列建元件。命令有兩百多個，全部建好要 0.3 秒以上，而且打字時每按一個鍵就重來一次。"""
        view = self.list.viewport().rect()
        first = self.list.indexAt(view.topLeft()).row()
        last = self.list.indexAt(view.bottomLeft()).row()
        for row in range(max(first, 0), (last if last >= 0 else self.list.count() - 1) + 1):
            item = self.list.item(row)
            command = self.ctx.commands.get(item.data(_ID_ROLE) or "")
            if command is None or self.list.itemWidget(item) is not None:
                continue
            widget = self._row(command)
            self.list.setItemWidget(item, widget)
            hint = widget.sizeHint().width()
            if hint > view.width():  # 名稱很長：留給它完整的寬度，可以左右捲
                item.setSizeHint(QSize(hint, item.sizeHint().height()))
        self._sync_selection(self.list.currentRow())

    def _sync_selection(self, current: int) -> None:
        """選中列的底色是強調色，文字要改用 on-accent 色，否則對比度不夠。"""
        previous, self._selected = self._selected, current
        for row in {previous, current}:
            item = self.list.item(row)
            widget = self.list.itemWidget(item) if item is not None else None
            if widget is None:
                continue
            for label in widget.findChildren(QLabel):
                if bool(label.property("qcsSelected")) != (row == current):
                    label.setProperty("qcsSelected", row == current)
                    repolish(label)

    def _row(self, cmd: Command) -> QWidget:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(space(self.ctx, 1), 2, space(self.ctx, 1), 2)
        title = QLabel(self.ctx.command_title(cmd))
        title.setObjectName("PaletteTitle")
        category = QLabel(self.ctx.tr(cmd.category))
        category.setObjectName("PaletteMeta")
        keys = self.ctx.keymap.keys_for(cmd)
        right = category.text() + (lmsg("gui.commands.palette.01", v=keys[0]) if keys else "")
        category.setText(right)
        h.addWidget(title, 1)
        h.addWidget(category)
        return row

    def visible_command_ids(self) -> list[str]:
        ids = []
        for i in range(self.list.count()):
            cid = self.list.item(i).data(_ID_ROLE)
            if cid:
                ids.append(cid)
        return ids

    # ── 操作 ───────────────────────────────────────────
    def _run_item(self, item: QListWidgetItem) -> None:
        command_id = item.data(_ID_ROLE)
        window = self.parentWidget()
        if not command_id or window is None or self._chosen:
            return
        self._chosen = True
        ctx = self.ctx

        def run() -> None:
            if not window.isVisible():  # 排到之前主視窗就關了
                return
            # 先執行、再記錄：順序很重要（見 qcs/app/recent.py 的說明與回歸測試）
            ctx.run_command(command_id)
            remember_recent(ctx, command_id)

        # 等這次滑鼠或按鍵事件處理完再執行：命令開的子視窗會跑巢狀事件迴圈，面板在裡面被釋放，
        # 回到清單的滑鼠事件時就閃退。排在主視窗名下，視窗銷毀了就不會執行
        QTimer.singleShot(0, window, run)
        self.accept()

    def run_current(self) -> None:
        item = self.list.currentItem()
        if item is not None:
            self._run_item(item)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            key = event.key()  # type: ignore[attr-defined]
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                step = 1 if key == Qt.Key.Key_Down else -1
                row = min(max(self.list.currentRow() + step, 0), self.list.count() - 1)
                self.list.setCurrentRow(row)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.run_current()
                return True
        return super().eventFilter(obj, event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:  # 顯示在主視窗上緣中央，像 VS Code
            geo = parent.geometry()
            self.move(geo.center().x() - self.width() // 2, geo.top() + 80)
        self.input.setFocus()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fill_rows()  # 顯示之後才知道清單有多高
