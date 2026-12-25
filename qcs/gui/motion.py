"""介面切換的動作（彈簧＋位移＋淡入＋材質浮現）。各處共用。

照 apple-design 的做法：
  - 用彈簧、不用「固定時間＋緩動曲線」：換目標時位置與速度都不動，所以可以隨時被打斷，
    連按分頁也是從畫面上現在的樣子接著走（app/spring.py 的 Spring1D，分析解）；
  - 預設臨界阻尼（阻尼比 1.0、不過衝）：切換分頁沒有帶動量的手勢，不該彈跳；
  - X、Y 各用自己的彈簧，不用一根彈簧推二維距離；
  - 空間一致：往後切，新頁從右邊進、舊頁往左出；往前切則相反。進出走同一條路徑，
    方向本身就在提示「換到哪一頁」；
  - 帶出現時是「材質浮現」：透明度、縮放（0.985 → 1）和模糊（柔化 → 清楚）一起變，
    不是單純淡入；
  - 動態設定（appearance.motion）：開＝位移＋縮放＋模糊＋淡入；減少＝只剩短的交叉淡入
    （沒有位移、縮放、過衝）；關＝直接切換。主題是不透明（flat）或高對比時，不做模糊；
  - 動作只改繪製（QGraphicsEffect 在繪製時位移與淡入），不動版面，所以不會和 Qt 排版互相打架，
    也不影響滑鼠點擊的位置：新頁一出現就能操作，動畫不鎖住輸入。
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QElapsedTimer,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import (
    QDialog,
    QGraphicsEffect,
    QGraphicsView,
    QLabel,
    QMainWindow,
    QStackedLayout,
    QTabWidget,
    QWidget,
)

from qcs.app.spring import Spring1D
from qcs.app.style.tokens import MOTION_SPRING
from qcs.app.workspaces import ALL_PANELS
from qcs.gui.corners import CANVAS_CORNER_GAP, DOCK_STROKE_INSET, inset_radius
from qcs.gui.dialogs import release_when_closed

if TYPE_CHECKING:
    from collections.abc import Callable

    from qcs.app.context import AppContext

ENTER_SCALE = 0.985  # 新頁浮現時從略小一點長到 1
ENTER_BLUR = 5.0  # 新頁浮現時從柔化（模糊半徑，像素）變清楚
SLIDE_FRACTION = 0.04  # 位移占寬度的比例
SLIDE_MIN, SLIDE_MAX = 8.0, 24.0  # 位移的上下限（像素）
RISE_PX = 12.0  # 對話框浮現時從下方升起的距離
DIALOG_SCREEN_MARGIN = 56  # 對話框和螢幕上下緣之間至少留這麼多：標題列約 32，加上兩倍的升起距離
TICK_MS = 16  # 約 60 Hz；每拍用實測的 dt 推進彈簧，所以畫面更新慢一點也不會變慢


@dataclass(frozen=True)
class Profile:
    """目前設定下的動作規格。None 代表「關」（不動畫）。"""

    full: bool  # True＝位移＋縮放＋模糊；False＝只有交叉淡入（減少動態）
    blur: bool  # 不透明表面與高對比主題不做模糊
    damping: float
    response: float


def profile(ctx: AppContext) -> Profile | None:
    mode = ctx.settings.get("appearance.motion")
    if mode not in MOTION_SPRING:
        return None
    damping, response = MOTION_SPRING[mode]
    blur = mode == "on"
    if blur:
        try:
            from qcs.gui.theme.engine import current_theme

            spec = current_theme(ctx)[0]
            blur = spec.surface != "flat" and spec.contrast != "high"
        except Exception:  # 拿不到主題就保守地不模糊
            blur = False
    return Profile(full=mode == "on", blur=blur, damping=damping, response=response)


def slide_distance(widget: QWidget) -> float:
    return min(SLIDE_MAX, max(SLIDE_MIN, widget.width() * SLIDE_FRACTION))


# ── 繪製：位移、縮放、模糊、淡入都在這一個效果裡 ─────────────────────────────────────
class _MotionEffect(QGraphicsEffect):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.opacity = 1.0
        self.dx = 0.0
        self.dy = 0.0
        self.scale = 1.0
        self.blur = 0.0

    def set_state(self, opacity: float, dx: float, dy: float, scale: float, blur: float) -> None:
        self.opacity, self.dx, self.dy, self.scale, self.blur = opacity, dx, dy, scale, blur
        self.update()

    def draw(self, painter: QPainter) -> None:
        # 工作區過場已拍好新內容，拍背景時完全透明的面板不必再離屏重繪一次。
        if self.opacity <= 0.0:
            return
        offset = QPoint()  # sourcePixmap 把來源左上角的位置寫進這個點
        pixmap = self.sourcePixmap(
            Qt.CoordinateSystem.LogicalCoordinates, offset, QGraphicsEffect.PixmapPadMode.NoPad
        )
        if pixmap.isNull():
            return
        dpr = pixmap.devicePixelRatio()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        # 只畫在原本的範圍裡：位移出去的部分被裁掉，像容器裡的推進，不會壓到隔壁
        w, h = pixmap.width(), pixmap.height()
        # 繪圖座標是邏輯像素。直接拿高 DPI 點陣圖的實體寬高當中心，按下時會往右偏。
        bounds = QRectF(QPointF(offset), pixmap.deviceIndependentSize())
        painter.setClipRect(bounds, Qt.ClipOperation.IntersectClip)
        painter.setOpacity(max(0.0, min(1.0, self.opacity)) * painter.opacity())
        center = bounds.center()
        painter.translate(center + QPointF(self.dx, self.dy))
        painter.scale(self.scale, self.scale)
        painter.translate(-center)
        source = pixmap
        if self.blur > 0.05:
            # 便宜的模糊：先縮小再平滑放大。半徑越大縮得越小
            factor = 1.0 / (1.0 + self.blur * 0.35)
            small = pixmap.scaled(
                max(1, int(w * factor)),
                max(1, int(h * factor)),
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            source = small.scaled(
                w,
                h,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            source.setDevicePixelRatio(dpr)
        painter.drawPixmap(QPoint(offset.x(), offset.y()), source)
        painter.restore()


class Ticker(QObject):
    """相當於網頁的 requestAnimationFrame：每一拍用「真正過了多久」推進彈簧。"""

    def __init__(
        self, parent: QObject, tick: Callable[[float], bool], *, interval_ms: int = TICK_MS
    ) -> None:
        super().__init__(parent)
        self._tick = tick
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._on_timeout)
        self._clock = QElapsedTimer()
        self._last_ns = 0

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def start(self) -> None:
        if not self._timer.isActive():
            self._last_ns = 0
            self._clock.start()
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _on_timeout(self) -> None:
        # 每拍都捨去不足一毫秒的部分，在高更新率螢幕上會明顯拖慢彈簧。
        now = self._clock.nsecsElapsed()
        dt = min((now - self._last_ns) * 1e-9, 0.05)
        self._last_ns = now
        if not self._tick(dt):
            self._timer.stop()


class Motion(QObject):
    """一個元件的動作狀態：五條彈簧（透明度、X、Y、縮放、模糊）。"""

    _ATTR = "_qcs_motion"

    def __init__(self, widget: QWidget, prof: Profile) -> None:
        super().__init__(widget)
        self.widget = widget
        self.prof = prof
        kw = {"damping": prof.damping, "response": prof.response}
        self.springs = {
            "opacity": Spring1D(1.0, eps=2e-3, **kw),
            "dx": Spring1D(0.0, eps=0.05, **kw),  # X、Y 分開：兩個方向速度不同也不會失同步
            "dy": Spring1D(0.0, eps=0.05, **kw),
            "scale": Spring1D(1.0, eps=1e-3, **kw),
            "blur": Spring1D(0.0, eps=0.05, **kw),
        }
        self.effect: _MotionEffect | None = None
        self.on_done: Callable[[], None] | None = None
        self.ticker = Ticker(self, self._tick)

    @classmethod
    def of(cls, widget: QWidget, prof: Profile) -> Motion:
        m = getattr(widget, cls._ATTR, None)
        if isinstance(m, Motion):
            m.prof = prof
            for spring in m.springs.values():
                spring.damping, spring.response = prof.damping, prof.response
            return m
        m = cls(widget, prof)
        setattr(widget, cls._ATTR, m)
        return m

    @property
    def active(self) -> bool:
        return self.ticker.running

    def jump(self, **values: float) -> None:
        for name, value in values.items():
            self.springs[name].jump(value)
            self.springs[name].retarget(value)

    def to(self, **targets: float) -> None:
        for name, value in targets.items():
            self.springs[name].retarget(value)
        self._ensure_effect()
        self._apply()
        self.ticker.start()

    def hold(self) -> None:
        """不動畫，只把目前的狀態（例如透明度 0）畫出來。"""
        self._ensure_effect()
        self._apply()

    def _ensure_effect(self) -> None:
        current = self.widget.graphicsEffect()
        if self.effect is None or current is not self.effect:
            self.effect = _MotionEffect(self.widget)
            self.widget.setGraphicsEffect(self.effect)

    def _apply(self) -> None:
        s = self.springs
        # setGraphicsEffect 會立即銷毀舊效果；別的元件接手時不能再呼叫原本的 C++ 物件。
        if self.effect is not None and self.widget.graphicsEffect() is not self.effect:
            self.effect = None
        if self.effect is not None:
            self.effect.set_state(
                s["opacity"].value,
                s["dx"].value,
                s["dy"].value,
                s["scale"].value,
                s["blur"].value,
            )

    def _tick(self, dt: float) -> bool:
        for spring in self.springs.values():
            spring.step(dt)
        self._apply()
        if all(spring.settled for spring in self.springs.values()):
            self.finish()
            return False
        return True

    def finish(self) -> None:
        self.ticker.stop()
        for spring in self.springs.values():
            spring.snap()
        self._apply()
        at_rest = (
            self.springs["opacity"].value >= 1.0
            and self.springs["dx"].value == 0.0
            and self.springs["dy"].value == 0.0
            and self.springs["scale"].value == 1.0
            and self.springs["blur"].value == 0.0
        )
        if at_rest and self.effect is not None and self.widget.graphicsEffect() is self.effect:
            # 靜止就拿掉效果：常駐的離屏繪製會讓 matplotlib 畫布每次重繪都多一層成本
            self.widget.setGraphicsEffect(None)
            self.effect = None
        done, self.on_done = self.on_done, None
        if done is not None:
            done()


def enter(widget: QWidget | None, ctx: AppContext, direction: int = 0) -> None:
    """讓新出現的元件浮現。direction：+1 從右邊進、-1 從左邊進、0 不位移。

    正在動的時候被再呼叫：不重設起點，只換目標，所以從畫面上現在的值與速度接著走。"""
    if widget is None:
        return
    prof = profile(ctx)
    m = getattr(widget, Motion._ATTR, None)
    if prof is None or not widget.isVisible():
        if isinstance(m, Motion):
            m.ticker.stop()
            m.finish()
        return
    m = Motion.of(widget, prof)
    if not m.active:
        dist = slide_distance(widget) if prof.full else 0.0
        m.jump(
            opacity=0.0,
            dx=direction * dist,
            scale=ENTER_SCALE if prof.full else 1.0,
            blur=ENTER_BLUR if prof.blur else 0.0,
        )
    m.to(opacity=1.0, dx=0.0, dy=0.0, scale=1.0, blur=0.0)


class _Ghost(QLabel):
    """舊頁的快照：往反方向淡出，走完就刪掉。"""

    def __init__(self, parent: QWidget, pixmap: QPixmap, geometry: QRect) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setObjectName("MotionGhost")
        self.setStyleSheet("background: transparent; border: none; padding: 0; margin: 0;")
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setPixmap(pixmap)
        self.setGeometry(geometry)


class _WorkspaceCover(_Ghost):
    """工作區排版期間保留的舊畫面，與一般換頁的快照分開辨識。"""

    interrupted = False
    previous_content: tuple | None = None


# 分割器的動態屬性：正在滑動（docking/splitter_glide.py），底下的東西每一格都在改大小
GLIDING = "qcsGliding"


def gliding(widget: QWidget) -> bool:
    """這個元件所在的面板正在滑到新的大小。重畫很慢的東西（圖表）等停下來再照最後的大小畫。"""
    parent = widget.parentWidget()
    while parent is not None and not parent.property(GLIDING):
        parent = parent.parentWidget()
    return parent is not None


def workspace_layout_pending(window: QWidget) -> bool:
    """舊畫面仍蓋著工作區，QtAds 還在調整各區域大小。"""
    cover = window.findChild(_WorkspaceCover, options=Qt.FindChildOption.FindDirectChildrenOnly)
    return cover is not None and cover.isVisible()


def _workspace_active(window: QWidget) -> bool:
    direct = Qt.FindChildOption.FindDirectChildrenOnly
    return any(
        overlay.isVisible()
        for kind in (_WorkspaceCover, _TransitionLayer)
        for overlay in window.findChildren(kind, options=direct)
    )


def switch(
    old: QWidget | None,
    new: QWidget | None,
    ctx: AppContext,
    direction: int,
    *,
    ghost_parent: QWidget | None = None,
    ghost_rect: QRect | None = None,
    old_pixmap: QPixmap | None = None,
) -> None:
    """換頁：新頁從 direction 那一側進來，舊頁往反方向離開（進出同一條路徑）。"""
    if new is None:
        return
    window = new.window()
    if id(window) in _CROSSFADING or _workspace_active(window):
        # 工作區已負責整張卡片的淡入。此時再對內頁啟動一次，會拍到半透明的
        # 圖表，直到外層過場收掉才突然變亮。
        return
    enter(new, ctx, direction)
    prof = profile(ctx)
    parent = ghost_parent or new.parentWidget()
    if prof is None or old is None or old is new or parent is None or not new.isVisible():
        return
    for stale in parent.findChildren(_Ghost, options=Qt.FindChildOption.FindDirectChildrenOnly):
        stale.hide()  # 連按：上一張快照直接收掉，不要疊起來
        stale.setParent(None)
        stale.deleteLater()
    pixmap = old_pixmap if old_pixmap is not None else old.grab()
    if pixmap.isNull():
        return
    rect = ghost_rect if ghost_rect is not None else new.geometry()
    ghost = _Ghost(parent, pixmap, rect)
    ghost.show()
    ghost.raise_()
    m = Motion.of(ghost, prof)
    m.on_done = ghost.deleteLater
    dist = slide_distance(ghost) if prof.full else 0.0
    m.jump(opacity=1.0)
    m.to(opacity=0.0, dx=-direction * dist)


# ── 整個視窗的過場：換主題、換工作區 ────────────────────────────────────────────
_CROSSFADING: set[int] = set()  # 正在做過場的視窗；巢狀呼叫（工作區切換裡又換主題）只做最外層那一次


@contextmanager
def crossfade(
    window: QWidget | None,
    ctx: AppContext,
    *,
    materialize: bool = False,
    response: float | None = None,
) -> Iterator[None]:
    """包住「會讓整個視窗瞬間換樣子」的操作（換主題、切換工作區）：

    先拍下舊畫面，操作做完後把舊畫面蓋在上面慢慢淡出。深淺色之間不會「閃」一下（避免亮度驟變）；
    減少動態時一樣是交叉淡入，關閉動態就直接換。
    materialize＝True（工作區切換）：新版面同時從略小、柔化的樣子浮現，像整個版面「到位」。
    這是大面積的變動，所以只靠透明度過渡，不位移。"""
    prof = profile(ctx)
    key = id(window)
    if window is None or prof is None or key in _CROSSFADING or not window.isVisible():
        yield
        return
    pixmap = grab_window(window, ctx)
    _CROSSFADING.add(key)
    try:
        yield
    finally:
        _CROSSFADING.discard(key)
    if pixmap.isNull() or not window.isVisible():
        return
    for stale in window.findChildren(_Ghost, options=Qt.FindChildOption.FindDirectChildrenOnly):
        stale.hide()
        stale.setParent(None)
        stale.deleteLater()
    overlay = _Ghost(window, pixmap, window.rect())
    overlay.show()
    overlay.raise_()
    m = Motion.of(overlay, replace(prof, response=response) if response is not None else prof)
    m.on_done = overlay.deleteLater
    m.jump(opacity=1.0)
    m.to(opacity=0.0)
    if materialize and isinstance(window, QMainWindow):
        enter(window.centralWidget(), ctx, 0)


# ── 切換工作區：各個面板各自的過場 ──────────────────────────────────────────────
WORKSPACE_SLOWDOWN = 2.34  # 延長逐面板動作（每段約 0.43 秒），不延後第一拍
REDUCED_WORKSPACE_SLOWDOWN = 1.3  # 「減少動態」保留原本的短淡入淡出
WORKSPACE_PHASES = 3  # 讓位、展開、內容淡入共用一次響應時間
# 下面兩個都是「響應時間的倍數」；0.32 倍時臨界阻尼的彈簧剛好走到六成。三段重疊：看得出先後，
# 但不會一段停下來才換下一段，每一段也能放慢，整個切換仍約 0.7 秒
PHASE_GAP = 0.32  # 第二階段（變大、新出現）等第一階段（縮小、滑出）走到六成就開始
FADE_AFTER = 0.32  # 變形的面板：外框走到六成，內容就開始從後面慢慢出來
CONTENT_FADE = 0.9  # 內容淡入的快慢（響應時間的倍數）：比外框的動作慢，是「慢慢出來」
CARD_INSET = 6  # 清掉卡片內容時，離邊框留多少像素（不要擦到邊線與圓角）
EDGE_SLIDE_MARGIN = 24  # 消失的面板滑出視窗邊緣外多遠
ENTER_RISE = 40  # 新出現的面板從邊緣方向多遠的地方浮上來（像素）
WIDE = 0.6  # 寬（或高）超過視窗這個比例的面板，貼的是上下（或左右）邊
EDGE_KEEP = 8  # 面板四周這麼多像素（邊線、圓角）一定維持原樣，不當成可拉伸的部分
BAND_MIN = 6  # 可拉伸的空白帶至少要這麼寬（像素），不然就不拉伸
BAND_TOLERANCE = 3  # 相鄰兩欄（列）每個顏色最多差這麼多，還算「一樣」
SETTLE_MS = 0  # 下一輪先量一次；仍須隔一拍再量到相同版面才能開始
SETTLE_POLL_MS = 8  # 先讓 Qt 處理排版事件，再隔半幀確認一次
SETTLE_MAX_TRIES = 24  # 最多量這麼多次（一直不穩定也要開始演，免得舊畫面蓋著不放）
SAFETY_MS = 6000  # 動畫最多演這麼久；萬一出問題，一定把真正的面板還原


def _workspace_response(prof: Profile) -> float:
    return prof.response * (WORKSPACE_SLOWDOWN if prof.full else REDUCED_WORKSPACE_SLOWDOWN)


def axis_delays(
    old: QRect, new: QRect, resp: float, vacating: bool = False
) -> tuple[dict[str, float], float]:
    """（x、y、w、h 各自要等多久, 舊畫面開始淡成新內容的時間）。

    切換工作區分兩個階段，看得出先後，但中間不停頓：
      第一階段：有面板消失（vacating）、或這個面板有一個方向縮小 —— 先把空間讓出來；
      第二階段：變大（或只是移動）的方向，等第一階段走到六成才開始，去填滿讓出來的空間。
    所以先看到下面的面板離開，上面的面板接著往下延伸；先上下縮短，接著往右拉長。
    兩段走同一條曲線、後面的晚出發，所以填空間的永遠追不上讓空間的，不會疊在一起。
    沒有任何東西在讓出空間時，全部一起動。"""
    dw = new.width() - old.width()
    dh = new.height() - old.height()
    shrink_h, shrink_v = dw < 0, dh < 0
    gap = resp * PHASE_GAP if (vacating or shrink_h or shrink_v) else 0.0
    delays = dict.fromkeys(("x", "y", "w", "h"), 0.0)
    if (dw != 0 or new.x() != old.x()) and not shrink_h:
        delays["x"] = delays["w"] = gap
    if (dh != 0 or new.y() != old.y()) and not shrink_v:
        delays["y"] = delays["h"] = gap
    return delays, max(delays.values()) + resp * FADE_AFTER


def _longest_run(mask, lo: int, hi: int) -> tuple[int, int] | None:
    """mask（布林陣列）在 [lo, hi) 裡最長的連續 True；太短（< BAND_MIN）就回傳 None。"""
    best: tuple[int, int] | None = None
    start = None
    for i in range(lo, max(lo, hi)):
        if bool(mask[i]):
            if start is None:
                start = i
        elif start is not None:
            if best is None or i - start > best[1] - best[0]:
                best = (start, i)
            start = None
    if start is not None and (best is None or hi - start > best[1] - best[0]):
        best = (start, hi)
    return best if best is not None and best[1] - best[0] >= BAND_MIN else None


def stretch_bands(pixmap: QPixmap) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
    """找出這張圖「可以安心拉伸」的橫向與縱向空白帶（邏輯像素）。

    一欄（一列）如果每個像素都和旁邊那一欄（列）一樣，拉長它看起來就和原來一樣：
    例如電路畫布右邊那段空白的深色卡片底。有字、有線、有邊線圓角的地方不會被選到，
    所以變形時字不會被拉長、邊線不會變粗或多一條，而卡片會「真的」往右（往下）拉長。
    找不到夠寬的空白帶，那個方向就不拉伸（內容維持原大小、貼著左上角裁切）。"""
    import numpy as np
    from PySide6.QtGui import QImage

    image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB32)
    w_px, h_px = image.width(), image.height()
    if w_px < 4 or h_px < 4:
        return None, None
    raw = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.sizeInBytes())
    arr = raw.reshape(h_px, image.bytesPerLine() // 4, 4)[:, :w_px, :]
    # 擦掉卡片內容後，絕大部分相鄰像素完全相同。先以打包的 RGB32 比較，
    # 只有不同的少數像素才需要逐色檢查容差，不必每次都建六張全尺寸差值圖。
    packed = arr.view(np.uint32).reshape(h_px, w_px)

    def sparse_lines(a, b, axis):
        changed = a != b
        if np.count_nonzero(changed) > changed.size // 16:
            return None  # 紋理太密時，座標陣列反而比逐通道掃描占用更多記憶體
        y, x = np.divmod(np.flatnonzero(changed), changed.shape[1])
        delta = a[y, x].view(np.uint8).reshape(-1, 4).astype(np.int16)
        delta -= b[y, x].view(np.uint8).reshape(-1, 4)
        mask = np.ones(changed.shape[1 - axis], dtype=bool)
        lines = x if axis == 0 else y
        mask[lines[np.any(np.abs(delta) > BAND_TOLERANCE, axis=1)]] = False
        return mask

    cols = sparse_lines(packed[:, :-1], packed[:, 1:], 0)
    rows = sparse_lines(packed[:-1, :], packed[1:, :], 1)
    if cols is None or rows is None:
        cols = np.ones(w_px - 1, dtype=bool)
        rows = np.ones(h_px - 1, dtype=bool)
        for channel in range(3):
            plane = arr[:, :, channel].astype(np.int16)
            cols &= np.all(np.abs(plane[:, :-1] - plane[:, 1:]) <= BAND_TOLERANCE, axis=0)
            rows &= np.all(np.abs(plane[:-1] - plane[1:]) <= BAND_TOLERANCE, axis=1)
            if not cols.any() and not rows.any():
                break
    dpr = pixmap.devicePixelRatio()
    keep = round(EDGE_KEEP * dpr)
    xb = _longest_run(cols, keep, w_px - 1 - keep)
    yb = _longest_run(rows, keep, h_px - 1 - keep)

    def logical(band):
        if band is None:
            return None
        a, b = round(band[0] / dpr), round(band[1] / dpr)
        return (a, b) if b - a >= BAND_MIN else None

    return logical(xb), logical(yb)


def _axis_pieces(size: int, band, dst_start: int, dst_size: int):
    """一個方向的切法：[(來源起點, 來源長度, 目標起點, 目標長度)]。

    有空白帶：前段、後段維持原大小，中間的空白帶拉伸（或縮短）到剛好填滿；
    沒有空白帶：整段維持原大小、貼著起點。"""
    if band is None:
        return [(0, size, dst_start, size)]
    b0, b1 = band
    # 非整數 DPI 下，邏輯切點取整後可能落在最後一筆字上；平滑拉伸還會取樣相鄰像素。
    # 空白帶有餘裕時，兩端各留一格不伸縮，避免把旁邊的筆畫帶進去。
    span = b1 - b0
    if span > 2 and dst_size >= size - span + 2:
        b0 += 1
        b1 -= 1
    head, tail = b0, size - b1
    mid = max(0, dst_size - head - tail)
    return [
        (0, head, dst_start, head),
        (b0, b1 - b0, dst_start + head, mid),
        (b1, tail, dst_start + head + mid, tail),
    ]


class _Sprite:
    """一個面板的一張圖（舊畫面或新內容）和它的動作（彈簧）。畫在 _TransitionLayer 上。

    - 舊畫面（kind="old"）：留下來但大小改變的面板，先動「縮小」的方向，再動「變大」的方向，
      動作走了一陣子之後淡出；消失的面板朝它貼著的那一邊滑出視窗並淡出。
    - 新內容（kind="new"）：同一個變形過程裡，等外框走了大半才淡入；新出現的面板等第一階段讓出
      空間，從它貼著的那一邊浮上來。
    圖上的字永遠不拉伸：面板變形時，邊框一圈用九宮格拉伸，裡面的內容維持原大小、貼著左上角裁切。"""

    FADE_FACTOR = 0.6  # 消失的面板淡出比移動快：舊內容不要拖在新內容上面
    BODY_FADE = 0.4  # 變形的面板，舊內容在新內容開始出現（FADE_AFTER）之前就要看不見
    # 由下往上畫：離開的、新出現的、變形的外框、變形後的內容。讓位的外框還沒退開的地方，
    # 蓋住底下的新面板，看起來是從它下面露出來，不是兩張疊在一起
    LEAVING, APPEARING, FRAME, CONTENT = range(4)

    def __init__(
        self, pixmap: QPixmap, rect: QRect, kind: str = "old", *, source_size: QSize | None = None
    ) -> None:
        self.pixmap = pixmap
        # 125% 下，兩端各自取整後的像素數除回倍率，可能誤差一格。
        # 保留面板原本的邏輯大小，避免只在最後一幀突然拉伸圖像。
        self._source_size = (
            source_size if source_size is not None else pixmap.deviceIndependentSize().toSize()
        )
        self.kind = kind
        self.depth = self.FRAME if kind == "old" else self.CONTENT
        self.rect = QRect(rect)
        self.opacity = 1.0 if kind == "old" else 0.0
        self._springs: dict[str, Spring1D] = {}
        self._delays: dict[str, float] = {}
        self._bands: tuple[tuple[int, int] | None, tuple[int, int] | None] | None = None
        self._body: tuple[QPixmap, QRect] | None = None

    def _springs_for(self, prof: Profile, resp: float, start: QRect) -> None:
        kw = {"damping": prof.damping, "response": resp}
        self._springs = {
            "x": Spring1D(float(start.x()), eps=0.3, **kw),
            "y": Spring1D(float(start.y()), eps=0.3, **kw),
            "w": Spring1D(float(start.width()), eps=0.3, **kw),
            "h": Spring1D(float(start.height()), eps=0.3, **kw),
        }
        self._delays = dict.fromkeys(self._springs, 0.0)

    def start(
        self,
        prof: Profile,
        target: QRect,
        *,
        exit_to: QRect | None = None,
        vacating: bool = False,
    ) -> None:
        """舊畫面：變形到 target，或滑到 exit_to（消失）。vacating＝這次切換有面板消失。"""
        r = self.rect
        resp = _workspace_response(prof)
        leaving = exit_to is not None
        if leaving:
            self.depth = self.LEAVING
        t = (exit_to if leaving else target) if prof.full else r  # 減少動態：不位移也不縮放
        if t.size() != r.size():
            # 只有真的變形才掃描圖，且在開演前備好，不在第一拍阻塞繪製。
            self._bands = stretch_bands(self.pixmap)
        self._springs_for(prof, resp, r)
        fast = leaving or not prof.full
        self._springs["opacity"] = Spring1D(
            1.0, eps=2e-3, damping=prof.damping, response=resp * (self.FADE_FACTOR if fast else 0.5)
        )
        for name, value in (("x", t.x()), ("y", t.y()), ("w", t.width()), ("h", t.height())):
            self._springs[name].retarget(float(value))
        self._springs["opacity"].retarget(0.0)
        self._delays["opacity"] = 0.0
        if not leaving and prof.full:
            delays, _fade_at = axis_delays(r, t, resp, vacating)
            self._delays.update(delays)  # 讓出空間的先動，去填空間的晚一點
            # 外框（已擦掉內容）一直留著到動畫結束，內容才從它後面慢慢出來；不在這裡淡出
            self._springs["opacity"].jump(1.0)
            self._springs["opacity"].retarget(1.0)

    def fade_body(self, original: QPixmap, body: QRect) -> None:
        """外框開始移動時，讓舊內容在框內淡出，避免第一幀直接變成一張空卡。"""
        self._body = original, body
        moving = [k for k in ("x", "y", "w", "h") if not self._springs[k].settled]
        self._delays["body"] = min((self._delays[k] for k in moving), default=0.0)
        self._springs["body"] = Spring1D(
            1.0, eps=2e-3, response=self._springs["w"].response * self.BODY_FADE
        )
        self._springs["body"].retarget(0.0)

    def start_morph_in(
        self, prof: Profile, old: QRect, new: QRect, *, vacating: bool = False
    ) -> None:
        """變形的面板的新內容：待在最後的位置不動，等外框走了大半，才從後面慢慢出來。"""
        resp = _workspace_response(prof)
        self._springs_for(prof, resp, new)  # 起點就是終點：不移動、不變形
        self._springs["opacity"] = Spring1D(
            0.0,
            eps=2e-3,
            damping=prof.damping,
            response=resp * (CONTENT_FADE if prof.full else 0.6),
        )
        self._springs["opacity"].retarget(1.0)
        self._delays["opacity"] = axis_delays(old, new, resp, vacating)[1] if prof.full else 0.0

    def start_appear(self, prof: Profile, rect: QRect, dx: float, dy: float) -> None:
        """新出現的面板：等第一階段讓出空間，從它貼著的那一邊浮上來。"""
        self.depth = self.APPEARING
        resp = _workspace_response(prof)
        start = rect.translated(round(dx), round(dy)) if prof.full else rect
        self._springs_for(prof, resp, start)
        self._springs["opacity"] = Spring1D(
            0.0, eps=2e-3, damping=prof.damping, response=resp * 0.6
        )
        for name, value in (
            ("x", rect.x()),
            ("y", rect.y()),
            ("w", rect.width()),
            ("h", rect.height()),
        ):
            self._springs[name].retarget(float(value))
        self._springs["opacity"].retarget(1.0)
        wait = resp * PHASE_GAP if prof.full else 0.0
        for name in self._springs:
            self._delays[name] = wait

    def step(self, dt: float, elapsed: float) -> bool:
        """前進一拍；回傳是否已經結束。"""
        for name, spring in self._springs.items():
            # 這一拍跨過第二階段的起點時，只前進真正輪到它的那段時間。
            active = elapsed - self._delays[name]
            if active > 0 and not spring.settled:
                spring.step(min(dt, active))
        s = self._springs
        self.rect = QRect(
            round(s["x"].value),
            round(s["y"].value),
            max(1, round(s["w"].value)),
            max(1, round(s["h"].value)),
        )
        self.opacity = s["opacity"].value
        return elapsed >= max(self._delays.values()) and all(
            spring.settled for spring in s.values()
        )

    def paint(self, painter: QPainter) -> None:
        """畫在目前的位置。大小和圖一樣就原樣畫；不一樣（變形中）：邊框九宮格、內容不拉伸。"""
        painter.setOpacity(max(0.0, min(1.0, self.opacity)))
        self._paint_frame(painter)
        if self._body is not None and self._springs["body"].value > 0.003:
            original, body = self._body
            # 舊內容貼著外框左上角，隨縮小的方向裁掉；避免把舊的右邊線或底線帶進來。
            size = self._source_size
            w = min(self.rect.width(), size.width())
            h = min(self.rect.height(), size.height())
            clip = body.adjusted(0, 0, w - size.width(), h - size.height())
            if not clip.isEmpty():
                painter.setClipRect(
                    clip.translated(self.rect.topLeft()), Qt.ClipOperation.IntersectClip
                )
                painter.setOpacity(self._springs["body"].value)
                painter.drawPixmap(self.rect.topLeft(), original)

    def _paint_frame(self, painter: QPainter) -> None:
        pm = self.pixmap
        dpr = pm.devicePixelRatio()
        size = self._source_size
        r = self.rect
        if r.size() == size:
            painter.drawPixmap(r.topLeft(), pm)
            return
        w, h = size.width(), size.height()
        painter.setClipRect(r, Qt.ClipOperation.IntersectClip)
        # 只拉伸「空白帶」：字、線、邊框、圓角都維持原大小，卡片底色和外框之間的空白則會拉長
        if self._bands is None:
            self._bands = stretch_bands(pm)
        xband, yband = self._bands
        for sx, sw, dx, dw in _axis_pieces(w, xband, r.x(), r.width()):
            for sy, sh, dy, dh in _axis_pieces(h, yband, r.y(), r.height()):
                if sw > 0 and sh > 0 and dw > 0 and dh > 0:
                    painter.drawPixmap(
                        QRectF(dx, dy, dw, dh),
                        pm,
                        QRectF(sx * dpr, sy * dpr, sw * dpr, sh * dpr),
                    )


class _TransitionLayer(QWidget):
    """固定在視窗上的不透明圖層。只蓋住移動的範圍，每一拍先清掉舊位置再畫新位置。

    不動的面板仍可即時重畫，尤其是工具列上顯示工作區的滑動選取底。
    不改真正面板的透明度或繪圖效果，中斷時收掉圖層就能看到最新畫面。"""

    def __init__(self, window: QWidget, background: QPixmap) -> None:
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setObjectName("MotionGhost")
        self.setGeometry(window.rect())
        self.background = background
        self.sprites: list[_Sprite] = []
        self.tab_frames: dict[_Sprite, tuple[_Sprite, int]] = {}
        self._elapsed = 0.0
        # 高更新率螢幕補上中間幀。大面積的軟體合成最多約 120 Hz，留時間處理輸入。
        screen = window.screen()
        hz = screen.refreshRate() if screen is not None else 0
        interval = max(8, round(1000 / hz)) if hz > 60 else TICK_MS
        self._ticker = Ticker(self, self._tick, interval_ms=interval)

    def play(self) -> None:
        self.parentWidget().installEventFilter(self)
        self.show()
        self.raise_()
        self._ticker.start()
        QTimer.singleShot(SAFETY_MS, self, self.finish)

    def eventFilter(self, obj, event) -> bool:
        # 轉場中的截圖已不符合新尺寸；直接顯示重新排好的真實面板，不拉伸舊圖。
        kind = event.type()
        if kind in (QEvent.Type.Hide, QEvent.Type.DevicePixelRatioChange) or (
            kind == QEvent.Type.Resize and event.size() != self.size()
        ):
            self.finish()
        return False

    def finish(self) -> None:
        """結束動畫（正常走完，或安全計時到了）：還原真正的面板、收掉圖層。"""
        self._ticker.stop()
        window = self.parentWidget()
        if window is not None:
            window.removeEventFilter(self)
        self.hide()
        self.deleteLater()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        area = (
            event.rect()
        )  # 只重畫有變動的那一塊（背景和圖都只畫這一塊），不然每一拍整個視窗都重畫
        painter.setClipRegion(event.region())
        # 讓裁切區決定要重畫的範圍，不把取整後的實體像素重新縮放到邏輯矩形。
        # 否則在 175% 等非整數比例下，連沒移動的分頁文字都會隨髒區大小變糊。
        painter.drawPixmap(QPoint(), self.background)
        for sprite in sorted(self.sprites, key=lambda sprite: sprite.depth):
            if sprite.opacity > 0.003 and sprite.rect.intersects(area):
                painter.save()
                if sprite in self.tab_frames:
                    self._paint_content(painter, sprite)
                else:
                    sprite.paint(painter)
                painter.restore()

    def _paint_content(self, painter: QPainter, sprite: _Sprite) -> None:
        """內容可先淡入，分頁只能有一份：外框仍在移動時跟著外框，到位後直接換成新列。"""
        frame, height = self.tab_frames[sprite]
        rect = sprite.rect
        if frame.rect == rect:
            painter.save()
            painter.setClipRect(
                QRect(rect.x(), rect.y(), rect.width(), height), Qt.ClipOperation.IntersectClip
            )
            # 新列的字旁邊是透明的，先還原底色，才能真的取代舊標題。
            painter.drawPixmap(QPoint(), self.background)
            painter.drawPixmap(rect.topLeft(), sprite.pixmap)
            painter.restore()
        body = rect.intersected(frame.rect).adjusted(0, height, 0, 0)
        if frame.rect != rect:
            # 外框還在走：內容自己的邊線先不畫，也不蓋住外框的邊線，不然會同時看到兩條
            body = body.adjusted(CARD_INSET, 0, -CARD_INSET, -CARD_INSET)
        if not body.isEmpty():
            painter.setClipRect(body, Qt.ClipOperation.IntersectClip)
            sprite.paint(painter)

    def _tick(self, dt: float) -> bool:
        self._elapsed += dt
        done = True
        dirty = QRegion()
        for sprite in self.sprites:
            old_rect, old_opacity = sprite.rect, sprite.opacity
            body = sprite._springs.get("body")
            fading = (
                body is not None and not body.settled and self._elapsed > sprite._delays["body"]
            )
            done = sprite.step(dt, self._elapsed) and done
            old_opacity = old_opacity if old_opacity > 0.003 else 0.0
            opacity = sprite.opacity if sprite.opacity > 0.003 else 0.0
            if not fading and old_opacity == opacity and (not opacity or sprite.rect == old_rect):
                continue  # 等待輪到自己（或已經停止）的面板不必一再重畫
            if old_opacity:
                dirty += QRegion(old_rect.adjusted(-2, -2, 2, 2))
            if opacity:
                dirty += QRegion(sprite.rect.adjusted(-2, -2, 2, 2))
        if not dirty.isEmpty():
            self.update(dirty)
        if done:
            self.finish()
            return False
        return True


def _panel_areas(window: QWidget, docks) -> dict[str, QWidget]:
    """目前看得到的面板，各自所在的「面板區域」（含分頁列和資料夾外框）。

    過場的單位是整個區域、不是只有面板內容：頁籤和外框是區域的一部分，這樣它們會跟著面板一起
    移動、變形、淡入淡出，不會比內容先消失、或比內容晚出現。同一個區域裡疊了好幾個分頁時，
    只有目前看得到的那個面板算數。"""
    out: dict[str, QWidget] = {}
    for panel_id, dock in docks.items():
        try:
            area = dock.dockAreaWidget()
            if area is not None and area.window() is window and dock.isVisible():
                out[panel_id] = area
        except RuntimeError:
            continue  # 面板正在被 QtAds 刪除
    return out


def _card_geometry(window: QWidget, docks) -> dict[str, tuple[int, QRect | None]]:
    """Capture the old tab height and the canvas viewport in area coordinates."""
    out = {}
    for panel_id, area in _panel_areas(window, docks).items():
        with contextlib.suppress(RuntimeError):
            dock = docks[panel_id]
            surface = None
            if panel_id == "circuit.canvas":
                view = dock.findChild(QGraphicsView, "CircuitView")
                if view is not None:
                    viewport = view.viewport()
                    surface = QRect(viewport.mapTo(area, QPoint()), viewport.size())
            out[panel_id] = (max(0, min(80, area.height() - dock.height())), surface)
    return out


def _panel_rects(window: QWidget, docks) -> dict[str, QRect]:
    """每個面板區域在視窗座標裡的矩形。"""
    out: dict[str, QRect] = {}
    for panel_id, area in _panel_areas(window, docks).items():
        with contextlib.suppress(RuntimeError):
            out[panel_id] = QRect(area.mapTo(window, QPoint(0, 0)), area.size())
    return out


def _clear_ghosts(window: QWidget) -> None:
    for kind in (_Ghost, _TransitionLayer):
        for stale in window.findChildren(kind, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if isinstance(stale, _TransitionLayer):
                stale.finish()
            else:
                stale.hide()
                stale.setParent(None)
                stale.deleteLater()


def attached_edge(rect: QRect, bounds: QRect) -> str:
    """這個面板貼著視窗的哪一邊：left／right／top／bottom。

    很寬的面板（例如結果面板）貼的是上或下，很高的貼左或右；其他的看離哪一邊最近。"""
    left = rect.left() - bounds.left()
    right = bounds.right() - rect.right()
    top = rect.top() - bounds.top()
    bottom = bounds.bottom() - rect.bottom()
    if rect.width() >= bounds.width() * WIDE and rect.height() < bounds.height() * WIDE:
        return "top" if top <= bottom else "bottom"
    if rect.height() >= bounds.height() * WIDE and rect.width() < bounds.width() * WIDE:
        return "left" if left <= right else "right"
    distances = {"left": left, "right": right, "top": top, "bottom": bottom}
    return min(distances, key=lambda k: distances[k])


def _exit_rect(rect: QRect, bounds: QRect, edge: str) -> QRect:
    """消失的面板滑出去的終點：整個移到視窗外面。"""
    out = QRect(rect)
    if edge == "left":
        out.moveLeft(bounds.left() - rect.width() - EDGE_SLIDE_MARGIN)
    elif edge == "right":
        out.moveLeft(bounds.right() + EDGE_SLIDE_MARGIN)
    elif edge == "top":
        out.moveTop(bounds.top() - rect.height() - EDGE_SLIDE_MARGIN)
    else:
        out.moveTop(bounds.bottom() + EDGE_SLIDE_MARGIN)
    return out


def _rise_from(edge: str) -> tuple[float, float]:
    """新出現的面板，從它貼著的那一邊的方向浮上來：(dx, dy)。"""
    return {
        "left": (-ENTER_RISE, 0.0),
        "right": (ENTER_RISE, 0.0),
        "top": (0.0, -ENTER_RISE),
        "bottom": (0.0, ENTER_RISE),
    }[edge]


def _live_toolbar(old, new) -> QRect | None:
    """跨視窗大小還原時，分隔器取整可能只差一格高度；工具列本身沒有移動。"""
    before, after = old.get("app.toolbar"), new.get("app.toolbar")
    if (
        before is not None
        and after is not None
        and before.topLeft() == after.topLeft()
        and before.width() == after.width()
        and abs(before.height() - after.height()) <= 1
    ):
        return after
    return None


def _keep_toolbar_live(overlay: QWidget, old, new) -> None:
    """頂部功能區的位置沒變時，讓真正的模式鈕繼續滑動，不把按下那一幀定格到過場結束。"""
    toolbar = _live_toolbar(old, new)
    if toolbar is not None:
        overlay.setMask(QRegion(overlay.rect()) - QRegion(toolbar))


def _workspace_content(ctx: AppContext, docks, visible) -> tuple:
    """只看目前可見的內建面板，不為了動畫再呼叫外掛或抓整張新圖。"""
    states = {}
    for pid in visible:
        if pid not in ALL_PANELS:
            continue
        with contextlib.suppress(RuntimeError):  # QtAds 正在重建
            save = getattr(docks[pid].widget(), "save_state", None)
            if callable(save):
                states[pid] = save()
    return getattr(ctx.services.get("theme"), "tokens", {}), states


@contextmanager
def workspace_transition(
    window: QWidget | None, ctx: AppContext, docks, *, saved: bool = False
) -> Iterator[None]:
    """包住「切換工作區」：每個面板各自過場，不是整個視窗一起淡。

    - 消失的面板：朝它貼著的那一邊滑出去，同時淡出；
    - 大小改變的面板：分兩個階段（先縮小的方向、再變大的方向）彈性地變成新的大小，
      邊框一圈拉伸、裡面的字不拉伸，最後淡成新內容；
    - 新出現的面板：等第一階段走完，從它貼著的那一邊浮上來。
    先用整個視窗的舊畫面蓋住，等 Qt 把新版面排好（下一輪事件迴圈）才開始演，
    所以版面重排的那一瞬間不會閃出新樣子。減少動態＝只淡入淡出，沒有位移與縮放；關＝直接換。"""
    prof = profile(ctx)
    key = id(window)
    if window is None or key in _CROSSFADING or not window.isVisible():
        yield
        return
    if prof is None:
        if _workspace_active(window):
            _clear_ghosts(window)
        yield
        return
    # 連按時先拍下螢幕上的中間幀。若先撤掉舊動畫，就會突然跳到上一個目標版面。
    interrupted = _workspace_active(window)
    full = grab_window(window, ctx) if interrupted else None
    _clear_ghosts(window)
    if full is None:
        full = grab_window(window, ctx)
    old = _panel_rects(window, docks)
    old_cards = _card_geometry(window, docks) if prof.full and not interrupted else {}
    content = _workspace_content(ctx, docks, old) if saved and not interrupted else None
    tokens = getattr(ctx.services.get("theme"), "tokens", {})
    radius = float(tokens.get("radius.lg", 0))
    canvas_color = QColor(tokens.get("color.card", tokens.get("color.bg", "#000000")))
    _CROSSFADING.add(key)
    try:
        yield
    finally:
        _CROSSFADING.discard(key)
    if (
        full.isNull()
        or not window.isVisible()
        or full.deviceIndependentSize().toSize() != window.size()
        or full.devicePixelRatio() != window.devicePixelRatioF()
    ):
        return
    cover = _WorkspaceCover(window, full, window.rect())
    cover.interrupted = interrupted
    cover.previous_content = content
    cover.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
    _keep_toolbar_live(cover, old, _panel_rects(window, docks))
    cover.show()
    cover.raise_()
    # 等一下再開始：讓 Qt 排好版面、讓資料夾外框（FolderOutline）重新量好分頁位置，再拍新畫面
    QTimer.singleShot(
        SETTLE_MS,
        cover,
        lambda: _run_panels(window, ctx, docks, full, old, old_cards, cover, radius, canvas_color),
    )


def blank_card(
    pixmap: QPixmap,
    tab_height: int,
    *,
    radius: float = 0.0,
    canvas: QRect | None = None,
    canvas_color: QColor | None = None,
) -> QPixmap:
    """把面板區域圖裡「卡片的內容」擦掉，只留分頁列和外框。

    變形的面板，外框先移動到位、內容等外框到了才從後面慢慢出來，所以移動期間的舊圖不能帶著內容。
    卡片底色取「靠近邊框內側那一圈」出現最多次的顏色（不是單一個點：單點碰到按鈕就會取到強調色）。"""
    import numpy as np
    from PySide6.QtGui import QImage

    out = QPixmap(pixmap)
    if canvas is not None and canvas_color is not None and not canvas.isEmpty():
        # Use the actual canvas surface. A generic box extends into its
        # margins and paints over the antialiased viewport corners.
        dpr = pixmap.devicePixelRatio()
        inset = 1.0 / dpr
        interior = QRectF(canvas).adjusted(inset, inset, -inset, -inset)
        _paint_card_interior(
            out, interior, inset_radius(radius, CANVAS_CORNER_GAP + inset), canvas_color
        )
        return out
    dpr = pixmap.devicePixelRatio()
    w, h = round(pixmap.width() / dpr), round(pixmap.height() / dpr)
    top = tab_height + CARD_INSET
    if w <= 2 * CARD_INSET + 2 or h <= top + CARD_INSET + 2:
        return out
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB32)
    raw = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.sizeInBytes())
    arr = raw.reshape(image.height(), image.bytesPerLine() // 4, 4)[:, : image.width(), :]
    ring = round((CARD_INSET + 8) * dpr)  # 邊框內側 14 像素那一圈
    t = round(top * dpr)
    samples = np.concatenate(
        [
            arr[t : t + ring, ring:-ring].reshape(-1, 4),  # 上緣內側
            arr[-ring * 2 : -ring, ring:-ring].reshape(-1, 4),  # 下緣內側
            arr[t:-ring, ring : ring * 2].reshape(-1, 4),  # 左緣內側
            arr[t:-ring, -ring * 2 : -ring].reshape(-1, 4),  # 右緣內側
        ]
    )
    if samples.size == 0:
        return out
    # 把 BGRA 當作單一數字排序，保留原本的同票色彩順序，但不用逐列比對四個欄位。
    colors, counts = np.unique(samples.view(">u4").ravel(), return_counts=True)
    bgra = int(colors[int(counts.argmax())])
    b, g, r = bgra >> 24, (bgra >> 16) & 255, (bgra >> 8) & 255
    _paint_card_interior(
        out,
        QRectF(CARD_INSET, top, w - 2 * CARD_INSET, h - top - CARD_INSET),
        inset_radius(radius, CARD_INSET - DOCK_STROKE_INSET),
        QColor(int(r), int(g), int(b)),
    )
    return out


def _paint_card_interior(pixmap: QPixmap, rect: QRectF, radius: float, color: QColor) -> None:
    if rect.isEmpty():
        return
    painter = QPainter(pixmap)
    if radius > 0:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        radius = min(radius, rect.width() / 2, rect.height() / 2)
        painter.drawRoundedRect(rect, radius, radius)
    else:
        painter.fillRect(rect, color)
    painter.end()


def base_color(window: QWidget, ctx: AppContext | None):
    """視窗的底色：設計權杖 color.bg（QPalette 的 Window 在這個程式裡是黑的，不能用）。"""
    theme = ctx.services.get("theme") if ctx is not None else None
    tokens = getattr(theme, "tokens", None)
    if tokens:
        return QColor(tokens["color.bg"])
    return window.palette().window().color()


def grab_window(window: QWidget, ctx: AppContext | None = None) -> QPixmap:
    """先填入主題底色再拍下整個視窗，避免不透明元件沒畫到的地方變成黑色方塊。"""
    dpr = window.devicePixelRatioF()
    pixmap = QPixmap(window.size() * dpr)
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(base_color(window, ctx))
    window.render(pixmap)
    return pixmap


def fill_regions(pixmap: QPixmap, rects, color) -> None:
    """把圖上的幾塊矩形（邏輯座標）塗成 color。"""
    painter = QPainter(pixmap)
    for rect in rects:
        painter.fillRect(rect, color)
    painter.end()


def _pixel_rect(rect: QRect, dpr: float) -> QRect:
    """依 Qt 的規則分別換算左右、上下邊界。半個像素時 Python round 會捨到偶數。"""
    one = QPoint(1, 1)
    return QRect(rect.topLeft() * dpr, (rect.bottomRight() + one) * dpr - one)


def grab_clear(widget: QWidget) -> QPixmap:
    """拍下元件的範圍，沒畫到的地方是透明的（不是黑的）。

    QWidget.grab() 只有在元件「不是不透明」的時候才會先把圖填成透明；面板區域（QtAds 的 DockArea）
    設了不透明繪製，沒有先填，圓角外面與半透明玻璃底下沒畫到的像素就是黑的。切換工作區時，
    剛打開的面板（還沒畫過）拍出來整塊黑，就在轉場的畫面上露出黑色方塊（實測：分析 → 電路）。
    自己先建一張透明的圖再 render 進去，不管元件怎麼設都一樣。"""
    dpr = widget.devicePixelRatioF()
    # 非整數縮放時，單獨從 (0, 0) 畫面板會改變每個子元件落在實體像素上的位置。
    # 只畫該面板的範圍，但保留它在整個視窗中的座標，讓文字在過場結束時不跳動。
    source = widget.window() if widget.isVisible() and not dpr.is_integer() else widget
    rect = QRect(widget.mapTo(source, QPoint()), widget.size())
    # 例如 125% 每四個邏輯像素會回到整數邊界。保留這段餘數，直接用整數
    # 座標繪製，避免反算浮點位移後，半像素因精度誤差落在錯的那一側。
    period = dpr.as_integer_ratio()[1]
    offset = QPoint(max(0, rect.x()) % period, max(0, rect.y()) % period)
    pad = offset * dpr
    size = _pixel_rect(rect, dpr).size()
    pixmap = QPixmap(size.width() + pad.x(), size.height() + pad.y())
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    source.render(pixmap, offset, QRegion(rect))
    return pixmap if pad.isNull() else pixmap.copy(QRect(pad, size))


def _crop(pixmap: QPixmap, rect: QRect) -> QPixmap:
    dpr = pixmap.devicePixelRatio()
    out = pixmap.copy(_pixel_rect(rect, dpr))
    out.setDevicePixelRatio(dpr)
    return out


def _run_panels(
    window: QWidget,
    ctx: AppContext,
    docks,
    full: QPixmap,
    old,
    old_cards,
    cover,
    radius: float,
    canvas_color: QColor,
    last: dict[str, QRect] | None = None,
    attempt: int = 0,
) -> None:
    pending = False
    layer = None
    try:
        if cover.parent() is None:  # 這段等待期間又切換了一次：舊的蓋板已經被收掉
            return
        if (
            not window.isVisible()
            or full.deviceIndependentSize().toSize() != window.size()
            or full.devicePixelRatio() != window.devicePixelRatioF()
        ):
            return
        prof = profile(ctx)
        areas = _panel_areas(window, docks)
        new = _panel_rects(window, docks)
        if new != last and attempt < SETTLE_MAX_TRIES:
            # 版面還在調整（例如程式在切換之後才依比例改各面板大小）：拍太早，結束時真正的面板會
            # 和圖不一樣而「跳一下」。連續兩次量到一樣，才開始拍新畫面
            QTimer.singleShot(
                SETTLE_POLL_MS,
                cover,
                lambda: _run_panels(
                    window,
                    ctx,
                    docks,
                    full,
                    old,
                    old_cards,
                    cover,
                    radius,
                    canvas_color,
                    new,
                    attempt + 1,
                ),
            )
            pending = True
            return
        bounds = window.rect()
        if prof is None:
            return
        # 三段若各用一次完整響應時間，內容要等一秒才開始淡入。
        prof = replace(prof, response=prof.response / WORKSPACE_PHASES)
        # 和等待排版時的遮罩採同一個判斷，不能因一格底邊差異把整條功能區淡出再淡入。
        toolbar = _live_toolbar(old, new)
        if toolbar is not None and toolbar != old["app.toolbar"]:
            old = {**old, "app.toolbar": toolbar}
        if isinstance(cover, _WorkspaceCover) and (
            cover.interrupted
            or (
                old == new
                and cover.previous_content is not None
                and cover.previous_content != _workspace_content(ctx, docks, new)
            )
        ):
            # 中斷時不能按舊目標的座標裁切；位置相同但面板內容或主題改變時也只需交叉淡入。
            # 真正相同的畫面不再拍照、不播放。
            cover.hide()
            incoming = _Sprite(grab_window(window, ctx), bounds, "new")
            incoming.start_morph_in(replace(prof, full=False), bounds, bounds)
            layer = _TransitionLayer(window, full)
            _keep_toolbar_live(layer, old, new)
            layer.sprites.append(incoming)
            layer.play()
            return
        changed = {pid for pid, rect in new.items() if old.get(pid) != rect}
        # 移動範圍內原本就要塗成主題底色。把固定面板挖空，便不必先把整個視窗
        # 重畫一遍再塗掉，也不用在每個真實面板上安裝透明效果。
        incoming_region = QRegion()
        for pid in changed:
            incoming_region |= new[pid]
        region = QRegion(incoming_region)
        for pid, rect in old.items():
            if new.get(pid) != rect:
                region |= rect
        region = QRegion(region.boundingRect().intersected(bounds))
        for pid, rect in new.items():
            if pid not in changed:
                region -= rect
        if region.isEmpty():
            return
        dpr = window.devicePixelRatioF()
        background = QPixmap(window.size() * dpr)
        background.setDevicePixelRatio(dpr)
        color = base_color(window, ctx)
        background.fill(color)
        # 尺寸已穩定。取下舊畫面，讓圖表在下面這次同步取圖時才畫最終大小。
        # 同一輪事件內會把過場圖層蓋回去，螢幕不會先顯示新版面。
        cover.hide()
        if not dpr.is_integer() and len(changed) > 1 and not incoming_region.isEmpty():
            # 共用過場的底圖當暫存，只畫新位置一次。每個面板都沿用視窗的像素
            # 座標，且不必為每張快照重走一次視窗的繪製流程。
            window.render(background, incoming_region.boundingRect().topLeft(), incoming_region)
            new_crops = {pid: _crop(background, new[pid]) for pid in changed}
            background.fill(color)
        else:
            new_crops = {pid: grab_clear(areas[pid]) for pid in changed}
        layer = _TransitionLayer(window, background)
        layer.setMask(region)
        vacating = any(pid not in new for pid in old)  # 這次切換有面板消失：先讓位，再填空間
        frames: dict[str, tuple[_Sprite, int]] = {}
        for pid, rect in old.items():
            target = new.get(pid)
            if target is not None and target == rect:
                continue  # 沒變的面板由原本的元件直接顯示
            original = crop = _crop(full, rect)
            tab_height, canvas = old_cards.get(pid, (0, None))
            if target is not None and prof.full:
                crop = blank_card(
                    crop, tab_height, radius=radius, canvas=canvas, canvas_color=canvas_color
                )
            sprite = _Sprite(crop, rect, "old", source_size=rect.size())
            if target is None:
                edge = attached_edge(rect, bounds)
                sprite.start(prof, rect, exit_to=_exit_rect(rect, bounds, edge))
            else:
                sprite.start(prof, target, vacating=vacating)
                if prof.full:
                    body = canvas or QRect(QPoint(), rect.size()).adjusted(
                        CARD_INSET, tab_height + CARD_INSET, -CARD_INSET, -CARD_INSET
                    )
                    sprite.fade_body(original, body)
                if prof.full and tab_height:
                    frames[pid] = sprite, tab_height
            layer.sprites.append(sprite)
        for pid in changed:
            rect, was = new[pid], old.get(pid)
            sprite = _Sprite(new_crops[pid], rect, "new", source_size=rect.size())
            if was is None:
                dx, dy = _rise_from(attached_edge(rect, bounds))
                sprite.rect = QRect(rect)
                sprite.start_appear(prof, rect, dx, dy)
            else:
                sprite.start_morph_in(prof, was, rect, vacating=vacating)
                if pid in frames:
                    frame, old_height = frames[pid]
                    new_height = areas[pid].height() - docks[pid].height()
                    # 連同分頁底下的外框線一起換，不能讓它在移動時淡掉。
                    height = min(rect.height(), max(old_height, new_height) + CARD_INSET)
                    layer.tab_frames[sprite] = (frame, height)
            layer.sprites.append(sprite)

        layer.play()
    except RuntimeError:
        # 視窗關閉或 QtAds 正好重建了面板，別留下沒機會開始播放的圖層。
        if layer is not None:
            with contextlib.suppress(RuntimeError):
                layer.finish()
    finally:
        if not pending:
            with contextlib.suppress(RuntimeError):
                cover.hide()
                cover.setParent(None)
                cover.deleteLater()


# ── 各種「切換」的接法 ───────────────────────────────────────────────────────
class MotionStackedLayout(QStackedLayout):
    """換頁時，新頁浮現、舊頁離開。其他行為和 QStackedLayout 完全一樣。"""

    def __init__(self, parent: QWidget | None, ctx: AppContext) -> None:
        super().__init__(parent)
        self._ctx = ctx

    def setCurrentIndex(self, index: int) -> None:
        old_index, old = self.currentIndex(), self.currentWidget()
        super().setCurrentIndex(index)
        if index != old_index:
            switch(old, self.currentWidget(), self._ctx, 1 if index > old_index else -1)

    def setCurrentWidget(self, widget: QWidget) -> None:
        self.setCurrentIndex(self.indexOf(widget))


def motion_tabs(tabs: QTabWidget, ctx: AppContext) -> None:
    """QTabWidget 換分頁時，新頁浮現、舊頁離開。"""
    last = {"index": tabs.currentIndex()}

    def changed(index: int) -> None:
        old_index, last["index"] = last["index"], index
        switch(tabs.widget(old_index), tabs.widget(index), ctx, 1 if index > old_index else -1)

    tabs.currentChanged.connect(changed)


REVEAL_DELAY = 0.06  # 內容等頁籤與外框到位這麼久（秒），才開始從後面出來
REVEAL_SPEED = 0.9  # 內容淡入的快慢（響應時間的倍數）：比外框慢，是「慢慢出來」


def _transition_active(window: QWidget | None) -> bool:
    """整個視窗正在換主題、或切換工作區：那邊有自己的過場，這裡不要重複淡入。"""
    if window is None:
        return False
    if id(window) in _CROSSFADING:
        return True
    return bool(
        window.findChildren(_Ghost, options=Qt.FindChildOption.FindDirectChildrenOnly)
        or window.findChildren(_TransitionLayer, options=Qt.FindChildOption.FindDirectChildrenOnly)
    )


def reveal_content(widget: QWidget, ctx: AppContext, delay_s: float = REVEAL_DELAY) -> None:
    """頁籤的內容從後面慢慢出來：原地不動，只有透明度，頁籤與外框不受影響。

    等一小段時間再開始，期間內容先保持透明，不會先閃出完整樣子。再被呼叫（連按、連切）時
    從畫面上現在的透明度接著走。「減少」一樣是淡入（沒有位移與縮放本來就沒有），「關」直接顯示。"""
    prof = profile(ctx)
    if prof is None or not widget.isVisible() or _transition_active(widget.window()):
        return
    m = Motion.of(widget, prof)
    if not m.active:
        m.jump(opacity=0.0)
        m.hold()
    spring = m.springs["opacity"]
    spring.response = prof.response * REVEAL_SPEED

    def go() -> None:
        with contextlib.suppress(RuntimeError):  # 內容在等待期間被刪掉了
            m.springs["opacity"].response = prof.response * REVEAL_SPEED
            m.to(opacity=1.0)

    if delay_s <= 0:
        go()
    else:
        QTimer.singleShot(round(delay_s * 1000), go)


class _RevealFilter(QObject):
    """裝在每個頁籤的內容上：內容被顯示出來（切換分頁、開啟面板、切換工作區後出現）就淡入。"""

    def __init__(self, widget: QWidget, ctx: AppContext, dock) -> None:
        super().__init__(widget)
        self._ctx = ctx
        self._dock = dock
        widget.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.Show
            and isinstance(obj, QWidget)
            and not event.spontaneous()
        ):
            try:
                area = self._dock.dockAreaWidget()
                tab_switch = area is not None and area.dockWidgetsCount() > 1
            except RuntimeError:
                tab_switch = False
            if not tab_switch:  # 同區域的頁籤由 FolderOutline 使用與功能區相同的 switch 動畫
                reveal_content(obj, self._ctx)
        return False


def install_content_reveal(dock, ctx: AppContext) -> None:
    """頁籤（CDockWidget）的底層：所有面板都由 DockingHost._fill_dock 放進去，在那裡呼叫一次，
    每個頁籤（含外掛的面板）就都有「內容從後面慢慢出來」。"""
    widget = dock.widget()
    if widget is not None:
        _RevealFilter(widget, ctx, dock)


class MotionDialog(QDialog):
    """對話框：顯示時從下方升起並淡入，關閉時沿原路退回去（進出同一條路徑）。

    視窗不能縮放或模糊（那是作業系統的視窗），所以只用位置（Y 彈簧）與整體透明度。
    有 `ctx` 屬性的子類別才會動；沒有就維持原本直接顯示、直接關閉。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        release_when_closed(self)
        self._least_height = 0

    def _motion_profile(self) -> Profile | None:
        ctx = getattr(self, "ctx", None)
        return profile(ctx) if ctx is not None else None

    def event(self, event) -> bool:
        handled = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and self.isVisible():
            self._fit_text()  # 說明換了一段、多了錯誤訊息
        return handled

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.isVisible() and event.size().width() != event.oldSize().width():
            self._fit_text()

    def _room(self) -> int:
        """螢幕放得下的高度。"""
        return self.screen().availableGeometry().height() - DIALOG_SCREEN_MARGIN

    def _fit_text(self) -> None:
        """視窗至少要高到放得下所有會換行的文字。

        Qt 算視窗的最小尺寸時不管換行，大字級多出來的那幾行會被切掉，旁邊的欄位也會疊在一起。"""
        layout = self.layout()
        if layout is None:
            return
        needed = max(self._least_height, layout.totalMinimumSize().height())
        if layout.hasHeightForWidth():
            text = layout.totalMinimumHeightForWidth(self.width())
            needed = max(needed, min(text, self._room()))
        self.setMinimumHeight(needed)

    def showEvent(self, event) -> None:
        self._least_height = self._least_height or self.minimumHeight()  # 子類別自己設的要保留
        self._fit_text()  # 先決定大小，父類別才會放在主視窗正中間
        if self.height() > self._room():  # 比螢幕高的話，最下面的按鈕按不到
            self.resize(self.width(), self._room())
        super().showEvent(event)
        self._start_motion(entering=True)

    def done(self, result: int) -> None:
        prof = self._motion_profile()
        if prof is None or not self.isVisible() or getattr(self, "_closing", False):
            self._restore()
            super().done(result)
            return
        self._closing = True
        self._start_motion(entering=False, then=lambda: self._finish_close(result))

    def _finish_close(self, result: int) -> None:
        self._closing = False
        self._restore()
        QDialog.done(self, result)

    def _restore(self) -> None:
        base = getattr(self, "_motion_base", None)
        self.setWindowOpacity(1.0)
        if base is not None and self.pos() != base:
            self.move(base)

    def _start_motion(self, *, entering: bool, then: Callable[[], None] | None = None) -> None:
        prof = self._motion_profile()
        if prof is None:
            if then is not None:
                then()
            return
        state = getattr(self, "_motion_state", None)
        if state is None:
            kw = {"damping": prof.damping, "response": prof.response}
            opacity, rise = Spring1D(1.0, eps=2e-3, **kw), Spring1D(0.0, eps=0.05, **kw)
            self._motion_state = (opacity, rise)
            self._motion_ticker = Ticker(self, self._motion_tick)
        opacity, rise = self._motion_state
        opacity.damping = rise.damping = prof.damping
        opacity.response = rise.response = prof.response
        if entering:
            self._motion_base = self.pos()
            opacity.jump(0.0)
            rise.jump(RISE_PX if prof.full else 0.0)
            opacity.retarget(1.0)
            rise.retarget(0.0)
        else:  # 退場：沿原路退回（往下），透明度回 0；從目前的值接著走
            opacity.retarget(0.0)
            rise.retarget(RISE_PX if prof.full else 0.0)
        self._motion_then = then
        self._motion_tick(0.0)
        self._motion_ticker.start()

    def _motion_tick(self, dt: float) -> bool:
        opacity, rise = self._motion_state
        opacity.step(dt)
        rise.step(dt)
        base = getattr(self, "_motion_base", None)
        self.setWindowOpacity(max(0.0, min(1.0, opacity.value)))
        if base is not None:
            self.move(base.x(), base.y() + round(rise.value))
        if opacity.settled and rise.settled:
            then, self._motion_then = getattr(self, "_motion_then", None), None
            if then is not None:
                then()
            return False
        return True
