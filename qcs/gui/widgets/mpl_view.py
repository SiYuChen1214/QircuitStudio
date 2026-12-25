"""把 matplotlib 的 Figure 放進 Qt 視窗。每次換圖就換一個新的畫布，沒有殘留狀態。"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from mpl_toolkits.mplot3d import proj3d
from mpl_toolkits.mplot3d.axes3d import _Quaternion
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QGuiApplication, QResizeEvent
from PySide6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from qcs.core.viz import (
    BLOCH_DEFAULT_VIEW,
    bloch_roll,
    bloch_view,
    set_bloch_view,
    set_bloch_zoom,
)
from qcs.gui.metrics import space
from qcs.gui.motion import _transition_active, workspace_layout_pending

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


class ChartCanvas(FigureCanvasQTAgg):
    """滑鼠停在圖表上時，滾輪照樣捲動外面的面板。

    Matplotlib 會把滾輪留在圖表裡。捲軸是隱藏的，面板就捲不動了。
    真的用到滾輪的圖（3D 球的縮放）要自己接受 `guiEvent`。
    """

    def wheelEvent(self, event) -> None:
        event.ignore()
        super().wheelEvent(event)


class _PanelCanvas(ChartCanvas):
    """版面切換時只畫最後一次尺寸。收起來的圖表等真的需要畫面才更新。"""

    _deferred = False
    _resize_from: QSize | None = None

    def resizeEvent(self, event) -> None:
        # 要切回同一個工作區時，QtAds 會先套預設大小，再套使用者的欄寬。
        # Matplotlib 收到任何一次 resize 都會把整張圖標成過期。已有畫面時，
        # 先保留原本的繪圖緩衝，等到真正要顯示才通知它最後的尺寸。
        if self._resize_from is not None or (
            hasattr(self, "renderer") and _transition_active(self.window())
        ):
            if self._resize_from is None:
                # 隱藏分頁重新出現時 oldSize 可能是無效尺寸，以圖表的實際大小為準。
                w, h = self.figure.bbox.size / self.device_pixel_ratio
                self._resize_from = QSize(round(w), round(h))
            self.update()
            return
        super().resizeEvent(event)

    def draw_idle(self) -> None:
        # QtAds 重排時會連續改尺寸，甚至在面板隱藏前先改一次。此時排入
        # Matplotlib 的零延遲計時器，會在過場中途把看不到的圖也畫完。
        self._deferred = not self.isVisible() or _transition_active(self.window())
        if self._deferred:
            self.update()
        else:
            super().draw_idle()

    def paintEvent(self, event) -> None:
        # Qt 仍可能把中間尺寸的繪圖事件送到蓋板下。等取最後的快照再畫，
        # 省下捲軸出現或消失前那一次完整的 Matplotlib 繪製。
        if (self._deferred or self._resize_from is not None) and workspace_layout_pending(
            self.window()
        ):
            return
        if self._resize_from is not None:
            old, self._resize_from = self._resize_from, None
            if old != self.size() or self.figure.stale:
                super().resizeEvent(QResizeEvent(self.size(), old))
        if self._deferred:
            self._deferred = False
            # QTAgg 在繪製前會處理待畫的要求，過場取快照時也會經過這裡。
            super().draw_idle()
        super().paintEvent(event)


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
