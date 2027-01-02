"""把 matplotlib 的 Figure 放進 Qt 視窗。每次換圖就換一個新的畫布，沒有殘留狀態。"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from matplotlib.artist import Artist
from matplotlib.backend_bases import MouseEvent
from matplotlib.backends.backend_agg import RendererAgg
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties, fontManager, get_font
from matplotlib.mathtext import MathTextParser
from mpl_toolkits.mplot3d import proj3d
from mpl_toolkits.mplot3d.axes3d import _Quaternion
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QImage, QPainter, QResizeEvent
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from qcs.app.spring import Spring1D
from qcs.core.viz import (
    BLOCH_DEFAULT_VIEW,
    bloch_roll,
    bloch_view,
    set_bloch_view,
    set_bloch_zoom,
)
from qcs.gui.metrics import space
from qcs.gui.motion import Ticker, _transition_active, gliding, workspace_layout_pending
from qcs.gui.widgets.rounded_tip import hide_tip, show_tip

MIN_DEG_PER_PX, MAX_DEG_PER_PX = 0.15, 1.5  # 球很小或很大時，每像素轉的角度不要太極端


def turned_view(
    view: tuple[float, float, float], axis: tuple[float, float, float], angle: float
) -> tuple[float, float, float]:
    """把視角（仰角, 方位角, 翻滾角，度）繞著「畫面座標」的 axis 再轉 angle 弧度。

    axis 是畫面座標：(1, 0, 0) 沿著視線（翻滾）、(0, 1, 0) 畫面的水平軸、(0, 0, 1) 畫面的垂直軸。
    用四元數相乘，所以不管現在轉到哪裡、翻滾了多少，「往右拖」永遠是繞畫面的垂直軸轉，
    沒有萬向鎖，也沒有「只能繞某一條軸」的限制。
    """
    q = _Quaternion.from_cardan_angles(*np.deg2rad(view))
    half = angle / 2.0
    dq = _Quaternion(math.cos(half), np.asarray(axis, dtype=float) * math.sin(half))
    elev, azim, roll = np.rad2deg((dq * q).as_cardan_angles())
    return float(elev), float(azim), float(roll)


@dataclass
class _Drag:
    """一次拖曳旋轉：按下時記住轉哪一顆球、球的位置與大小，之後每一步只看滑鼠移了多少。"""

    ax: object
    last: tuple[float, float]
    center: tuple[float, float]  # 球心在畫面上的位置（像素，y 向上）
    radius: float  # 球在畫面上的半徑（像素）


def sphere_on_screen(ax) -> tuple[tuple[float, float], float]:
    """3D 軸裡那顆單位球在畫面上的（球心, 半徑），單位是像素。

    球的輪廓是正圓、半徑不隨視角改變，所以量一次就好；直接投影垂直於視線的那個大圓，
    不去猜 matplotlib 內部怎麼縮放（放大倍率改了也不會錯）。
    """
    elev, azim = math.radians(ax.elev), math.radians(ax.azim)
    camera = np.array(
        [math.cos(elev) * math.cos(azim), math.cos(elev) * math.sin(azim), math.sin(elev)]
    )
    a = np.cross(camera, [0.0, 0.0, 1.0])
    a = a / np.linalg.norm(a) if np.linalg.norm(a) > 1e-6 else np.array([1.0, 0.0, 0.0])
    b = np.cross(camera, a)
    t = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    rim = np.outer(np.cos(t), a) + np.outer(np.sin(t), b)
    pts = np.vstack([np.zeros((1, 3)), rim])
    x, y, _ = proj3d.proj_transform(pts[:, 0], pts[:, 1], pts[:, 2], ax.get_proj())
    px = ax.transData.transform(np.column_stack([x, y]))
    center = px[0]
    return (float(center[0]), float(center[1])), float(
        np.linalg.norm(px[1:] - center, axis=1).max()
    )


# Matplotlib 的數學文字快取是每個繪圖器一份：畫布一換就重新解析 |0⟩ 這類標籤，
# 每次載入的字形都留在共用的字型物件上，不會清掉（issue #73）。所有畫布共用一個解析器就只解析一次
_MATH_PARSER = MathTextParser("path")  # 和 RendererAgg 自己建的同一種


class _Renderer(RendererAgg):
    """記住每種字型的上下高度。

    Matplotlib 每排一段文字，都要重新找一次字型檔、讀兩張字型表來算高度，一張直方圖排兩百多次，
    佔整張圖重畫時間的三成。高度只跟字型、字級、解析度有關，同一個繪圖器裡算一次就好。
    """

    def __init__(self, width: float, height: float, dpi: float) -> None:
        super().__init__(width, height, dpi)
        self.mathtext_parser = _MATH_PARSER
        self._heights: dict[FontProperties, tuple[float | None, float | None, float | None]] = {}

    def _get_font_height_metrics(self, prop: FontProperties):
        """Text._get_layout 會來問的（最小上高, 最小下深, 行距），單位是像素。算法和它自己的完全相同。"""
        found = self._heights.get(prop)
        if found is None:
            found = self._heights[prop.copy()] = self._read_heights(
                prop
            )  # prop 之後可能被改，存副本
        return found

    def _read_heights(self, prop: FontProperties):
        font = get_font(fontManager._find_fonts_by_props(prop))
        for name, gap, up, down in (
            ("OS/2", "sTypoLineGap", "sTypoAscender", "sTypoDescender"),
            ("hhea", "lineGap", "ascent", "descent"),
        ):
            table = font.get_sfnt_table(name)
            if table is not None:
                units = font.get_sfnt_table("head")["unitsPerEm"]
                scale = 1 / units * prop.get_size_in_points() * self.dpi / 72
                return table[up] * scale, -table[down] * scale, table[gap] * scale
        return None, None, None  # 沒有這些表的字型：交回給 Matplotlib 自己量


class _PanelCanvas(FigureCanvasQTAgg):
    """版面切換時只畫最後一次尺寸。收起來的圖表等真的需要畫面才更新。

    面板滑動時（畫布最大化、換版面比例）先沿用原本的圖，停下來才照新的大小重畫一次，再交叉淡入。
    整張重畫約 50 毫秒，每一格都畫的話，畫面一秒只剩十幾格。"""

    FADE_RESPONSE = 0.16

    _deferred = False
    _resize_from: QSize | None = None
    _still: QImage | None = None  # 滑動時沿用的圖；重畫之後淡出
    _backdrop = None  # 動畫中不會動的部分（draw_moving）；圖一有別的變化就作廢
    _moving: Callable[[], Sequence[Artist]] | None = None  # 下一次整張重畫要留下底圖時，哪些會動

    def __init__(self, figure: Figure) -> None:
        super().__init__(figure)
        self._still_opacity = Spring1D(1.0, response=self.FADE_RESPONSE, eps=0.01)
        self._ticker = Ticker(self, self._tick)

    def get_renderer(self) -> _Renderer:
        width, height = self.get_width_height(physical=True)
        key = width, height, self.figure.dpi
        if self._lastKey != key:
            self.renderer = _Renderer(*key)
            self._lastKey = key
        return self.renderer

    def wheelEvent(self, event) -> None:
        """滑鼠停在圖表上時，滾輪照樣捲動外面的面板。

        Matplotlib 一律把滾輪留在圖表裡，捲軸又是隱藏的，面板就捲不動了。
        真的用到滾輪的圖（3D 球的縮放）要自己接受 `guiEvent`。"""
        event.ignore()
        super().wheelEvent(event)

    def resizeEvent(self, event) -> None:
        # 要切回同一個工作區時，QtAds 會先套預設大小，再套使用者的欄寬。
        # Matplotlib 收到任何一次 resize 都會把整張圖標成過期。已有畫面時，
        # 先保留原本的繪圖緩衝，等到真正要顯示才通知它最後的尺寸。
        sliding = hasattr(self, "renderer") and gliding(self)
        if (
            self._resize_from is not None
            or sliding
            or (hasattr(self, "renderer") and _transition_active(self.window()))
        ):
            if self._resize_from is None:
                # 隱藏分頁重新出現時 oldSize 可能是無效尺寸，以圖表的實際大小為準。
                w, h = self.figure.bbox.size / self.device_pixel_ratio
                self._resize_from = QSize(round(w), round(h))
                self._still = None  # 前一次還在淡出就又開始滑：從現在的圖接著走
            if sliding and self._still is None:
                self._keep_picture()
            self.update()
            return
        super().resizeEvent(event)

    def _keep_picture(self) -> None:
        self._still = self._picture().copy()
        self._still_opacity.jump(1.0)
        self._still_opacity.retarget(0.0)
        self._ticker.start()

    def _picture(self) -> QImage:
        """繪圖緩衝現在的內容。和緩衝共用記憶體，要留著用就得另外複製。"""
        buffer = self.buffer_rgba()
        height, width = buffer.shape[:2]
        image = QImage(buffer, width, height, QImage.Format.Format_RGBA8888)
        image.setDevicePixelRatio(self.device_pixel_ratio)
        return image

    def _sliding(self) -> bool:
        """尺寸還沒通知 Matplotlib，而且面板還在滑。"""
        return self._resize_from is not None and gliding(self)

    def _tick(self, dt: float) -> bool:
        """面板滑動時等它停；停下來重畫之後，讓原本的圖淡出。"""
        if self._still is None or self.visibleRegion().isEmpty():
            self._still = None  # 藏起來或被擠出畫面，不會有繪圖事件：下次顯示時直接畫新的
            return False
        if self._resize_from is None:
            self._still_opacity.step(dt)
            if self._still_opacity.settled:
                self._still = None
        elif gliding(self):
            return True
        self.update()  # 停了（分割器不一定還會再改一次大小），或淡出的下一格
        return self._still is not None

    def draw_idle(self) -> None:
        # QtAds 重排時會連續改尺寸，甚至在面板隱藏前先改一次。此時排入
        # Matplotlib 的零延遲計時器，會在過場中途把看不到的圖也畫完。
        self._backdrop = self._moving = None
        self._deferred = (
            not self.isVisible() or _transition_active(self.window()) or self._sliding()
        )
        if self._deferred:
            self.update()
        else:
            super().draw_idle()

    def draw(self) -> None:
        self._backdrop, moving, self._moving = None, self._moving, None
        if self.width() <= 0 or self.height() <= 0:
            return  # 面板壓到最扁：沒有東西可畫，3D 座標軸還會出錯；有了大小會再整張重畫
        if moving is None:
            super().draw()
            return
        for artist in moving():
            artist.set_animated(True)  # 整張重畫時跳過它們，留下不會動的底圖
        try:
            super().draw()
        finally:
            for artist in moving():
                artist.set_animated(False)
        self._backdrop = self.copy_from_bbox(self.figure.bbox)
        self._draw_over(moving())

    def draw_moving(self, moving: Callable[[], Sequence[Artist]]) -> None:
        """動畫的一格：只重畫 moving() 給的東西（依繪製順序），其餘沿用第一格留下的底圖。

        兩顆布洛赫球整張重畫要 40 毫秒，動畫只剩每秒 20 格左右；會動的只有箭頭。
        這段期間圖上有別的變化時照常呼叫 draw_idle，下一次整張重畫就會留下新的底圖。"""
        if getattr(self, "_draw_pending", False):
            self._moving = moving  # 已經排定整張重畫：順便留下底圖
        elif (
            not self.isVisible()
            or self._resize_from is not None
            or _transition_active(self.window())
        ):
            self.draw_idle()
        elif self._backdrop is None:
            self._moving = moving
            self.draw()
        else:
            self.restore_region(self._backdrop)
            self._draw_over(moving())
            self.update()

    def _draw_over(self, artists: Sequence[Artist]) -> None:
        renderer = self.get_renderer()
        for artist in artists:
            project = getattr(artist, "do_3d_projection", None)
            if project is not None:
                project()  # 平常由 3D 座標軸在整張重畫時統一呼叫
            artist.draw(renderer)

    def paintEvent(self, event) -> None:
        # Qt 仍可能把中間尺寸的繪圖事件送到蓋板下。等取最後的快照再畫，
        # 省下捲軸出現或消失前那一次完整的 Matplotlib 繪製。
        if (self._deferred or self._resize_from is not None) and workspace_layout_pending(
            self.window()
        ):
            return
        if self._still is not None and self._sliding():
            self._paint_still(QPainter(self))
            return
        if self._resize_from is not None:
            old, self._resize_from = self._resize_from, None
            if old != self.size() or self.figure.stale:
                super().resizeEvent(QResizeEvent(self.size(), old))
            else:
                self._still = None  # 滑回原本的大小：圖沒有變，不用淡
        if self._deferred:
            self._deferred = False
            # QTAgg 在繪製前會處理待畫的要求，過場取快照時也會經過這裡。
            super().draw_idle()
        if self._still is None:
            super().paintEvent(event)
            return
        self._draw_idle()
        painter = QPainter(self)
        opacity = max(0.0, min(1.0, self._still_opacity.value))
        painter.setOpacity(1.0 - opacity)
        painter.drawImage(0, 0, self._picture())
        painter.setOpacity(opacity)
        self._paint_still(painter)

    def _paint_still(self, painter: QPainter) -> None:
        """原本的圖放在正中間：面板變大時維持原樣，變小時整張縮小，不拉長也不切掉。"""
        size = self._still.deviceIndependentSize()
        fit = min(self.width() / size.width(), self.height() / size.height(), 1.0)
        width, height = size.width() * fit, size.height() * fit
        left, top = round((self.width() - width) / 2), round((self.height() - height) / 2)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF(left, top, width, height), self._still)
        painter.end()


class FigureView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("FigureView")
        self.setProperty("qcsRole", "figure")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(
            space(None, 1.5), space(None, 1.5), space(None, 1.5), space(None, 1.5)
        )  # 讓出框線的位置，圖表才不會蓋住圓角
        self.canvas: FigureCanvasQTAgg | None = None
        self.figure: Figure | None = None
        self._drag: _Drag | None = None
        self._zoom = 1.0  # 所有球共用的縮放倍率；換圖時帶到新的圖
        self._zoom_drag: float | None = None  # 右鍵拖曳縮放：上次的 y

    def set_figure(self, fig: Figure, relayout=None) -> None:
        """relayout：圖的大小改變（視窗縮放）時要呼叫的函式 relayout(fig)，用來重新排版文字。"""
        if self.canvas is not None:
            self._layout.removeWidget(self.canvas)
            # 剛放進版面的畫布，Qt 稍後才讓它顯示。連續換圖時還沒輪到就拆下來，要先明確隱藏，
            # 不然輪到時它已經沒有父元件，會開成獨立的視窗，搶走主視窗的焦點
            self.canvas.hide()
            self.canvas.setParent(None)
            self.canvas.deleteLater()
        self.figure = fig
        if any(hasattr(ax, "view_init") for ax in fig.axes):
            set_bloch_zoom(fig, self._zoom)  # 重畫（改電路、換主題）不會讓球縮回預設大小
        # 螢幕上的圖表背景透明，才看得到外面的圓角框（匯出另外重畫，不受影響）
        fig.patch.set_alpha(0)
        for ax in fig.axes:
            ax.patch.set_alpha(0)
        self.canvas = _PanelCanvas(fig)
        self.canvas.setStyleSheet("background: transparent;")
        # 畫布依可用空間縮放，不用圖本身的尺寸撐開面板；否則面板比視窗高，
        # 下半部（橫軸）要往下捲才看得到（而且捲軸已隱藏）
        self.canvas.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.canvas.setMinimumSize(0, 0)
        self._layout.addWidget(self.canvas)
        if relayout is not None:
            # 畫布大小一變，圖的大小就跟著變；文字用「點」定位，所以要依新的大小重新排版
            def on_resize(_event) -> None:
                relayout(fig)

            self.canvas.mpl_connect("resize_event", on_resize)
        self.canvas.draw_idle()

    def set_tips(
        self, tip_for: Callable[[MouseEvent], tuple[str, str] | None], tokens: Mapping[str, Any]
    ) -> None:
        """滑鼠指著圖上的東西時顯示 tip_for(event) 給的（標題, 內文），給 None 就收起來。

        換了圖要再設一次。"""

        def follow(event) -> None:
            tip = tip_for(event)
            if tip is None:
                hide_tip()
            else:
                show_tip(tip[1], QCursor.pos(), tokens, title=tip[0])

        self.canvas.mpl_connect("motion_notify_event", follow)
        self.canvas.mpl_connect("figure_leave_event", lambda _event: hide_tip())

    # ── 3D 球的視角：多顆球同步、重設 ──────────────────────
    DEFAULT_VIEW = BLOCH_DEFAULT_VIEW  # （仰角, 方位角）

    def _axes3d(self) -> list:
        return list(self.figure.axes) if self.figure is not None else []

    def enable_rotation(self) -> None:
        """自己處理左鍵拖曳旋轉（取代 matplotlib 內建的軌跡球）。

        內建的軌跡球轉多快取決於你抓球的哪個位置（實測同樣拖 30 像素，抓中心約 1.0°／像素，
        抓右側往右 1.7、抓下緣往下只有 0.3），而且每次拖曳都會混進一點翻滾，球會歪。
        這裡改成真正自由的軌跡球：每像素轉的角度固定（球上的點跟著滑鼠走）、各方向一樣；
        往右拖永遠是繞畫面的垂直軸、往上拖永遠是繞畫面的水平軸，所以可以轉向任何方向，
        不會被卡在某一條軸上（不像轉盤式那樣 z 軸固定直立）。
        轉法只由「有沒有按住 Shift」決定，和滑鼠按在球的哪裡完全無關：一般拖曳是自由旋轉，
        Shift＋拖曳是繞視線方向翻滾（滑鼠繞著球心轉幾度，球就轉幾度）。
        （曾經做成「按在球的邊緣就變成翻滾」，結果在邊緣、甚至球外面的空白處按下去，
        往徑向拖幾乎不會轉，使用者就覺得「某個方向阻尼特別強」。）所有球永遠同一個視角。
        右鍵縮放、中鍵平移仍然是 matplotlib 的。
        """
        if self.canvas is None:
            return
        for ax in self._axes3d():
            if hasattr(ax, "mouse_init"):
                # 旋轉、縮放都自己處理（所有球同步）：matplotlib 的滑鼠縮放與平移是每個軸各做各的，
                # 兩顆球會變得不一樣大、位置也對不齊
                ax.mouse_init(rotate_btn=[], pan_btn=[], zoom_btn=[])
        self._drag = None
        self.canvas.mpl_connect("button_press_event", self._rotate_press)
        self.canvas.mpl_connect("motion_notify_event", self._rotate_move)
        self.canvas.mpl_connect("button_release_event", self._rotate_release)
        self.canvas.mpl_connect("scroll_event", self._scroll_zoom)

    ZOOM_STEP = 1.1  # 滾輪每一格
    ZOOM_PER_PX = 0.01  # 右鍵拖曳：每像素

    def zoom(self) -> float:
        return self._zoom

    def set_zoom(self, factor: float) -> None:
        if self.figure is None:
            return
        self._zoom = set_bloch_zoom(self.figure, factor)
        if self.canvas is not None:
            self.canvas.draw_idle()

    def _scroll_zoom(self, event) -> None:
        if self.figure is None or not any(hasattr(a, "view_init") for a in self.figure.axes):
            return
        self.set_zoom(self._zoom * self.ZOOM_STEP ** float(event.step))
        if event.guiEvent is not None:
            event.guiEvent.accept()  # 拿去縮放了，外面的面板不要跟著捲

    def _rotate_press(self, event) -> None:
        self._drag = None
        self._zoom_drag = float(event.y) if event.button == 3 and event.y is not None else None
        if event.button != 1 or event.x is None:
            return
        spheres = [ax for ax in self._axes3d() if hasattr(ax, "elev")]
        if not spheres:
            return
        # 按在哪一顆球上：離球心最近的那顆（每顆球的繪圖區比它自己那一格大，會互相重疊）
        geometry = [(ax, *sphere_on_screen(ax)) for ax in spheres]
        ax, center, radius = min(
            geometry, key=lambda g: math.hypot(event.x - g[1][0], event.y - g[1][1])
        )
        self._drag = _Drag(ax, (event.x, event.y), center, radius)

    @staticmethod
    def _shift_held(event) -> bool:
        """有沒有按住 Shift（先看 matplotlib 事件，再問 Qt：兩邊的判斷不一定同步）。"""
        if event.key is not None and "shift" in str(event.key):
            return True
        return bool(QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    def _rotate_move(self, event) -> None:
        if self._zoom_drag is not None and event.y is not None:
            dy = float(event.y) - self._zoom_drag
            self._zoom_drag = float(event.y)
            self.set_zoom(self._zoom * math.exp(dy * self.ZOOM_PER_PX))  # 往上拖放大
            return
        drag = self._drag
        if drag is None or event.x is None:
            return
        if event.buttons is not None and 1 not in event.buttons:
            self._drag = None  # 放開的訊息漏掉了（例如視窗失去焦點）：結束這次拖曳
            return
        dx, dy = event.x - drag.last[0], event.y - drag.last[1]
        if dx == 0 and dy == 0:
            return
        ax = drag.ax
        view = (float(ax.elev), float(ax.azim), float(ax.roll))
        if self._shift_held(event):
            # 滑鼠繞著球心轉了多少，球就繞視線方向轉多少（逆時針為正）
            before = math.atan2(drag.last[1] - drag.center[1], drag.last[0] - drag.center[0])
            after = math.atan2(event.y - drag.center[1], event.x - drag.center[0])
            turn = (after - before + math.pi) % (2 * math.pi) - math.pi
            elev, azim, roll = turned_view(view, (1.0, 0.0, 0.0), turn)
        else:
            rate = min(
                max(1.0 / drag.radius, math.radians(MIN_DEG_PER_PX)), math.radians(MAX_DEG_PER_PX)
            )
            distance = math.hypot(dx, dy)
            # 往右拖（dx>0）：繞畫面垂直軸；往上拖（dy>0）：繞畫面水平軸（符號由實測的螢幕位移決定）
            axis = (0.0, -dy / distance, dx / distance)
            elev, azim, roll = turned_view(view, axis, distance * rate)
        drag.last = (event.x, event.y)
        set_bloch_view(self.figure, elev, azim, roll)  # 所有球同一個視角，並重算前後半球的深淺
        self.canvas.draw_idle()

    def _rotate_release(self, _event) -> None:
        self._drag = None
        self._zoom_drag = None

    def current_view(self) -> tuple[float, float] | None:
        """目前的視角（第一顆球）；沒有 3D 球就是 None。"""
        return bloch_view(self.figure) if self.figure is not None else None

    def current_roll(self) -> float:
        """目前的翻滾角（繞著視線方向，度）；拖曳旋轉之後可能不是 0。"""
        return bloch_roll(self.figure) if self.figure is not None else 0.0

    def set_view(self, elev: float, azim: float, roll: float = 0.0) -> None:
        if self.figure is None:
            return
        set_bloch_view(self.figure, elev, azim, roll)
        if self.canvas is not None:
            self.canvas.draw_idle()

    def reset_view(self) -> None:
        self._zoom = 1.0
        if self.figure is not None:
            set_bloch_zoom(self.figure, 1.0)
        self.set_view(*self.DEFAULT_VIEW)
