"""電路畫布：顯示、拖放、選取、右鍵選單。

所有修改都經過 Document.execute(edit)，所以都能復原。滑鼠操作只是「產生編輯」，
邏輯（插入位置、欄位）在 core.model.layout，可以不開視窗測試。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDrag,
    QHelpEvent,
    QPainter,
    QPainterPath,
    QPen,
    QTransform,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsPathItem,
    QGraphicsView,
    QMenu,
    QRubberBand,
    QToolTip,
)

from qcs.app.context import AppContext
from qcs.app.edits import AddOperation, AssignQubits, MoveOperation
from qcs.app.qubit_slots import available_qubits, qubit_slots
from qcs.core.gates import GATES, GateSpec
from qcs.core.gates.custom import is_custom
from qcs.core.gates.matrix import can_show_matrix, operation_matrix
from qcs.core.messages import lmsg
from qcs.core.model.layout import insertion_index
from qcs.gui.canvas.animation import CanvasAnimator
from qcs.gui.canvas.scene import OP_ID, CircuitScene, column_at, column_x, qubit_at, wire_y
from qcs.gui.canvas.snap_glide import SnapGlide
from qcs.gui.corners import CANVAS_CORNER_GAP, inset_radius
from qcs.gui.widgets.anim import SpringValue, animation_allowed

MIME_GATE = "application/x-qcs-gate"  # 從閘清單拖來：內容是閘的代號
MIME_MOVE = "application/x-qcs-op"  # 在畫布上移動：內容是閘的 id


WIRE_RIGHT_INSET = 16  # Logical px from the canvas frame, independent of circuit zoom.


def default_qubits(
    gate: str, qubit: int, num_qubits: int, spec: GateSpec | None = None
) -> tuple[int, ...] | None:
    """放下閘時，依滑鼠所在的線決定作用的位元。

    多位元閘：這條線是第一個位元（控制），接著依序用下面的線；下面不夠就改往上，
    再不夠就用其他還空著的線。位元總數不夠這個閘就回傳 None。
    """
    spec = spec or GATES.get(gate)
    if spec is None:
        return None
    if gate == "barrier":  # 隔板預設橫跨所有的量子位元
        return tuple(range(num_qubits))
    n = spec.num_qubits
    if n == 1:
        return (qubit,)
    if num_qubits < n:
        return None
    if qubit + n <= num_qubits:
        return tuple(range(qubit, qubit + n))
    if qubit - (n - 1) >= 0:
        return tuple(range(qubit, qubit - n, -1))
    return (qubit, *[q for q in range(num_qubits) if q != qubit][: n - 1])


class CircuitView(QGraphicsView):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setObjectName("CircuitView")
        self.scene_ = CircuitScene()
        self.setScene(self.scene_)
        self.viewport().setMouseTracking(True)  # 沒按著滑鼠也收得到移動：閘的 hover 外框
        self.setAcceptDrops(True)
        self.setRenderHint(self.renderHints().Antialiasing)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)  # 見 _hold_still
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        # 底色自己畫成圓角（drawBackground）。視窗元件的底不能先填滿，否則四個角會是方的
        self.viewport().setAutoFillBackground(False)
        self.setViewportUpdateMode(
            QGraphicsView.ViewportUpdateMode.FullViewportUpdate
        )  # 捲動時角落不被搬動
        self._press_pos: QPoint | None = None
        self._press_op: int | None = None
        self._drag_wire: int | None = None
        self._band = QRubberBand(QRubberBand.Shape.Rectangle, self.viewport())  # 框選
        self._band_origin: QPoint | None = None
        self._band_base: set[int] = set()
        self._zoom = self._zoom_goal = 1.0  # 畫面上現在的倍率、要去的倍率
        # 走的是倍率的對數：從 40% 放大和從 200% 放大，看起來一樣快
        self._zoom_glide = SpringValue(ctx, 0.0, response=0.16, parent=self)
        self._zoom_glide.changed.connect(self._show_zoom)
        self._zoom_hold = (QPointF(), QPointF())  # 縮放時不動的點：在畫面上、在場景裡的位置
        self._step_marker: int | None = None  # 逐步檢視的游標所在的欄
        self._step_partial = False
        ctx.services["canvas_view"] = self  # 縮放命令用

        self.animator = CanvasAnimator(self)  # 放閘、移閘的動作（animation.py）
        self.snap_glide = SnapGlide(ctx, self)  # 拖閘時，放置提示框像被磁鐵吸過去一樣滑到下一格
        self._selection_pulse: QGraphicsPathItem | None = None
        self._last_pulsed_op: int | None = None
        self._pulse_fade = SpringValue(ctx, 0.0, response=0.24, parent=self)
        self._pulse_fade.changed.connect(self._update_selection_pulse)
        self._drop_valid: bool | None = None
        self._warning_fade = SpringValue(ctx, 1.0, response=0.20, parent=self)
        self._warning_fade.changed.connect(self._update_drop_warning)
        self._built_revision: int | None = None  # 場景是照哪一版電路畫的
        ctx.document.changed.connect(lambda _rev: self.rebuild())
        ctx.selection.changed.connect(self._on_selection_changed)
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(lambda _t: self.rebuild())
        self.rebuild()

    def _fit_wires(self) -> None:
        self.scene_.fit_width(self.viewport().width() / self._zoom)
        self._fit_wire_end()

    def _fit_wire_end(self) -> None:
        # Measure from the view edge, so the scrollbar does not add its width to the gap.
        viewport = self.viewport().geometry()
        x = min(viewport.width() - 1, self.width() - WIRE_RIGHT_INSET - viewport.x())
        to_scene, _ok = self.viewportTransform().inverted()
        self.scene_.set_visible_wire_end(to_scene.map(QPointF(x, 0)).x())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_wires()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        if not hasattr(self, "animator"):
            return  # 還在建立
        self.animator.land()
        if dx:
            self._fit_wire_end()

    def drawBackground(self, painter: QPainter, rect) -> None:
        """畫布底色用圓角矩形畫。QSS 的 border-radius 管不到 QGraphicsView 的視埠（viewport），
        只好自己畫；圓角大小讀 radius.lg 權杖，和旁邊的卡片一致。"""
        tokens = self.tokens
        radius = inset_radius(float(tokens["radius.lg"]), CANVAS_CORNER_GAP)
        painter.save()
        painter.resetTransform()  # 視埠座標：圓角要貼著視窗的四個角，不能跟著縮放、捲動
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.viewport().rect()), radius, radius)
        painter.fillPath(path, QBrush(QColor(tokens["color.card"])))
        painter.restore()

    # ── 縮放（Ctrl＋滾輪，或命令：放大、縮小、恢復 100%）──────────
    ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 0.4, 3.0, 1.2

    @property
    def zoom(self) -> float:
        """畫面上現在的倍率（用命令縮放的途中會連續變化）。"""
        return self._zoom

    def set_zoom(self, value: float, at: QPointF | None = None) -> None:
        """馬上換成這個倍率。滾輪和觸控板用：畫面要跟著手走，不能慢半拍。at＝滑鼠在畫面上的位置。"""
        self._zoom_goal = min(self.ZOOM_MAX, max(self.ZOOM_MIN, value))
        self._hold_still(at)
        self._zoom_glide.jump(math.log(self._zoom_goal))

    def zoom_by(self, factor: float, at: QPointF | None = None) -> None:
        self.set_zoom(self._zoom * factor, at)

    def _hold_still(self, at: QPointF | None) -> None:
        """決定縮放時哪一點不動：滑鼠指著的地方；用命令時是畫面中央。

        還沒往右（往下）捲的話就用左緣（上緣）。電路靠左上放，以中央為準放大，
        位元名稱和第一個閘會跑出畫面。"""
        if at is None:
            across, down = self.horizontalScrollBar(), self.verticalScrollBar()
            area = self.viewport().rect()
            at = QPointF(
                area.width() / 2 if across.value() > across.minimum() else 0.0,
                area.height() / 2 if down.value() > down.minimum() else 0.0,
            )
        to_scene, _ok = self.viewportTransform().inverted()
        self._zoom_hold = (at, to_scene.map(at))

    def glide_zoom(self, factor: float | None) -> None:
        """命令用：平順地放大或縮小 factor 倍，None＝恢復 100%。

        倍數從「要去的倍率」算起，連按三下就是三格，不會因為前一次還沒走完而少放大。"""
        value = 1.0 if factor is None else self._zoom_goal * factor
        self._zoom_goal = min(self.ZOOM_MAX, max(self.ZOOM_MIN, value))
        self._hold_still(None)
        self._zoom_glide.retarget(math.log(self._zoom_goal))

    def _show_zoom(self, log_zoom: float) -> None:
        arrived = log_zoom == self._zoom_glide.target
        self._zoom = self._zoom_goal if arrived else math.exp(log_zoom)
        self.animator.land()
        self.setTransform(QTransform.fromScale(self._zoom, self._zoom))
        self._fit_wires()
        at, scene = self._zoom_hold
        self.horizontalScrollBar().setValue(round(scene.x() * self._zoom - at.x()))
        self.verticalScrollBar().setValue(round(scene.y() * self._zoom - at.y()))

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            # 滑鼠一格是 120。觸控板雙指縮放會送來很多個小的，要照轉動的量算：
            # 以前每個小事件都跳一整格，輕輕一捏就衝到最大或最小
            self.zoom_by(self.ZOOM_STEP ** (event.angleDelta().y() / 120), event.position())
            event.accept()
            return
        super().wheelEvent(event)

    @property
    def tokens(self):
        theme = self.ctx.services.get("theme")
        if theme is not None and theme.tokens:
            return theme.tokens
        from qcs.app.style.tokens import build_tokens

        return build_tokens("light")

    def rebuild(self) -> None:
        before = self.animator.snapshot()  # 動畫要比對重畫前後的位置
        self._selection_pulse = None  # populate() 會刪掉場景中舊的提示框
        across = self.horizontalScrollBar()
        leftmost = across.value() == across.minimum()
        self.scene_.populate(
            self.ctx.document.model,
            self.tokens,
            self.ctx.selection.ids,
        )
        self._fit_wires()
        if leftmost:  # 名稱變長時場景往左延伸；捲軸停在原處的話，新的名稱會在畫面外
            across.setValue(across.minimum())
        self._built_revision = self.ctx.document.revision
        self._update_minimum_height()
        self.animator.play(before)
        if self._step_marker is not None:
            self.scene_.show_step_marker(self._step_marker, self.tokens, self._step_partial)

    # 畫布最矮不能低於這個高度（量子位元很多時改用捲動，不能讓畫布吃掉整個視窗）
    MAX_MINIMUM_HEIGHT = 420

    def _update_minimum_height(self) -> None:
        """畫布的最小高度跟著量子位元數走，至少放得下每一條量子線。

        實測：面板互相擠壓時，兩個位元的 Bell 電路的第二條線被裁掉，畫面看起來像電路不完整。
        分隔線可以拖，但拖不到比這更小；位元很多（超過上限）才改用捲動。"""
        needed = int(self.scene_.sceneRect().height()) + 2 * self.frameWidth()
        self.setMinimumHeight(min(needed, self.MAX_MINIMUM_HEIGHT))

    def set_step_marker(self, column: int | None, partial: bool = False) -> None:
        """逐步檢視的游標（執行完第 column 欄）；None＝不顯示。"""
        self._step_marker, self._step_partial = column, partial
        self.scene_.show_step_marker(column, self.tokens, partial)

    def _on_selection_changed(self) -> None:
        """只有選取改變（電路沒變）：只調整外框，不重建整個場景；電路已經變了就整個重建。"""
        if self._built_revision == self.ctx.document.revision:
            self.scene_.set_selection(set(self.ctx.selection.ids))
        else:
            self.rebuild()
        ids = self.ctx.selection.ids
        op_id = next(iter(ids)) if len(ids) == 1 else None
        if op_id != self._last_pulsed_op:
            self._last_pulsed_op = op_id
            self._show_selection_pulse(op_id)

    def _show_selection_pulse(self, op_id: int | None) -> None:
        if self._selection_pulse is not None:
            self.scene_.removeItem(self._selection_pulse)
            self._selection_pulse = None
        if op_id is None or not animation_allowed(self.ctx):
            self._pulse_fade.jump(0.0)
            return
        items = self.scene_.op_items.get(op_id)
        if not items:
            return
        bounds = items[0].sceneBoundingRect()
        for item in items[1:]:
            bounds = bounds.united(item.sceneBoundingRect())
        path = QPainterPath()
        path.addRoundedRect(bounds.adjusted(-4, -4, 4, 4), 9, 9)
        pulse = QGraphicsPathItem(path)
        pulse.setPen(QPen(QColor(self.tokens["color.focus-ring"]), 2.5))
        pulse.setZValue(3.5)
        self.scene_.addItem(pulse)
        self._selection_pulse = pulse
        self._pulse_fade.jump(0.9)
        self._pulse_fade.retarget(0.0)

    def _update_selection_pulse(self, value: float) -> None:
        if self._selection_pulse is not None:
            self._selection_pulse.setOpacity(max(0.0, value))
            if value <= 0.01:
                self.scene_.removeItem(self._selection_pulse)
                self._selection_pulse = None

    # ── 命中測試 ───────────────────────────────────────
    def op_at(self, view_pos: QPoint) -> int | None:
        for item in self.items(view_pos):
            op_id = item.data(OP_ID)
            if op_id is not None:
                return int(op_id)
        return None

    def drop_target(self, view_pos: QPoint) -> tuple[int, int]:
        """（欄, 位元），由滑鼠位置換算。"""
        p = self.mapToScene(view_pos)
        return column_at(p.x()), qubit_at(p.y(), self.ctx.document.model.num_qubits)

    # ── 選取與拖曳既有的閘 ─────────────────────────────
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            self._press_pos = pos
            self._press_op = self.op_at(pos)
            if self._press_op is None:  # 空白處：開始框選（按住 Ctrl 就加選）
                self._band_origin = pos
                self._band_base = (
                    set(self.ctx.selection.ids)
                    if event.modifiers() & Qt.KeyboardModifier.ControlModifier
                    else set()
                )
                self.ctx.selection.set(set(self._band_base))
            else:
                ids = set(self.ctx.selection.ids)
                modifiers = event.modifiers()
                if modifiers & (
                    Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
                ):
                    ids ^= {self._press_op}
                    if modifiers & Qt.KeyboardModifier.ShiftModifier:
                        self._press_pos = None  # 加選手勢不會因為滑鼠微移而拖動閘
                else:
                    ids = {self._press_op}
                self.ctx.selection.set(ids)
        super().mousePressEvent(event)

    def leaveEvent(self, event) -> None:
        self.scene_.set_hover(None)
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if not event.buttons():  # 沒按著任何鍵：只是滑過，閘浮出外框
            self.scene_.set_hover(self.op_at(event.position().toPoint()))
        if self._band_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            rect = QRect(self._band_origin, event.position().toPoint()).normalized()
            if rect.size() != QSize(0, 0):
                self._band.setGeometry(rect)
                self._band.show()
                self.ctx.selection.set(self._band_base | self.ops_in_view_rect(rect))
            return
        if (
            self._press_op is not None
            and self._press_pos is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and (event.position().toPoint() - self._press_pos).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            op_id, self._press_op = self._press_op, None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME_MOVE, str(op_id).encode())
            drag.setMimeData(mime)
            self._drag_wire = self.drop_target(self._press_pos)[1]
            try:
                drag.exec(Qt.DropAction.MoveAction)
            finally:
                self._drag_wire = None
                self._press_pos = None
                self._hide_drop_hint()
            return
        super().mouseMoveEvent(event)

    def _maybe_move_step_cursor(self, event) -> None:
        """逐步檢視開著時，在空白處單擊（沒有拖出框選）＝游標移到那一欄之後。"""
        inspector = self.ctx.services.get("step_inspector")
        if (
            inspector is None
            or not inspector.listening
            or event.button() != Qt.MouseButton.LeftButton
            or self._press_op is not None
            or self._band_origin is None
            or self._band.isVisible()
        ):
            return
        scene_x = self.mapToScene(event.position().toPoint()).x()
        inspector.go_to_column(column_at(scene_x))

    def ops_in_view_rect(self, rect: QRect) -> set[int]:
        """框選：和矩形有重疊的閘。"""
        scene_rect = self.mapToScene(rect).boundingRect()
        hit: set[int] = set()
        for op_id, items in self.scene_.op_items.items():
            if any(scene_rect.intersects(item.sceneBoundingRect()) for item in items):
                hit.add(op_id)
        return hit

    def mouseReleaseEvent(self, event) -> None:
        self._maybe_move_step_cursor(event)
        self._band_origin = None
        self._band.hide()
        self._press_op = None
        super().mouseReleaseEvent(event)

    # ── 放下 ───────────────────────────────────────────
    def _accepts(self, mime: QMimeData) -> bool:
        return mime.hasFormat(MIME_GATE) or mime.hasFormat(MIME_MOVE)

    def dragEnterEvent(self, event) -> None:
        if self._accepts(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        if not self._accepts(event.mimeData()):
            event.ignore()
            return
        column, qubit = self.drop_target(event.position().toPoint())
        issue = self._drop_issue(event.mimeData(), qubit)
        valid = issue is None
        self.scene_.show_drop_hint(column, qubit, self.tokens, valid=valid)
        if valid != self._drop_valid:
            self._drop_valid = valid
            self._warning_fade.jump(0.45 if not valid and animation_allowed(self.ctx) else 1.0)
            self._warning_fade.retarget(1.0)
        self.snap_glide.moved(
            self.scene_.drop_hint, (column, qubit), QPointF(column_x(column), wire_y(qubit))
        )
        event.acceptProposedAction()

    def _hide_drop_hint(self) -> None:
        self.snap_glide.reset()
        self.scene_.hide_drop_hint()
        self._drop_valid = None
        self._warning_fade.jump(1.0)

    def _update_drop_warning(self, value: float) -> None:
        if self.scene_.drop_hint is not None:
            self.scene_.drop_hint.setOpacity(value)

    def _drop_issue(self, mime: QMimeData, qubit: int) -> str | None:
        model = self.ctx.document.model
        if mime.hasFormat(MIME_GATE):
            gate = bytes(mime.data(MIME_GATE)).decode(errors="replace")
            if default_qubits(gate, qubit, model.num_qubits, model.spec(gate)) is None:
                return lmsg("gui.canvas.view.01")
        elif mime.hasFormat(MIME_MOVE):
            try:
                op_id = int(bytes(mime.data(MIME_MOVE)).decode())
                op = model.operations[model.index_of(op_id)]
            except (ValueError, IndexError):
                return None
            if default_qubits(op.gate, qubit, model.num_qubits, model.spec(op.gate)) is None:
                return lmsg("gui.canvas.view.02")
        return None

    def dragLeaveEvent(self, event) -> None:
        self._hide_drop_hint()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        mime = event.mimeData()
        column, qubit = self.drop_target(event.position().toPoint())
        issue = self._drop_issue(mime, qubit)
        self._hide_drop_hint()
        if issue is not None:
            QToolTip.showText(
                self.viewport().mapToGlobal(event.position().toPoint()),
                issue,
                self.viewport(),
                QRect(),
                1800,
            )
            return  # 紅框和這句說明就夠了，不再跳一個要按掉的錯誤視窗
        try:
            if mime.hasFormat(MIME_GATE):
                self.drop_gate(bytes(mime.data(MIME_GATE)).decode(), column, qubit)
            elif mime.hasFormat(MIME_MOVE):
                self.drop_move(int(bytes(mime.data(MIME_MOVE)).decode()), column, qubit)
            else:
                return
        except ValueError as exc:
            self.ctx.report_error("canvas.drop", exc)
            return
        event.acceptProposedAction()

    def drop_gate(self, gate: str, column: int, qubit: int) -> None:
        model = self.ctx.document.model
        qubits = default_qubits(gate, qubit, model.num_qubits, model.spec(gate))
        if qubits is None:
            raise ValueError(lmsg("gui.canvas.view.01"))
        index = insertion_index(model.operations, column, qubits)
        self.animator.note_add("drop")  # 拖放帶著動量：新閘落下時有一點彈跳
        edit = AddOperation(gate, qubits, index, column=column)
        self.ctx.document.execute(edit)
        if edit.created_id is not None:
            self.ctx.selection.set({edit.created_id})

    def drop_move(self, op_id: int, column: int, qubit: int) -> None:
        model = self.ctx.document.model
        op = model.operations[model.index_of(op_id)]
        # 水平拖曳只換欄。從目標端抓起也不能交換控制和目標，或把跨線的閘改成相鄰。
        origin = self._drag_wire if self._drag_wire is not None else op.qubits[0]
        qubits = (
            op.qubits
            if qubit == origin
            else default_qubits(op.gate, qubit, model.num_qubits, model.spec(op.gate))
        )
        if qubits is None:
            raise ValueError(lmsg("gui.canvas.view.02"))
        rest = [o for o in model.operations if o.id != op_id]
        self.ctx.document.execute(
            MoveOperation(op_id, qubits, insertion_index(rest, column, qubits), column=column)
        )

    # ── 右鍵選單：由命令產生 ───────────────────────────
    def contextMenuEvent(self, event) -> None:
        op_id = self.op_at(event.pos())
        if op_id is not None and op_id not in self.ctx.selection.ids:
            self.ctx.selection.set({op_id})
        menu = self.build_context_menu(op_id)
        menu.exec(event.globalPos())
        menu.deleteLater()  # 父物件是畫布：不刪的話每按一次右鍵就多留一個

    def build_context_menu(self, op_id: int | None) -> QMenu:
        """op_id 是右鍵點到的閘（點在空白處是 None）。獨立成函式，測試才不必真的彈出選單。"""
        menu = QMenu(self)
        cc = self.ctx.command_context
        if op_id is not None and self.ctx.selection.ids == {op_id}:
            self._add_assign_menu(menu, op_id)
            menu.addSeparator()
        for command_id in (
            "circuit.copy",
            "circuit.cut",
            "circuit.paste",
            "circuit.duplicate",
            "circuit.delete_selection",
            "circuit.swap_control_target",
            "gate.make_custom",
            "gate.expand_custom",
            None,
            "edit.undo",
            "edit.redo",
            None,
            "circuit.add_qubit",
            "circuit.remove_qubit",
        ):
            if command_id is None:
                menu.addSeparator()
                continue
            cmd = self.ctx.commands.get(command_id)
            if cmd is None:
                continue
            action = QAction(self.ctx.command_title(cmd), menu)
            action.setEnabled(self.ctx.commands.is_enabled(command_id, cc))
            action.triggered.connect(lambda _c=False, cid=command_id: self.ctx.run_command(cid))
            menu.addAction(action)
        return menu

    def _add_assign_menu(self, menu: QMenu, op_id: int) -> None:
        """右鍵 →「指定量子位元」：每個位置（控制、目標…）一個子選單，列出所有的線。
        目前接的那條打勾；已被同一個閘的其他位置用掉的灰掉。只有一個位置時直接列出所有的線。"""
        model = self.ctx.document.model
        op = model.operations[model.index_of(op_id)]
        slots = qubit_slots(model, op)
        top = menu.addMenu(self.ctx.tr("assign.menu"))
        top.setObjectName("AssignQubitsMenu")
        for slot in slots:
            if len(slots) == 1:
                target = top
            else:
                role = self.ctx.tr(slot.title_key, n=slot.number)
                label = self.ctx.tr(
                    "assign.menu.slot", role=role, qubit=model.qubit_label(slot.qubit)
                )
                target = top.addMenu(label)
                target.setObjectName(f"AssignSlotMenu{slot.index}")
            for qubit, selectable in available_qubits(model, op, slot):
                action = QAction(model.qubit_label(qubit), target)
                action.setCheckable(True)
                action.setChecked(qubit == slot.qubit)
                if not selectable:
                    action.setEnabled(False)
                    action.setToolTip(self.ctx.tr("assign.taken"))
                action.triggered.connect(
                    lambda _c=False, i=slot.index, q=qubit: self.assign_qubit(op_id, i, q)
                )
                target.addAction(action)

    def assign_qubit(self, op_id: int, slot: int, qubit: int) -> None:
        """把閘的第 slot 個位置改接到 qubit；沒變就不做。"""
        model = self.ctx.document.model
        op = model.operations[model.index_of(op_id)]
        if op.qubits[slot] == qubit:
            return
        try:
            self.ctx.document.execute(AssignQubits(op_id, {slot: qubit}))
        except ValueError as exc:
            self.ctx.report_error("canvas.assign_qubit", exc)

    # ── 提示：名稱、位元、矩陣 ─────────────────────────
    def viewportEvent(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            help_event: QHelpEvent = event  # type: ignore[assignment]
            op_id = self.op_at(help_event.pos())
            if op_id is not None:
                QToolTip.showText(help_event.globalPos(), self.tooltip_for(op_id), self)
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    def tooltip_for(self, op_id: int) -> str:
        model = self.ctx.document.model
        op = model.operations[model.index_of(op_id)]
        spec = model.spec(op.gate)
        lines = [spec.label if is_custom(op.gate) else self.ctx.gate_name(op.gate)]
        if hint := self.ctx.gate_hint(op.gate):
            lines.append(hint)
        n_controls = spec.control_count(len(op.qubits)) if spec is not None else 0
        names = [model.qubit_label(q) for q in op.qubits]  # 和畫布左邊的標籤同一個寫法
        if n_controls:
            controls = ", ".join(names[:n_controls])
            targets = ", ".join(names[n_controls:])
            lines.append(self.ctx.tr("canvas.control", q=controls))
            lines.append(self.ctx.tr("canvas.target", q=targets))
        else:
            lines.append(self.ctx.tr("canvas.qubits", qubits=", ".join(names)))
        if op.gate == "measure":
            lines.append(self.ctx.tr("canvas.classical", bit=model.clbit_label(op.clbits[0])))
        if op.condition is not None:
            bit, value = op.condition
            lines.append(self.ctx.tr("canvas.cond", bit=model.clbit_label(bit), value=value))
        if op.params:
            try:
                values = model.param_values(op)
                shown = ", ".join(f"{t} = {v:.4g}" for t, v in zip(op.params, values, strict=True))
            except ValueError as exc:
                shown = lmsg("gui.canvas.view.03", params=", ".join(op.params), exc=exc)
            lines.append(self.ctx.tr("canvas.params", params=shown))
        if self.ctx.qiskit_ready:
            if not self.ctx.show_gate_matrices():
                if can_show_matrix(model, op):
                    lines.append(self.ctx.tr("inspector.matrix_hint"))
            elif (matrix := operation_matrix(model, op)) is not None:
                lines.append(
                    self.ctx.tr("canvas.matrix_order" if len(matrix) == 4 else "canvas.matrix")
                )
                for row in matrix:
                    lines.append("  " + "  ".join(_fmt(c) for c in row))
        return "\n".join(lines)


def _fmt(c: complex) -> str:
    re, im = round(float(c.real), 3) + 0.0, round(float(c.imag), 3) + 0.0
    if im == 0:
        return f"{re:+.3f}"
    if re == 0:
        return f"{im:+.3f}i"
    return f"{re:+.3f}{im:+.3f}i"
