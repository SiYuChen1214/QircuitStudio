"""電路畫布的放置動畫：新閘落下、被擠開的閘滑過去、從閘清單「飛」到落點。

畫布每次電路變動都會整個清掉重畫（CircuitScene.populate），所以動作是在重畫之後補上的：
重畫前先記下每個閘「畫面上現在的位置」（含還沒跑完的動畫），重畫後比對：
  - 位置變了的閘（被擠開、被移動、復原）：從舊位置用彈簧滑到新位置（FLIP 技巧）；
  - 全新的閘：從略小、透明浮現。拖放放開的是帶著動量的手勢，所以有一點點彈跳（阻尼比 0.8）；
    點擊沒有動量，用不過衝的臨界阻尼；
  - 點擊閘清單加閘：閘從按下的那顆按鈕飛到它在電路上的位置（動作連到來源）。

照 apple-design：彈簧、可被打斷（連按時位置與速度都接著走）、X 與 Y 各一根彈簧、
「減少動態」只剩淡入、「關」直接顯示。電路很大時（要滑的閘太多）只做落下，不做滑動。
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsItem, QWidget

from qcs.app.spring import Spring1D
from qcs.gui import motion
from qcs.gui.canvas.scene import column_x, wire_y
from qcs.gui.motion import Profile, Ticker

MAX_POPS = 6  # 一次新增超過這麼多個（開檔、套範本）就不逐個浮現
MAX_SLIDES = 80  # 要滑動的閘超過這麼多（大電路）就不做滑動，免得每一幀移動上百個圖形
POP_FROM = 0.5  # 新閘從一半大小長到 1
DROP_DAMPING = 0.8  # 拖放帶著動量：一點點彈跳
PENDING_TTL = 1.0  # 「這次是拖放／點擊」的標記幾秒內有效（加閘失敗時不會留到之後的重畫）
PAD = 4.0
# 飛行的響應時間（秒，約等於走完 99% 的時間）：近的短、遠的長一點，看起來才是差不多的速度
FLIGHT_NEAR, FLIGHT_FAR = 0.30, 0.45
FLIGHT_SPAN = 900.0  # 這麼遠（像素）以上就用最長的時間


def flight_response(distance: float) -> float:
    return FLIGHT_NEAR + (FLIGHT_FAR - FLIGHT_NEAR) * min(1.0, distance / FLIGHT_SPAN)


def position(op, col: int) -> tuple[float, float]:
    """閘的中心（場景座標）：欄決定 X，所在量子線的中點決定 Y。"""
    ys = [wire_y(q) for q in op.qubits] or [0.0]
    return column_x(col), sum(ys) / len(ys)


@dataclass
class _OpAnim:
    dx: Spring1D
    dy: Spring1D
    scale: Spring1D
    opacity: Spring1D
    origin: tuple[float, float] = (0.0, 0.0)
    hidden: bool = False  # 飛行中：真正的閘先藏起來，飛到了才顯示
    bases: list[tuple[QGraphicsItem, QPointF]] = field(default_factory=list)

    @classmethod
    def make(cls, prof: Profile, damping: float) -> _OpAnim:
        kw = {"damping": damping, "response": prof.response}
        return cls(
            dx=Spring1D(0.0, eps=0.05, **kw),
            dy=Spring1D(0.0, eps=0.05, **kw),
            scale=Spring1D(1.0, eps=1e-3, **kw),
            opacity=Spring1D(1.0, eps=2e-3, **kw),
        )

    @property
    def settled(self) -> bool:
        return all(s.settled for s in (self.dx, self.dy, self.scale, self.opacity))


class _FlightTile(QWidget):
    """從按鈕飛向落點的閘（蓋在整個視窗上，不吃滑鼠）。

    元件只能放在整數座標上，接近落點、速度很慢的時候會一格一格地跳。所以大小多留一格，
    把位置的小數部分留給 paintEvent：圖在元件裡面移動不到一格的距離。"""

    def __init__(self, parent: QWidget, pixmap: QPixmap) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._pixmap = pixmap
        self._shift = QPointF()
        size = pixmap.deviceIndependentSize()
        self.resize(math.ceil(size.width()) + 1, math.ceil(size.height()) + 1)

    def pixmap(self) -> QPixmap:
        return self._pixmap

    def place(self, x: float, y: float) -> None:
        """把圖的左上角放到（x, y），可以是小數。"""
        corner = QPoint(math.floor(x), math.floor(y))
        self._shift = QPointF(x - corner.x(), y - corner.y())
        self.move(corner)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if not self._shift.isNull():
            painter.setRenderHints(
                QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing
            )
            painter.translate(self._shift)
            # 只有位移時 Qt 會把圖對齊到整數像素；放大一點點（看不出來）才會照小數位置畫
            painter.scale(1.0001, 1.0001)
        painter.drawPixmap(0, 0, self._pixmap)


class CanvasAnimator:
    def __init__(self, view) -> None:
        self.view = view
        self.anims: dict[int, _OpAnim] = {}
        self.pending: tuple[str, QPoint | None, float] | None = None
        self.flight: dict | None = None
        self.ticker = Ticker(view, self._tick)

    # ── 呼叫端：說明「這次加閘是怎麼來的」 ──────────────────
    def note_add(self, kind: str, source_global: QPoint | None = None) -> None:
        """kind：'drop'（拖放）或 'click'（點閘清單，source_global＝按鈕中心的螢幕座標）。"""
        self.pending = (kind, source_global, time.monotonic())

    # ── 重畫前後 ─────────────────────────────────────────
    def snapshot(self) -> dict[int, tuple[float, float]]:
        """重畫前：每個閘「畫面上現在」的位置（含還沒跑完的位移）。"""
        out: dict[int, tuple[float, float]] = {}
        for op_id, (op, col) in self.view.scene_._ops.items():
            x, y = position(op, col)
            anim = self.anims.get(op_id)
            if anim is not None:
                x, y = x + anim.dx.value, y + anim.dy.value
            out[op_id] = (x, y)
        return out

    def play(self, before: dict[int, tuple[float, float]]) -> None:
        """重畫後：比對前後，替有變化的閘排動作。"""
        self._cancel_flight()
        pending, self.pending = self.pending, None
        if pending is not None and time.monotonic() - pending[2] > PENDING_TTL:
            pending = None
        prof = motion.profile(self.view.ctx)
        old, self.anims = self.anims, {}
        scene = self.view.scene_
        if prof is None or (not before and not scene._ops):
            self.ticker.stop()
            return
        now = {op_id: position(op, col) for op_id, (op, col) in scene._ops.items()}
        survivors = [i for i in now if i in before]
        new_ids = [i for i in now if i not in before]

        if prof.full and len(survivors) <= MAX_SLIDES:
            for op_id in survivors:
                dx, dy = before[op_id][0] - now[op_id][0], before[op_id][1] - now[op_id][1]
                if abs(dx) < 0.5 and abs(dy) < 0.5:
                    continue
                anim = old.get(op_id) or _OpAnim.make(prof, prof.damping)  # 沿用：速度接著走
                anim.dx.value, anim.dy.value = dx, dy
                self.anims[op_id] = anim

        is_bulk = len(new_ids) > MAX_POPS or (before and not survivors and len(new_ids) > 1)
        kind = pending[0] if pending else None
        if not is_bulk:
            damping = DROP_DAMPING if kind == "drop" and prof.full else prof.damping
            for op_id in new_ids:
                anim = _OpAnim.make(prof, damping)
                anim.opacity.jump(0.0)
                if prof.full:
                    anim.scale.jump(POP_FROM)
                self.anims[op_id] = anim

        for op_id, anim in self.anims.items():
            anim.origin = now[op_id]
            anim.bases = [(item, item.pos()) for item in scene.op_items.get(op_id, [])]
        if (
            not is_bulk
            and kind == "click"
            and pending is not None
            and pending[1] is not None
            and prof.full
            and len(new_ids) == 1
        ):
            self._start_flight(new_ids[0], pending[1], prof)
        self._apply()
        if self.anims or self.flight:
            self.ticker.start()
        else:
            self.ticker.stop()

    # ── 飛行：從按鈕到落點 ───────────────────────────────
    def _start_flight(self, op_id: int, source_global: QPoint, prof: Profile) -> bool:
        view = self.view
        items = view.scene_.op_items.get(op_id, [])
        window = view.window()
        if not items or window is None or not view.isVisible():
            return False
        # 拍的是「新閘最後的樣子」：先把動畫狀態還原成靜止再量、再畫，飛到時才會和真正的閘一模一樣
        anim = self.anims[op_id]
        anim.hidden = False
        self._rest(anim)
        rect = items[0].sceneBoundingRect()
        for item in items[1:]:
            rect = rect.united(item.sceneBoundingRect())
        rect = rect.adjusted(-PAD, -PAD, PAD, PAD)
        viewport = view.viewport()
        if not viewport.rect().contains(view.mapFromScene(rect.center())):
            return False  # 落點不在畫面內（被捲走了）：維持原地浮現
        zoom = view.zoom
        dpr = view.devicePixelRatioF()
        # 落點通常不在整數座標上。小數部分先畫進圖裡，飛到時圖剛好對齊像素，和真正的閘一模一樣
        corner = view.viewportTransform().map(rect.topLeft()) + viewport.mapTo(window, QPointF())
        end = QPointF(math.floor(corner.x()), math.floor(corner.y()))
        image = QRectF(corner - end, rect.size() * zoom)
        size = QSize(math.ceil(image.right()), math.ceil(image.bottom()))
        pixmap = QPixmap(size * dpr)
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # 只拍這個閘。直接裁切場景會把它左右的量子線和場景底色一起拍進飛行圖。
        scene = view.scene_
        hidden = [item for item in scene.items(rect) if item not in items and item.isVisible()]
        background = scene.backgroundBrush()
        try:
            for item in hidden:
                item.setVisible(False)
            scene.setBackgroundBrush(QBrush(Qt.BrushStyle.NoBrush))
            scene.render(painter, image, rect)
        finally:
            painter.end()
            scene.setBackgroundBrush(background)
            for item in hidden:
                item.setVisible(True)
        tile = _FlightTile(window, pixmap)
        start = QPointF(window.mapFromGlobal(source_global)) - image.center()
        path = end - start
        kw = {
            "damping": prof.damping,
            "response": flight_response(math.hypot(path.x(), path.y())),
        }
        x = Spring1D(start.x(), eps=0.3, **kw)  # 圖的左上角；X、Y 各一根彈簧
        y = Spring1D(start.y(), eps=0.3, **kw)
        x.retarget(end.x())
        y.retarget(end.y())
        tile.place(x.value, y.value)
        tile.show()
        tile.raise_()
        anim.hidden = True  # 飛到之前，真正的閘先不顯示
        anim.opacity.jump(1.0)
        anim.scale.jump(1.0)
        self.flight = {"tile": tile, "x": x, "y": y, "op": op_id}
        return True

    def _cancel_flight(self) -> None:
        if self.flight is not None:
            tile = self.flight["tile"]
            tile.hide()
            tile.deleteLater()
            self.flight = None

    def land(self) -> None:
        """飛到了，或畫布縮放、捲動了（落點是起飛時量的，再飛就會停在錯的位置）：真正的閘接手。"""
        if self.flight is None:
            return
        anim = self.anims.get(self.flight["op"])
        if anim is not None:
            anim.hidden = False
            anim.opacity.snap()
            anim.scale.snap()
        self._cancel_flight()
        self._apply()

    # ── 每一拍 ──────────────────────────────────────────
    def _tick(self, dt: float) -> bool:
        for anim in self.anims.values():
            for spring in (anim.dx, anim.dy, anim.scale, anim.opacity):
                spring.step(dt)
        flight = self.flight
        if flight is not None:
            flight["x"].step(dt)
            flight["y"].step(dt)
            flight["tile"].place(flight["x"].value, flight["y"].value)
            if flight["x"].settled and flight["y"].settled:
                self.land()
        self._apply()
        for op_id in [i for i, a in self.anims.items() if a.settled and not a.hidden]:
            self._rest(self.anims[op_id])
            del self.anims[op_id]
        return bool(self.anims or self.flight)

    def _apply(self) -> None:
        for anim in self.anims.values():
            cx, cy = anim.origin
            for item, base in anim.bases:
                try:
                    item.setPos(base.x() + anim.dx.value, base.y() + anim.dy.value)
                    item.setTransformOriginPoint(cx - base.x(), cy - base.y())
                    item.setScale(anim.scale.value)
                    item.setOpacity(0.0 if anim.hidden else max(0.0, min(1.0, anim.opacity.value)))
                except RuntimeError:
                    pass  # 圖形已經隨重畫被刪掉

    @staticmethod
    def _rest(anim: _OpAnim) -> None:
        """把這個閘的圖形放回靜止的樣子（原位、原大小、不透明）。"""
        for item, base in anim.bases:
            try:
                item.setPos(base)
                item.setScale(1.0)
                item.setOpacity(1.0)
            except RuntimeError:
                pass
