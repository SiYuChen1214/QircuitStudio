"""閘清單（IBM Composer 的 Operations 面板）：低飽和類別色填充的膠囊，可搜尋、可拖曳。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import QEvent, QMimeData, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QDrag, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.edits import AddOperation, DeleteCustomGate, RemoveOperations
from qcs.app.style.tokens import build_tokens
from qcs.core.gates import GATES, GateSpec
from qcs.core.gates.custom import custom_spec, is_custom
from qcs.core.messages import lmsg
from qcs.gui.canvas.view import MIME_GATE, MIME_MOVE, default_qubits
from qcs.gui.corners import inset_radius
from qcs.gui.metrics import GATE_TILE_MIN_SIZE, space
from qcs.gui.widgets.layouts import discard_item
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.styling import repolish

COLUMNS = 4  # 緊湊方塊：每列四個
TILE_HINT_WIDTH = 60  # 方塊的建議寬度（最小寬度仍是 44）
MAX_RECENT = 4  # 「最近使用」最多幾個
RECENT_ROW_HEIGHT = 40  # 「最近使用」那一列的高度（和方塊一樣高；空的時候也保留）
TILE_BORDER = 1.5  # 高對比主題的外框線寬（QSS 畫不出半像素，所以在 paintEvent 畫）
TINT_IDLE = 0.10  # 類別色蓋在方塊底色上的不透明度：一般
TINT_HOVER = 0.22  # 滑過
USED_DOT = 5  # 「已使用」小點的直徑（要比閘符號安靜）
CATEGORY_ORDER = ["pauli", "clifford", "phase", "rotation", "multi", "measure", "custom"]


class GateTile(QToolButton):
    dropped = Signal(str)

    def __init__(self, spec: GateSpec, text: str, tooltip: str) -> None:
        super().__init__()
        self.spec = spec
        self._tip = tooltip
        self.setText(spec.label if not is_custom(spec.id) else text)  # 方塊只放短標籤，全名在提示
        self.setObjectName(f"GateTile_{spec.id}")
        self.setProperty("qcsGate", spec.category)  # QSS 依類別上色
        self.setMinimumSize(*GATE_TILE_MIN_SIZE)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._press: QPoint | None = None

    def sizeHint(self) -> QSize:
        """每個方塊的建議大小一樣（和文字長短無關）。

        Qt 的格子版面把多出來的寬度「依建議寬度加上伸縮係數」分配，「SWAP」比「CX」的建議寬度大，
        拉寬面板時同一列的四個方塊寬度就會不一樣、看起來只有某一個在動。建議寬度一樣、
        每一欄的伸縮係數一樣，四個方塊才會一起等比例變寬。"""
        return QSize(TILE_HINT_WIDTH, 40)

    def _palette(self) -> GatePalette | None:
        palette = self.parent()
        while palette is not None and not isinstance(palette, GatePalette):
            palette = palette.parent()
        return palette

    def _tokens(self) -> Mapping[str, Any]:
        palette = self._palette()
        if palette is not None:
            from qcs.gui.panels.results import current_tokens

            return current_tokens(palette.ctx)
        return build_tokens("light")

    def is_filled(self) -> bool:
        """滑過或按下：QSS 把整顆填成類別色。"""
        return self.isEnabled() and (self.isDown() or self.underMouse())

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        tokens = self._tokens()
        category = str(self.property("qcsGate") or "custom")
        filled = self.is_filled()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        radius = float(tokens["radius.lg"])
        rect = QRectF(self.rect())
        if self.isEnabled() and not filled:
            # 類別只用低飽和的底色表示（一般 TINT_IDLE、滑過 TINT_HOVER），不再有色條與粗外框：
            # 顏色直接融進按鈕，而不是貼在按鈕上的裝飾
            tint = QColor(tokens[f"gate.{category}"])
            tint.setAlphaF(TINT_HOVER if self.underMouse() else TINT_IDLE)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(tint)
            painter.drawRoundedRect(rect, radius, radius)
            # 高對比主題仍要看得清楚元件邊界；其他主題平常不畫外框（選取中由 QSS 畫 2 px 外框）
            if tokens.get("theme.contrast") == "high" and not self.property("qcsPicked"):
                inset = TILE_BORDER / 2
                painter.setPen(QPen(QColor(tokens["color.border-strong"]), TILE_BORDER))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                inner_radius = inset_radius(radius, inset)
                painter.drawRoundedRect(
                    rect.adjusted(inset, inset, -inset, -inset), inner_radius, inner_radius
                )
        if self.property("qcsUsed"):
            # 「這種閘已經用在電路裡」：右上角一個小點，不整顆填滿（填滿留給「準備放置」）。
            # 填滿時改用填色上的文字色，主色的點在類別色上會看不見
            dot = tokens[f"gate.{category}.on"] if filled else tokens["color.accent"]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(dot))
            painter.drawEllipse(self.width() - 11, 6, USED_DOT, USED_DOT)
        painter.end()

    def release_if_stuck(self) -> None:
        """滑鼠左鍵其實已經放開、方塊卻還停在「按下」（紫色填滿）→ 放開它。

        拖曳（QDrag）會吃掉放開滑鼠的事件，方塊就可能卡住。"""
        if self.isDown() and not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            self.setDown(False)
            self.update()

    def event(self, event) -> bool:
        if event.type() in (
            QEvent.Type.HoverEnter,
            QEvent.Type.HoverMove,
            QEvent.Type.HoverLeave,
            QEvent.Type.Enter,
            QEvent.Type.Leave,
            QEvent.Type.MouseMove,
        ):
            self.release_if_stuck()
        # 提示：全名＋矩陣（矩陣要用到 Qiskit，滑過時才算，算過就快取）
        if event.type() == QEvent.Type.ToolTip:
            QToolTip.showText(event.globalPos(), self.tip_html(), self)
            return True
        return super().event(event)

    def tip_html(self) -> str:
        from html import escape

        from qcs.core.gates.matrix import gate_matrix_text, has_small_matrix

        text = f"<b>{escape(self._tip)}</b>"
        palette = self._palette()
        if palette is not None and (hint := palette.ctx.gate_hint(self.spec.id)):
            text += f"<br>{escape(hint)}"
        if palette is not None and not palette.ctx.show_gate_matrices():
            if has_small_matrix(self.spec):
                text += f"<br>{escape(palette.ctx.tr('inspector.matrix_hint'))}"
            return text
        matrix = None if is_custom(self.spec.id) else gate_matrix_text(self.spec)
        if matrix:
            if self.spec.num_qubits == 2 and palette is not None:
                text += f"<br>{escape(palette.ctx.tr('canvas.matrix_order'))}"
            text += f"<pre style='margin:4px 0 0 0'>{escape(matrix)}</pre>"
        return text

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if (
            self._press is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and (event.position().toPoint() - self._press).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            self._press = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_GATE, self.spec.id.encode())
            drag.setMimeData(mime)
            action = drag.exec(Qt.DropAction.CopyAction)
            # 拖曳開始後放開滑鼠的事件會被拖曳吃掉，按鈕會一直停在「按下」（紫色填滿）的狀態
            self.setDown(False)
            self.update()
            if action == Qt.DropAction.CopyAction:
                self.dropped.emit(self.spec.id)
            return
        super().mouseMoveEvent(event)


class GatePalette(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("GatePalette")
        self.ctx = ctx
        self.tiles: list[GateTile] = []
        self.recent: list[str] = []  # 最近用過的閘（這次開啟程式以來，新的在前）
        self._recent_tiles: list[GateTile] = []
        self._headings: list[QLabel] = []
        self.setAcceptDrops(True)  # 把畫布上的閘拖回來＝刪除

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText(ctx.tr("gates.search"))
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)

        hint = self.hint = QLabel(ctx.tr("gates.hint"))
        hint.setProperty("qcsRole", "muted")
        hint.setWordWrap(True)
        hint.setVisible(False)  # 平常不顯示說明文字；拖到清單上要刪除時才出現警告
        layout.addWidget(hint)

        no_match = self.no_match = QLabel()  # 搜尋不到任何閘時的說明（空白狀態）
        no_match.setObjectName("GatePaletteNoMatch")
        no_match.setProperty("qcsRole", "muted")
        no_match.setWordWrap(True)
        no_match.setVisible(False)
        layout.addWidget(no_match)

        holder = QWidget()
        self.grid = QGridLayout(holder)
        self.grid.setContentsMargins(0, space(self.ctx, 1), 0, space(self.ctx, 1))
        self.grid.setHorizontalSpacing(space(self.ctx, 1.5))
        self.grid.setVerticalSpacing(space(self.ctx, 1.5))
        for column in range(COLUMNS):  # 四欄等比例伸縮：拉寬面板時同一列的方塊一起變寬
            self.grid.setColumnStretch(column, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(holder)
        layout.addWidget(scroll, 1)
        self.fade = ScrollFade(scroll, ctx)  # 下面還有內容時，底緣淡出提示

        # 外掛新增或移除閘時重建。GATES 是整個程式共用的註冊表，比這個面板活得久（外掛面板被
        # 移除、視窗關閉後它還在），所以面板被銷毀時一定要取消連接，不然下次閘有變動就去叫已經
        # 不存在的面板
        disconnect_gates = GATES.changed.connect(self._build)
        self.destroyed.connect(lambda *_: disconnect_gates())
        self._custom_signature = self._definition_signature()
        ctx.document.changed.connect(self._on_document_changed)
        ctx.selection.changed.connect(self.refresh_states)
        self._build()

    def _custom_menu(self, tile: QToolButton, name: str, pos) -> None:
        """右鍵自訂閘：刪除這個定義（電路裡還在用的會擋下並說明）。"""
        menu = QMenu(self)
        action = menu.addAction(self.ctx.tr("gate.custom.delete", name=name))
        action.triggered.connect(lambda: self.delete_custom(name))
        menu.exec(tile.mapToGlobal(pos))
        menu.deleteLater()

    def delete_custom(self, name: str) -> None:
        try:
            self.ctx.document.execute(DeleteCustomGate(name))
        except ValueError as exc:
            self.ctx.report_error("palette.delete_custom", exc)

    def refresh_states(self) -> None:
        """依電路更新每個方塊的狀態：已使用（小紫點）、選取中的閘（紫色外框）、不能用（停用）。

        一般＝深灰；滑過＝稍亮；準備放置（按下、拖曳中）＝紫色填滿——這些由樣式表處理。"""
        model = self.ctx.document.model
        used = {op.gate for op in model.operations}
        by_id = {op.id: op.gate for op in model.operations}
        selected = {by_id[i] for i in self.ctx.selection.ids if i in by_id}
        for tile in (*self.tiles, *self._recent_tiles):
            tile.release_if_stuck()
            spec = tile.spec
            usable = default_qubits(spec.id, 0, model.num_qubits, spec) is not None
            tile.setEnabled(usable)
            for name, value in (("qcsUsed", spec.id in used), ("qcsPicked", spec.id in selected)):
                if bool(tile.property(name)) != value:
                    tile.setProperty(name, value)
                    repolish(tile)
            tile.update()

    def _definition_signature(self) -> tuple:
        # 不同檔案可能有同名、位元數或種類不同的閘。
        return tuple(
            (name, definition["kind"], definition["num_qubits"])
            for name, definition in self.ctx.document.model.definitions.items()
        )

    def _on_document_changed(self, _revision: int = 0) -> None:
        signature = self._definition_signature()
        if signature != self._custom_signature:
            self._custom_signature = signature
            self._build()
        else:
            self.refresh_states()

    def _build(self) -> None:
        for tile in self.tiles:
            tile.hide()  # 原因見 _layout_tiles
            tile.setParent(None)
            tile.deleteLater()
        self.tiles = []
        ordered = sorted(
            GATES,
            key=lambda s: (
                CATEGORY_ORDER.index(s.category) if s.category in CATEGORY_ORDER else 99,
                s.num_qubits,
            ),
        )
        for spec in ordered:
            tile = GateTile(spec, self.ctx.gate_full(spec.id), self.ctx.gate_name(spec.id))
            tile.clicked.connect(lambda _c=False, s=spec: self._append(s.id))
            self.tiles.append(tile)
        for name, definition in self.ctx.document.model.definitions.items():  # 這份電路的自訂閘
            spec = custom_spec(name, definition)
            kind = self.ctx.tr(f"gate.custom.kind.{definition['kind']}")
            tip = self.ctx.tr("gate.custom.tip", kind=kind, n=spec.num_qubits)
            tile = GateTile(spec, name, tip)
            tile.clicked.connect(lambda _c=False, s=spec: self._append(s.id))
            tile.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            tile.customContextMenuRequested.connect(
                lambda pos, t=tile, n=name: self._custom_menu(t, n, pos)
            )
            self.tiles.append(tile)
        for tile in self.tiles:
            tile.dropped.connect(self.note_used)
        self._filter(self.search.text())

    def _heading(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("qcsRole", "muted")
        label.setObjectName("GateGroupHeading")  # 樣式片段 API：小字、降低亮度、上方留白
        self._headings.append(label)
        return label

    def _layout_tiles(self, visible: list[GateTile], *, show_recent: bool = True) -> None:
        """依類別分組排列；搜尋時只顯示符合的方塊（空的分組不顯示標題）。"""
        for i in reversed(range(self.grid.count())):
            discard_item(self.grid, i)
        for w in (*self._headings, *self._recent_tiles):
            # 剛放進版面的元件，Qt 稍後才讓它顯示。連續重排時還沒輪到就拆下來，要先明確隱藏，
            # 不然輪到時它已經沒有父元件，會開成獨立的視窗
            w.hide()
            w.setParent(None)
            w.deleteLater()
        self._headings, self._recent_tiles = [], []
        # 這裡只「隱藏」；要顯示的方塊等放進版面（有了父元件）之後才 show。
        # 沒有父元件的 widget 一 show 就會變成獨立的頂層視窗，啟動時會閃出一堆小視窗。
        for tile in self.tiles:
            if tile not in visible:
                tile.setVisible(False)
        row = 0

        def add_section(title: str, tiles: list[GateTile]) -> None:
            nonlocal row
            if not tiles:
                return
            self.grid.addWidget(self._heading(title), row, 0, 1, COLUMNS)
            row += 1
            for n, tile in enumerate(tiles):
                self.grid.addWidget(tile, row + n // COLUMNS, n % COLUMNS)
            row += (len(tiles) + COLUMNS - 1) // COLUMNS

        if show_recent and not self.recent:
            # 還沒有用過的閘：也保留這一區（標題＋一列的高度）。要不然第一次放閘之後「最近使用」才冒出來，
            # 底下所有按鈕往下跳一截，找閘的位置全變了（實測）
            empty = QLabel(self.ctx.tr("gate.recent.empty"))
            empty.setProperty("qcsRole", "muted")
            empty.setWordWrap(True)
            empty.setMinimumHeight(RECENT_ROW_HEIGHT)
            empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            empty.setObjectName("GateRecentEmpty")
            self._headings.append(empty)  # 和標題一起清掉（_recent_tiles 裡只能放閘的方塊）
            self.grid.addWidget(self._heading(self.ctx.tr("gate.group.recent")), row, 0, 1, COLUMNS)
            row += 1
            self.grid.addWidget(empty, row, 0, 1, COLUMNS)
            row += 1
        if show_recent and self.recent:
            specs = {t.spec.id: t.spec for t in self.tiles}
            recent_tiles = []
            for gate_id in self.recent:
                spec = specs.get(gate_id)
                if spec is None:
                    continue
                tile = GateTile(spec, spec.label, self.ctx.gate_full(spec.id))
                tile.dropped.connect(self.note_used)
                tile.clicked.connect(lambda _c=False, s=spec: self._append(s.id))
                recent_tiles.append(tile)
            self._recent_tiles = recent_tiles
            add_section(self.ctx.tr("gate.group.recent"), recent_tiles)
        groups: dict[str, list[GateTile]] = {}
        for tile in visible:
            groups.setdefault(tile.spec.category, []).append(tile)
        for category in [*CATEGORY_ORDER, *[c for c in groups if c not in CATEGORY_ORDER]]:
            add_section(self.ctx.tr(f"gate.group.{category}"), groups.get(category, []))
        for tile in visible:  # 都已經在版面裡了，show 不會變成獨立視窗
            tile.setVisible(True)
        self.grid.setRowStretch(row, 1)
        self.refresh_states()

    def _filter(self, text: str) -> None:
        q = text.strip().lower()
        if not q:
            self.no_match.setVisible(False)
            self._layout_tiles(self.tiles)
            return
        shown = []
        for tile in self.tiles:
            spec = tile.spec
            if is_custom(spec.id):
                hay = f"{spec.label} custom 自訂".lower()
            else:
                hay = " ".join(
                    [spec.id, spec.label, self.ctx.gate_full(spec.id), spec.category, self.ctx.gate_name(spec.id),
                     self.ctx.tr(f"gate.group.{spec.category}")]
                ).lower()  # fmt: skip
            if q in hay:
                shown.append(tile)
        self._layout_tiles(shown, show_recent=False)
        self.no_match.setVisible(not shown)
        if not shown:
            self.no_match.setText(self.ctx.tr("gates.none", query=text.strip()))

    # ── 把畫布上的閘拖到這裡刪除 ─────────────────────────
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_MOVE):
            self.hint.setText(self.ctx.tr("gates.drop_delete"))
            self.hint.setVisible(True)
            self.hint.setProperty("qcsRole", "warning")
            repolish(self.hint)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME_MOVE):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._reset_hint()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self._reset_hint()
        mime = event.mimeData()
        if not mime.hasFormat(MIME_MOVE):
            return
        self.delete_operation(int(bytes(mime.data(MIME_MOVE)).decode()))
        event.acceptProposedAction()

    def delete_operation(self, op_id: int) -> None:
        try:
            self.ctx.document.execute(RemoveOperations({op_id}))
        except ValueError as exc:
            self.ctx.report_error("palette.delete", exc)

    def _reset_hint(self) -> None:
        self.hint.setText(self.ctx.tr("gates.hint"))
        self.hint.setVisible(False)
        self.hint.setProperty("qcsRole", "muted")
        repolish(self.hint)

    def note_used(self, gate: str) -> None:
        """記下最近用過的閘（從清單按下或拖到畫布都會呼叫），重新排列「最近使用」。"""
        self.recent = [gate, *[g for g in self.recent if g != gate]][:MAX_RECENT]
        if not self.search.text().strip():
            self._layout_tiles(self.tiles)

    def _append(self, gate: str) -> None:
        """按一下方塊：把閘加到 q0（雙位元閘加到 q0、q1），接在電路最後。"""
        model = self.ctx.document.model
        qubits = default_qubits(gate, 0, model.num_qubits, model.spec(gate))
        try:
            if qubits is None:
                raise ValueError(lmsg("gui.canvas.view.01"))
            edit = AddOperation(gate, qubits)
            view = self.ctx.services.get("canvas_view")
            if view is not None:  # 點擊加閘：閘從按下的那顆按鈕飛到電路上（動作連到來源）
                source = QApplication.focusWidget()
                if isinstance(source, GateTile):
                    at = source.mapToGlobal(source.rect().center())
                else:
                    at = QCursor.pos()
                view.animator.note_add("click", at)
            self.ctx.document.execute(edit)
            self.note_used(gate)
            if edit.created_id is not None:
                self.ctx.selection.set({edit.created_id})
        except ValueError as exc:
            self.ctx.report_error("palette.append", exc)
