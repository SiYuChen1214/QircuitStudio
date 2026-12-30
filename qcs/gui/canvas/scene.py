"""電路畫布的場景：把 CircuitModel 畫成圖。顏色、圓角全部讀設計權杖。

畫布與「匯出電路圖（本程式樣式）」共用這份程式：匯出時換成紙本權杖，建立一個獨立的場景再輸出。
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Container, Mapping
from typing import Any

import shiboken6
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPaintEngine,
    QPainter,
    QPainterPath,
    QPen,
    QTransform,
)
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
)

from qcs.core.expr import pretty
from qcs.core.model import CircuitModel, Operation
from qcs.core.model.layout import compute_columns
from qcs.gui.corners import device_width

# 版面尺寸（標準密度）。ROW_H、COL_W、TILE 會依外觀設定的「密度」縮放（見 apply_density），
# 所以讀取時一律在函式裡查模組變數，不要在別處複製這幾個值
BASE_ROW_H = 56  # 量子線的間距
BASE_COL_W = 64  # 欄寬
BASE_TILE = 40  # 單位元閘方塊大小
# 畫布的密度縮放比外觀的間距溫和：閘裡的文字大小不跟著變，方塊縮太小字會放不下
CANVAS_DENSITY = {"compact": 0.85, "standard": 1.0, "comfortable": 1.15}
ROW_H = BASE_ROW_H
COL_W = BASE_COL_W
LEFT = 78  # 左邊留給 q[i] 標籤；名稱更長時，場景再往左延伸（見 populate）
WIRE_LEAD = 8  # 量子線從第一欄往左多畫的長度
LABEL_LEFT = 10  # 量子位元的名稱離畫布左緣的距離
LABEL_GAP = 8  # 名稱和量子線之間至少留的空隙
TOP = 32
TILE = BASE_TILE
HOVER_ALPHA = 170  # 滑鼠移到閘上時外框的不透明度（0～255）
HOVER_GAP = 2  # 滑過外框和閘之間的間隙（px）
HOVER_WIDTH = 1.5  # 滑過外框的線寬
TARGET_R = 15  # ⊕ 目標的半徑
TARGET_PEN = 3  # ⊕ 目標的線寬（連接線、SWAP 的 × 也是）
DOT_R = 6  # 控制點的半徑
CROSS_R = 9  # SWAP 的 × 半邊長
MIN_COLS = 8  # 空電路也畫出這麼多欄寬的線，才看得出「可以放在哪」
MIN_TEXT = 12  # 閘上的字再小也有這麼大（px）
TILE_PAD = 2  # 方塊裡的字離左右邊緣至少這麼遠
SUB_DROP = 4  # 參數小字的上緣在量子線下面多少
SUB_MIN_SQUEEZE = 0.6  # 參數小字放不下時最多橫向壓到這個比例，再放不下才截斷

OP_ID = 0  # QGraphicsItem.data 的鍵：這個圖形屬於哪個閘
ROLE = 1  # QGraphicsItem.data 的鍵：和「選取」有關的圖形（tile／frame／barrier），只改選取時用
FRAME_Z = 1.99  # 多位元閘的選取框：比其他圖形（2）低一點，之後才加上的框也不會蓋住條件標籤


def apply_density(density: str) -> bool:
    """依外觀設定的密度改畫布的量子線間距、欄寬、閘方塊大小。回傳尺寸有沒有改變。"""
    global ROW_H, COL_W, TILE
    factor = CANVAS_DENSITY.get(density, 1.0)
    new = (round(BASE_ROW_H * factor), round(BASE_COL_W * factor), round(BASE_TILE * factor))
    changed = new != (ROW_H, COL_W, TILE)
    ROW_H, COL_W, TILE = new
    return changed


def short_params(params: tuple[str, ...], variables: Container[str]) -> str:
    """方塊裡的參數小字：pi 換成 π，太長就截斷（完整內容在提示與屬性面板）。"""
    text = ",".join(pretty(p, variables) for p in params)
    return text if len(text) <= 6 else text[:5] + "…"


def wire_y(qubit: int) -> float:
    return TOP + qubit * ROW_H + ROW_H / 2


def column_x(column: int) -> float:
    return LEFT + column * COL_W + COL_W / 2


def qubit_at(y: float, num_qubits: int) -> int:
    return min(max(int((y - TOP) // ROW_H), 0), num_qubits - 1)


def column_at(x: float) -> int:
    return max(int((x - LEFT) // COL_W), 0)


def _font_that_fits(family: str, size: int, chars: int, height: float) -> QFont:
    """不超過 size 的最大字級：chars 個字放得進方塊的寬度，也不比 height 高。

    字跟著介面字級變大，方塊和行距卻只跟著密度變。不限制的話，字級 17 的角度會凸出方塊，
    「-3π/4」也只剩「-3…」，看不出是幾度。"""
    font = QFont(family)
    font.setWeight(QFont.Weight.Medium)
    for pixels in range(max(size, MIN_TEXT), MIN_TEXT - 1, -1):
        font.setPixelSize(pixels)
        metrics = QFontMetricsF(font)
        if metrics.horizontalAdvance("0" * chars) <= TILE - 2 * TILE_PAD and (
            metrics.height() <= height
        ):
            break
    return font


def _to_pixels(painter: QPainter, center: QPointF) -> float:
    """把閘的中心移到實際像素上，讓直線的兩緣剛好落在像素邊界；回傳這個縮放下的線寬。

    中心在整數座標、線寬 3 px 的線，兩緣落在像素的正中間，左右就各多一欄半透明的顏色，100% 縮放時
    看起來糊。同一個閘的連接線、控制點、⊕ 用同樣的算法，位移一樣（不到一個像素），線才會對準圓心。
    SVG、PDF 沒有像素，照原樣畫。"""
    to_device = painter.deviceTransform()
    scale = to_device.m11()
    if scale <= 0 or painter.paintEngine().type() != QPaintEngine.Type.Raster:
        return TARGET_PEN
    width = device_width(TARGET_PEN, scale)
    at = to_device.map(center)
    half = width * scale / 2
    x, y = (math.floor(v - half + 0.5 + 1e-6) + half for v in (at.x(), at.y()))
    painter.translate((x - at.x()) / scale, (y - at.y()) / scale)
    return width


class _Connector(QGraphicsLineItem):
    """多位元閘的連接線。"""

    def paint(self, painter: QPainter, option, widget=None) -> None:
        line, pen = self.line(), self.pen()
        pen.setWidthF(_to_pixels(painter, line.p1()))
        painter.setPen(pen)
        painter.drawLine(line)


class _Dot(QGraphicsEllipseItem):
    """控制點。"""

    def paint(self, painter: QPainter, option, widget=None) -> None:
        _to_pixels(painter, self.rect().center())
        super().paint(painter, option, widget)


class _Mark(QGraphicsPathItem):
    """⊕ 與 ×。"""

    def paint(self, painter: QPainter, option, widget=None) -> None:
        path, pen = self.path(), self.pen()
        pen.setWidthF(_to_pixels(painter, path.boundingRect().center()))
        painter.setPen(pen)
        painter.setBrush(self.brush())
        painter.drawPath(path)


class _Halo(QGraphicsPathItem):
    """控制點、⊕、× 的滑過外框：跟著它圈住的圖形移，四周的間隙才會一樣寬。"""

    def paint(self, painter: QPainter, option, widget=None) -> None:
        _to_pixels(painter, self.path().boundingRect().center())
        super().paint(painter, option, widget)


class CircuitScene(QGraphicsScene):
    def __init__(self) -> None:
        super().__init__()
        self.drop_hint: QGraphicsRectItem | None = None
        self._wires: list[QGraphicsLineItem] = []
        self._base_wire_right = 0.0
        self._base_width = 0.0
        self.op_items: dict[int, list[QGraphicsItem]] = {}
        self._ops: dict[int, tuple[Operation, int]] = {}  # 閘 → （閘, 欄）：只改選取時重畫框用
        self._tokens: Mapping[str, Any] | None = None
        self._selected: set[int] = set()
        self._step_marker: QGraphicsLineItem | None = None
        self._step_extras: list[QGraphicsLineItem] = []  # 逐步播放時亮起的量子線
        self._hover: int | None = None
        self._hover_items: list[QGraphicsItem] = []

    # ── 畫 ─────────────────────────────────────────────
    def populate(
        self,
        model: CircuitModel,
        tokens: Mapping[str, Any],
        selected: set[int],
        *,
        label_prefix: str = "q",
    ) -> None:
        apply_density(str(tokens.get("density", "standard")))
        self._hover: int | None = None
        self._hover_items: list[QGraphicsItem] = []  # clear() 會一起刪掉
        self._wires = []  # clear() 會刪掉舊的線；視窗大小事件可能在中間進來，不能還拿著已刪掉的線
        self._step_marker = None  # clear() 期間可能重入逐步檢視的更新，先斷開舊圖形參照
        self._step_extras = []
        self.clear()
        self._badge_rects: list[QRectF] = []  # 條件標籤已占的位置（相鄰的標籤才不會疊在一起）
        self.drop_hint = None
        self.op_items = {}
        self._wires: list[QGraphicsLineItem] = []  # 量子線：視窗變寬時要跟著延伸
        self._base_wire_right = 0.0
        self._ops = {}
        self._tokens = tokens
        self._selected = set(selected)
        self._spec_of = model.spec  # 自訂閘的規格要查這份電路的定義
        self._model = model  # 暫存器名稱
        self.setBackgroundBrush(QBrush(QColor(tokens["color.card"])))
        columns = compute_columns(model.operations)
        ncols = max(max(columns, default=-1) + 1, MIN_COLS)
        width = LEFT + ncols * COL_W + COL_W
        height = TOP * 2 + model.num_qubits * ROW_H
        self._line_scale = (
            max(0.3, float(tokens["export.line_width"]) / 1.3)
            if "export.line_width" in tokens
            else 1.0
        )
        font_key = str(tokens.get("export.font_family", ""))
        if font_key == "serif":
            circuit_font = "DejaVu Serif"
        elif font_key == "sans":
            circuit_font = str(tokens.get("font.sans", "DejaVu Sans"))
        elif font_key == "mono":
            circuit_font = str(tokens.get("font.mono", "DejaVu Sans Mono"))
        else:
            circuit_font = str(tokens["font.mono"])
        base_size = (
            max(8, round(float(tokens["export.font_size"]) * 1.35))
            if "export.font_size" in tokens
            else int(tokens["font.size.base"])
        )
        label_font = QFont(circuit_font)
        label_font.setPixelSize(base_size)
        label_font.setWeight(QFont.Weight.Medium)
        labels = [
            model.qubit_label(q) if label_prefix == "q" else f"{label_prefix}[{q}]"
            for q in range(model.num_qubits)
        ]
        # 名稱（例如 ancilla[0]）比左邊留的空間寬時，往左延伸，場景的左緣變成負的；
        # 閘與欄的座標不變。取整數，場景才不會停在半個像素上，讓整張圖變糊
        metrics = QFontMetricsF(label_font)
        widest = max((metrics.horizontalAdvance(text) for text in labels), default=0.0)
        label_x = min(LABEL_LEFT, math.floor(LEFT - WIRE_LEAD - LABEL_GAP - widest))
        left = label_x - LABEL_LEFT
        self.setSceneRect(QRectF(left, 0, width - left, height))
        # 名稱以三個字（ECR、iSW）為準。小字以「-3π/4」為準，高度要放得進方塊的下半部，
        # 也要放得進兩排方塊之間的空隙（條件標籤在那裡）
        self._name_font = _font_that_fits(circuit_font, base_size + 1, 3, TILE)
        self._small_font = _font_that_fits(
            circuit_font, base_size - 2, 5, min(TILE / 2 - SUB_DROP, ROW_H - TILE)
        )

        wire_pen = QPen(QColor(tokens["color.border-strong"]), 1.5 * self._line_scale)
        self._base_wire_right = width - COL_W / 2
        self._base_width = width - left
        for q, text in enumerate(labels):
            line = self.addLine(LEFT - WIRE_LEAD, wire_y(q), width - COL_W / 2, wire_y(q), wire_pen)
            self._wires.append(line)
            line.setZValue(0)
            label = QGraphicsSimpleTextItem(text)
            label.setFont(label_font)
            label.setBrush(QBrush(QColor(tokens["color.text-muted"])))
            label.setPos(label_x, wire_y(q) - label.boundingRect().height() / 2)
            self.addItem(label)

        for op, col in zip(model.operations, columns, strict=True):
            items = self._draw_operation(op, col, tokens, op.id in selected)
            for item in items:
                item.setData(OP_ID, op.id)
                item.setZValue(FRAME_Z if item.data(ROLE) == "frame" else 2)
            self.op_items[op.id] = items
            self._ops[op.id] = (op, col)

    def fit_width(self, view_width: float) -> None:
        """Keep the logical scroll range at least as wide as the viewport."""
        if not self._wires:
            return
        rect = self.sceneRect()
        width = max(self._base_width, view_width)
        if rect.width() != width:
            self.setSceneRect(QRectF(rect.left(), 0, width, rect.height()))

    def set_visible_wire_end(self, right: float) -> None:
        """Adjust just the live wire strokes, never the gates or scroll range."""
        right = max(LEFT - WIRE_LEAD, right)
        for line in self._wires:
            if not shiboken6.isValid(line):
                continue
            pen = line.pen()
            if pen.capStyle() != Qt.PenCapStyle.FlatCap:
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                line.setPen(pen)
            segment = line.line()
            if segment.x2() != right:
                segment.setP2(QPointF(right, segment.y2()))
                line.setLine(segment)
        self._fit_step_glow()

    # ── 逐步檢視的游標標線 ──────────────────────────────
    def show_step_marker(
        self, column: int | None, tokens: Mapping[str, Any], partial: bool = False
    ) -> None:
        """在「執行完第 column 欄」的位置畫一條虛線（column=-1 是最左邊，None 是拿掉）。

        這條線只是游標：不屬於任何閘（沒有 OP_ID），所以不會被選取、拖曳或框選到。"""
        self._clear_step_glow()
        # 舊版重建期間可能遺留已失去參照的游標。z=3 只給步驟標記使用；
        # 每次更新時掃掉孤兒圖形，避免逐步播放留下數條跨越整個電路的虛線。
        for item in self.items():
            if (
                isinstance(item, QGraphicsLineItem)
                and item.zValue() == 3
                and item.data(OP_ID) is None
                and (column is None or item is not self._step_marker)
            ):
                self.removeItem(item)
        if column is None:
            marker, self._step_marker = self._step_marker, None
            if marker is not None and shiboken6.isValid(marker) and marker.scene() is self:
                self.removeItem(marker)
            return
        # 整欄做完：標在右邊界；只做了一部分：標在欄中心，用點線區分。
        x = column_x(column) if partial else LEFT + (column + 1) * COL_W
        style = Qt.PenStyle.DotLine if partial else Qt.PenStyle.DashLine
        pen = QPen(QColor(tokens["color.accent"]), 2, style)
        top, bottom = TOP / 2, self.sceneRect().height() - TOP / 2
        marker = self._step_marker
        if marker is None or not shiboken6.isValid(marker) or marker.scene() is not self:
            marker = self.addLine(x, top, x, bottom, pen)
            marker.setZValue(3)
            self._step_marker = marker
        else:
            marker.setPen(pen)
            marker.setLine(x, top, x, bottom)
        self._show_step_glow(x, tokens)

    def _clear_step_glow(self) -> None:
        old_extras, self._step_extras = self._step_extras, []
        for item in old_extras:
            with contextlib.suppress(RuntimeError):  # 已經隨重畫被刪掉了
                if shiboken6.isValid(item) and item.scene() is self:
                    self.removeItem(item)

    def _show_step_glow(self, marker_x: float, tokens: Mapping[str, Any]) -> None:
        """以量子線的亮色表示已執行區間，避免大片底色遮住閘與控制線。"""
        accent = QColor(tokens["color.accent"])
        wire_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 150), 2.4)
        wire_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        for q in range(len(self._wires)):
            y = wire_y(q)
            lit = self.addLine(LEFT, y, marker_x, y, wire_pen)
            lit.setZValue(0.9)
            self._step_extras.append(lit)
        self._fit_step_glow()

    def _fit_step_glow(self) -> None:
        """亮線也要留出右側空隙；捲回來時，以真正的游標位置恢復長度和圓頭。"""
        marker = self._step_marker
        if not self._step_extras or marker is None or not self._wires:
            return
        if not shiboken6.isValid(marker) or not shiboken6.isValid(self._wires[0]):
            return
        right = self._wires[0].line().x2()
        marker_x = marker.line().x1()
        end = max(LEFT, min(marker_x, right))
        for glow in self._step_extras:
            if not shiboken6.isValid(glow):
                continue
            glow.setVisible(right > LEFT)
            segment = glow.line()
            if segment.x2() != end:
                segment.setP2(QPointF(end, segment.y2()))
                glow.setLine(segment)
            pen = glow.pen()
            # 圓頭會超出端點半個線寬，靠近邊緣時也要切齊。
            cap = (
                Qt.PenCapStyle.RoundCap
                if marker_x + pen.widthF() / 2 <= right
                else Qt.PenCapStyle.FlatCap
            )
            if pen.capStyle() != cap:
                pen.setCapStyle(cap)
                glow.setPen(pen)

    # ── 只改選取：不重建整個場景 ─────────────────────────
    def set_selection(self, selected: set[int]) -> None:
        """只有選取改變時用：只調整受影響的閘的外框，不重建整個場景。

        實測整個重建：20 位元／300 閘約 65 ms（點一下閘、放一個閘之後的自動選取都會觸發）。
        結果和用 populate 重建的畫面逐像素相同（tests/gui/test_canvas_selection.py）。"""
        selected = set(selected)
        for op_id in (self._selected ^ selected) & set(self.op_items):
            self._apply_selected(op_id, op_id in selected)
        self._selected = selected
        if self._hover is not None and self._hover in selected:  # 點下去就成了選取框，滑過框收掉
            self._clear_hover_items()

    def set_hover(self, op_id: int | None) -> None:
        """滑鼠移到某個閘上：閘的每個部分（方塊、⊕ 目標、控制點、SWAP 的 ×）外面隔 2 px 浮出一圈文字色細框。

        用文字色而不是焦點色：焦點色是選取的粗框，兩者同色時分不出「滑過」和「選了」；
        留 2 px 間隙才不會和閘本身的填色黏成一塊。已選取的閘本來就有粗框，不再加。
        外圈是另外加的圖形、不帶 OP_ID，所以不會被點選、拖曳或框選到。"""
        old = getattr(self, "_hover", None)
        if op_id == old:
            return
        self._hover = op_id
        self._clear_hover_items()
        if op_id is None or op_id not in self.op_items or op_id in self._selected:
            return
        color = QColor(self._tokens["color.text"])
        color.setAlpha(HOVER_ALPHA)
        pen = QPen(color, HOVER_WIDTH)
        for item in self.op_items[op_id]:
            role = item.data(ROLE)
            if role not in ("tile", "target", "dot", "cross"):
                continue
            # 閘的外緣 + 間隙 + 半個線寬：細框的內緣剛好離閘 HOVER_GAP
            grow = HOVER_GAP + HOVER_WIDTH / 2
            if role != "tile":  # 圓形的部分：圈出一個同心圓
                outer = {
                    "target": TARGET_R + TARGET_PEN / 2,  # ⊕ 的圓圈有 3 px 粗，外緣多半個線寬
                    "dot": DOT_R,
                    "cross": CROSS_R * math.sqrt(2) + TARGET_PEN / 2,  # × 的端點在對角線上
                }[role]
                center, r = item.boundingRect().center(), outer + grow
                path = QPainterPath()
                path.addEllipse(center, r, r)
                ring = _Halo(path)
            else:
                radius = float(self._tokens["radius.md"]) + grow
                path = QPainterPath()
                path.addRoundedRect(
                    item.path().boundingRect().adjusted(-grow, -grow, grow, grow), radius, radius
                )
                ring = QGraphicsPathItem(path)
            ring.setPen(pen)
            ring.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            ring.setData(ROLE, "hover")
            ring.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            ring.setZValue(2.5)
            self.addItem(ring)
            self._hover_items.append(ring)

    def _clear_hover_items(self) -> None:
        old, self._hover_items = self._hover_items, []
        for item in old:
            with contextlib.suppress(RuntimeError):  # 已經隨重畫被刪掉了
                if shiboken6.isValid(item) and item.scene() is self:
                    self.removeItem(item)

    def _apply_selected(self, op_id: int, on: bool) -> None:
        tokens = self._tokens
        op, col = self._ops[op_id]
        focus = QColor(tokens["color.focus-ring"])
        items = self.op_items[op_id]
        for item in list(items):
            role = item.data(ROLE)
            if role == "tile":
                item.setPen(QPen(focus, 3) if on else QPen(Qt.PenStyle.NoPen))
            elif role == "barrier":
                base = QColor(item.data(ROLE + 1))
                item.setPen(QPen(focus if on else base, 2 if on else 1.5, Qt.PenStyle.DashLine))
            elif role == "frame" and not on:
                self.removeItem(item)
                items.remove(item)
        if on and op.gate != "barrier" and len(op.qubits) > 1:
            frame = self._selection_frame(column_x(col), op.qubits, tokens)
            frame.setData(OP_ID, op_id)
            frame.setZValue(FRAME_Z)
            items.append(frame)

    def _selection_frame(self, x: float, qubits, tokens: Mapping[str, Any]) -> QGraphicsRectItem:
        """多位元閘的選取框：包住整個閘。"""
        top, bottom = min(qubits), max(qubits)
        frame = QGraphicsRectItem(
            x - TILE / 2 - 4,
            wire_y(top) - TILE / 2 - 4,
            TILE + 8,
            wire_y(bottom) - wire_y(top) + TILE + 8,
        )
        frame.setPen(QPen(QColor(tokens["color.focus-ring"]), 2, Qt.PenStyle.DashLine))
        frame.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        frame.setData(ROLE, "frame")
        self.addItem(frame)
        return frame

    def _draw_operation(
        self,
        op: Operation,
        col: int,
        tokens: Mapping[str, Any],
        selected: bool,
    ) -> list[QGraphicsItem]:
        spec = self._spec_of(op.gate)
        category = spec.category if spec else "custom"
        fill = QColor(tokens[f"gate.{category}"])
        on = QColor(tokens[f"gate.{category}.on"])
        x = column_x(col)
        ring = QPen(QColor(tokens["color.focus-ring"]), 3) if selected else QPen(Qt.PenStyle.NoPen)
        qubits = op.qubits
        controls = spec.control_count(len(qubits)) if spec else 0
        style = spec.style if spec else "tile"
        text = (spec.tile_label or spec.label) if spec else op.gate
        sub = short_params(op.params, self._model.variables) if op.params else ""
        if op.gate == "measure":
            sub = f"→{self._model.clbit_label(op.clbits[0])}"  # 寫進哪個古典位元
        items: list[QGraphicsItem] = []

        if op.gate == "barrier":  # 隔板：一條虛線帶，涵蓋它所在的各條線
            items.append(self._barrier(x, qubits, fill, selected, tokens))
            self._condition_badge(items, op, x, tokens)
            return items

        if len(qubits) > 1:  # 連接線畫在最底下，被方塊蓋住
            top, bottom = min(qubits), max(qubits)
            connector = _Connector(x, wire_y(top), x, wire_y(bottom))
            connector.setPen(QPen(fill, TARGET_PEN * self._line_scale))
            self.addItem(connector)
            items.append(connector)
            if selected:  # 選取框：包住整個閘
                items.append(self._selection_frame(x, qubits, tokens))

        for q in qubits[:controls]:
            items.append(self._dot(x, wire_y(q), fill))
        for q in qubits[controls:]:
            y = wire_y(q)
            if style == "x":
                items.append(self._plus_target(x, y, fill, tokens))
            elif style == "dot":
                items.append(self._dot(x, y, fill))
            elif style == "swap":
                items.append(self._cross(x, y, fill))
            else:
                items.extend(self._tile(text, sub, x, y, fill, on, ring, tokens))
        self._condition_badge(items, op, x, tokens)
        return items

    def _barrier(
        self,
        x: float,
        qubits: tuple[int, ...],
        color: QColor,
        selected: bool,
        tokens: Mapping[str, Any],
    ) -> QGraphicsRectItem:
        top = wire_y(min(qubits)) - TILE / 2
        bottom = wire_y(max(qubits)) + TILE / 2
        band = QGraphicsRectItem(x - 7, top, 14, bottom - top)
        fill = QColor(color)
        fill.setAlpha(70)
        band.setBrush(QBrush(fill))
        pen_color = QColor(tokens["color.focus-ring"]) if selected else color
        band.setPen(
            QPen(pen_color, (2 if selected else 1.5) * self._line_scale, Qt.PenStyle.DashLine)
        )
        band.setData(ROLE, "barrier")
        band.setData(ROLE + 1, QColor(color).name(QColor.NameFormat.HexArgb))  # 沒選取時的框色
        self.addItem(band)
        return band

    def _condition_badge(
        self, items: list[QGraphicsItem], op: Operation, x: float, tokens: Mapping[str, Any]
    ) -> None:
        """有條件的閘：在最上面那條線的上方標出「if c0=1」。"""
        if op.condition is None:
            return
        bit, value = op.condition
        badge = QGraphicsSimpleTextItem(f"if {self._model.clbit_label(bit)}={value}")
        badge.setFont(self._small_font)
        badge.setBrush(QBrush(QColor(tokens["color.accent-text"])))  # 有通過對比度檢查的主色文字
        box = badge.boundingRect()
        left = x - box.width() / 2  # 水平置中在閘的正上方，和閘本體對齊
        top = wire_y(min(op.qubits)) - TILE / 2 - box.height() - 1
        # 相鄰的條件閘標籤如果會碰在一起，就往上錯開一層（最多三層）
        for _level in range(3):
            rect = QRectF(left, top, box.width(), box.height()).adjusted(-3, 0, 3, 0)
            if not any(rect.intersects(other) for other in self._badge_rects):
                break
            top -= box.height() + 1
        self._badge_rects.append(QRectF(left, top, box.width(), box.height()).adjusted(-3, 0, 3, 0))
        badge.setPos(left, top)
        self.addItem(badge)
        items.append(badge)

    def _tile(
        self,
        text: str,
        sub: str,
        x: float,
        y: float,
        fill: QColor,
        on: QColor,
        ring: QPen,
        tokens: Mapping[str, Any],
    ) -> list[QGraphicsItem]:
        radius = float(tokens["radius.md"])
        path = QPainterPath()
        path.addRoundedRect(QRectF(x - TILE / 2, y - TILE / 2, TILE, TILE), radius, radius)
        tile = QGraphicsPathItem(path)
        tile.setBrush(QBrush(fill))
        tile.setPen(ring)
        tile.setData(ROLE, "tile")
        self.addItem(tile)
        items: list[QGraphicsItem] = [tile]
        if sub:  # 有參數（或測量的古典位元）：文字上移，下面用小字顯示
            items.append(self._tile_text(text, x, y - 6, on))
            # 依實際像素寬度省略（等寬字型 6 個字也會超出 40 px 的方塊；實測 -theta 凸出方塊）
            # 只差一點就放得下時（寬字型、「緊湊」密度）把字壓窄，不要把分母截掉變成「-3π…」
            advance = QFontMetricsF(self._small_font).horizontalAdvance(sub)
            squeeze = min(1.0, (TILE - 2 * TILE_PAD) / advance)
            # 本來就縮寫過的（含「…」）照舊依寬度省略，壓窄只用在完整的算式上
            fits = squeeze >= SUB_MIN_SQUEEZE and "…" not in sub
            small = QGraphicsSimpleTextItem(sub if fits else self._elided(sub))
            small.setFont(self._small_font)
            small.setBrush(QBrush(on))
            box = small.boundingRect()
            if fits and squeeze < 1.0:
                small.setTransform(QTransform.fromScale(squeeze, 1.0))
            width = box.width() * (squeeze if fits else 1.0)
            # 「緊湊」的方塊矮，照原本的位置放，字的下緣會凸出去
            small.setPos(x - width / 2, y + min(SUB_DROP, TILE / 2 - box.height()))
            self.addItem(small)
            items.append(small)
        else:
            items.append(self._tile_text(text, x, y, on))
        return items

    # ── 小元件 ─────────────────────────────────────────
    def _elided(self, text: str) -> str:
        """小字放得進方塊寬度的部分，放不下就在後面加「…」（完整內容在提示裡）。"""
        return QFontMetricsF(self._small_font).elidedText(
            text, Qt.TextElideMode.ElideRight, TILE - 2 * TILE_PAD
        )

    def _tile_text(self, text: str, x: float, y: float, color: QColor) -> QGraphicsSimpleTextItem:
        font = self._name_font
        if QFontMetricsF(font).horizontalAdvance(text) > TILE - 2 * TILE_PAD:
            font, text = self._small_font, self._elided(text)  # 自訂閘的名稱最長 32 個字
        item = QGraphicsSimpleTextItem(text)
        item.setFont(font)
        item.setBrush(QBrush(color))
        box = item.boundingRect()
        item.setPos(x - box.width() / 2, y - box.height() / 2)
        self.addItem(item)
        return item

    def _dot(self, x: float, y: float, color: QColor) -> QGraphicsEllipseItem:
        dot = _Dot(x - DOT_R, y - DOT_R, 2 * DOT_R, 2 * DOT_R)
        dot.setBrush(QBrush(color))
        dot.setPen(QPen(Qt.PenStyle.NoPen))
        dot.setData(ROLE, "dot")  # 滑過外框要找得到它
        self.addItem(dot)
        return dot

    def _plus_target(
        self, x: float, y: float, color: QColor, tokens: Mapping[str, Any]
    ) -> QGraphicsPathItem:
        r = TARGET_R
        path = QPainterPath()
        path.addEllipse(QPointF(x, y), r, r)
        path.moveTo(x - r, y)
        path.lineTo(x + r, y)
        path.moveTo(x, y - r)
        path.lineTo(x, y + r)
        item = _Mark(path)
        item.setPen(QPen(color, TARGET_PEN * self._line_scale))
        item.setBrush(QBrush(QColor(tokens["color.card"])))
        item.setData(ROLE, "target")  # 滑過外框要找得到它
        self.addItem(item)
        return item

    def _cross(self, x: float, y: float, color: QColor) -> QGraphicsPathItem:
        r = CROSS_R
        path = QPainterPath()
        path.moveTo(x - r, y - r)
        path.lineTo(x + r, y + r)
        path.moveTo(x - r, y + r)
        path.lineTo(x + r, y - r)
        item = _Mark(path)
        item.setPen(QPen(color, TARGET_PEN * self._line_scale))
        item.setData(ROLE, "cross")  # 滑過外框要找得到它
        self.addItem(item)
        return item

    # ── 放置提示 ───────────────────────────────────────
    def show_drop_hint(
        self, column: int, qubit: int, tokens: Mapping[str, Any], *, valid: bool = True
    ) -> None:
        if self.drop_hint is None:
            self.drop_hint = QGraphicsRectItem()
            self.drop_hint.setZValue(1)
            self.addItem(self.drop_hint)
        color = QColor(tokens["color.accent" if valid else "color.error"])
        color.setAlpha(60)
        self.drop_hint.setBrush(QBrush(color))
        self.drop_hint.setPen(
            QPen(
                QColor(tokens["color.accent" if valid else "color.error"]), 2, Qt.PenStyle.DashLine
            )
        )
        self.drop_hint.setRect(
            column_x(column) - TILE / 2 - 4, wire_y(qubit) - TILE / 2 - 4, TILE + 8, TILE + 8
        )

    def hide_drop_hint(self) -> None:
        if self.drop_hint is not None:
            self.removeItem(self.drop_hint)
            self.drop_hint = None
