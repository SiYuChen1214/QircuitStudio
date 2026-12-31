"""面板停靠：QtAds 的包裝。

- 每個 PanelSpec 變成一個 CDockWidget（objectName = 面板 id，QtAds 靠它還原版面）。
- 版面存成 JSON（base64 的 QtAds 狀態＋視窗幾何），放在 data\\workspaces\\。
- 這一層同時是第 3 階段「工作區」的基礎：QtAds 的 perspective 也從這裡操作。
"""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import re
from pathlib import Path
from typing import Any, ClassVar

import PySide6QtAds as ads  # noqa: N813 - 慣例上 QtAds 都簡稱 ads
from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QEvent,
    QObject,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMainWindow, QMenu, QSplitter, QWidget

from qcs.app.commands import Command
from qcs.app.context import AppContext
from qcs.app.panels import PanelSpec
from qcs.app.settings import write_json
from qcs.app.workspaces import ALL_PANELS
from qcs.gui.corners import (
    CANVAS_DOCK_MARGIN,
    DOCK_MARGIN,
    DOCK_STROKE_INSET,
    align_line,
    corner_arc,
    device_width,
)
from qcs.gui.docking.saved_layout import matching_layout, splitters_for
from qcs.gui.docking.tab_drag import TabDragPreview
from qcs.gui.motion import _transition_active, install_content_reveal, switch

TOOLBAR_MARGIN = 5  # 功能區卡片的內縮（要薄一點）
log = logging.getLogger(__name__)

LAYOUT_FORMAT_VERSION = 5
CENTER_PANEL_ID = "circuit.canvas"
SIDE_COLUMN_FLOOR = 282  # 左右欄縮小的下限：閘清單一排四個按鈕放得下

_AREAS = {
    "left": ads.LeftDockWidgetArea,
    "right": ads.RightDockWidgetArea,
    "bottom": ads.BottomDockWidgetArea,
    "top": ads.TopDockWidgetArea,
    "center": ads.CenterDockWidgetArea,
}


def parse_css_color(text: str):
    """把權杖裡的 `#rrggbb` 或 `rgba(r, g, b, 58%)` 轉成 QColor。"""
    from PySide6.QtGui import QColor

    m = re.fullmatch(r"rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)(%?)\s*\)", text.strip())
    if m is None:
        return QColor(text)
    alpha = float(m.group(4)) / (100.0 if m.group(5) else 1.0)
    return QColor(int(m.group(1)), int(m.group(2)), int(m.group(3)), round(255 * alpha))


TAB_INSET = 24  # 分頁離卡片左緣的距離：略大於卡片圓角＋內凹圓角，兩側的連接弧才畫得出來


def _cpp_id(widget) -> int:
    """這個元件在 C++ 那一端的位址：判斷「是不是同一個面板區域」用它，不要用 id(包裝物件)。

    PySide 的包裝物件會被換掉（QtAds 刪掉舊的面板區域、新物件用到同一個位址時尤其如此），
    id() 就一直在變；拿它判斷「換了沒」，每次都以為換了，就一直重新掛監看、重複接訊號，
    切換版面時訊號觸發的次數倍增，程式幾乎卡死。"""
    try:
        import shiboken6

        return int(shiboken6.getCppPointer(widget)[0])
    except (RuntimeError, TypeError, ImportError):
        return id(widget)


def _alive(widget) -> bool:
    """Qt 物件的 C++ 端是否還在（QtAds 重建區域時舊的會被刪掉）。"""
    try:
        widget.objectName()
        return True
    except RuntimeError:
        return False


def _area_of(dock):
    """面板現在所在的區域；拿到的是已失效的包裝物件（QtAds 刪掉舊區域、新區域用到同一個位址時
    PySide 會這樣給）就回傳 None，呼叫端當作「暫時沒有區域」略過，而不是丟出 RuntimeError。"""
    try:
        area = dock.dockAreaWidget() if dock is not None else None
    except RuntimeError:
        area = None
    if area is not None and not _alive(area):
        log.warning("面板 %s 的區域物件已失效，略過這次操作", dock.objectName())
        return None
    return area


def _title_bar(area):
    """區域的標題列。titleBar() 也可能拿到已失效的包裝物件（之前外框消失就是它）：
    改用 findChild 再找一次；都不行就回傳 None。

    呼叫端一定要把 area 存在區域變數裡，直到用完拿到的標題列（和 _tab_strip 拿到的分頁列）為止：
    PySide6-QtAds 的 titleBar()、tabBar() 會把傳回的物件登記成「呼叫它的那個包裝物件」的子物件，
    那個包裝物件一被回收，子物件就全部被標成「已刪除」（C++ 物件其實還在）。寫成
    _tab_strip(self.area) 的話，self.area 是暫時的包裝物件，這一行結束就被回收，拿到的分頁列
    下一行就不能用了（shiboken6.dump 實測：標題列的 parent 是區域，分頁列的 parent 是標題列）。"""
    # areaCreated 的訊號把新區域包成普通的 QWidget（沒有 titleBar 這個方法）時，直接寫 area.titleBar
    # 會在取得方法的那一行就丟 AttributeError（還原版面時每次建新區域都會碰到）：一律放進 try 裡
    for get in (lambda: area.titleBar(), lambda: area.findChild(ads.CDockAreaTitleBar)):
        try:
            bar = get()
        except (RuntimeError, AttributeError):
            continue
        if bar is not None and _alive(bar):
            return bar
    return None


def _tab_strip(area):
    """區域的分頁列（CDockAreaTabBar，分頁太多時可以左右捲）；拿不到就回傳 None。
    呼叫端要把 area 留在區域變數裡直到用完（原因見 _title_bar）。"""
    bar = _title_bar(area)
    if bar is None:
        return None
    for get in (lambda: bar.tabBar(), lambda: bar.findChild(ads.CDockAreaTabBar)):
        try:
            strip = get()
        except (RuntimeError, AttributeError):
            continue
        if strip is not None and _alive(strip):
            return strip
    return None


class FolderOutline(QWidget):
    """蓋在面板區域最上層的透明圖層，畫出「資料夾」輪廓：卡片外框和使用中分頁的外框是同一條線，
    分頁從卡片上緣凸起（上方兩角圓、和卡片連接處是小的內凹圓角）。

    放在最上層才不會被面板內容的底色蓋住；滑鼠事件穿透。分頁位置每次重畫時才量，
    所以分頁切換、改名、視窗縮放都不用另外處理，只要通知它重畫。

    外框有變化時，一定要連它底下的面板區域一起重畫（sync 的 area.update()）：這個圖層是透明的，
    畫新的線條時 Qt 不會替它擦掉舊的。以前拖動分頁時，頁籤與卡片連接處的小圓弧每移到一個新位置
    就多畫一次，舊的留在原地，卡片上緣就長出一排鋸齒狀的刻痕（放開滑鼠之後還在）。
    頁籤移動只會讓頁籤自己的範圍重畫，那條圓弧在範圍之外，所以還要監看每個頁籤的移動。"""

    SHOULDER_RATIO = 0.6  # 分頁與卡片相接的內凹圓角，比上方圓角小

    @property
    def area(self):
        """現在這個圖層所在的面板區域（永遠用「當下真正的父元件」）。

        不能記著建立當時傳進來的那個物件：QtAds 重新套用版面時會換掉面板區域，舊的 Python 物件
        就變成「已刪除」，之後任何一次重畫、移動都會丟出 RuntimeError 而跳出錯誤對話框。"""
        return self.parentWidget()

    def __init__(self, area, ctx: AppContext) -> None:
        super().__init__(area)
        self.ctx = ctx
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self._watched_tabs: set[int] = set()
        self._tab_drag = TabDragPreview(self, ctx.settings)
        self._signature: tuple | None = None
        self._attached: int | None = None
        self._paint_retries = 0
        self._sync_pending = False
        self._previous_dock = None
        self._attach()
        self.sync()

    def _attach(self) -> None:
        """監看目前的父元件（第一次、以及父元件換掉之後）。"""
        try:
            area = self.area
            if area is None or _cpp_id(area) == self._attached:
                return
            self._attached = _cpp_id(area)
            self._watched_tabs = set()
            self._signature = None
            self._previous_dock = area.currentDockWidget()
            # 只監看面板區域與（sync 裡的）各個頁籤，不碰 QtAds 的標題列：QtAds 刪掉舊面板區域時連它的
            # 標題列一起刪掉，新建的物件剛好用到同一個記憶體位址，PySide 就把舊的、已失效的包裝物件交給
            # 新物件，之後碰它（連 isVisible() 都）丟「already deleted」。頁籤有沒有顯示，看頁籤自己
            # 是否可見就夠了（工具列面板的頁籤本來就是隱藏的）
            area.installEventFilter(self)
            # 唯一連線（不能用 lambda）：同一個面板區域不管被掛上幾次，只會接一次
            area.currentChanged.connect(
                self._on_current_changed, Qt.ConnectionType.UniqueConnection
            )
        except (RuntimeError, AttributeError):
            pass  # 面板區域正在被 QtAds 刪除

    def _on_current_changed(self, _index) -> None:
        area = self.area
        current, previous = area.currentDockWidget(), self._previous_dock
        self._previous_dock = current
        self.sync()
        if (
            current is None
            or previous is None
            or current is previous
            or not _alive(previous)
            or not area.isVisible()
            or _transition_active(self.window())
        ):
            return
        try:
            docks = list(area.dockWidgets())
            if current not in docks or previous not in docks:
                return
            old_widget, new_widget = previous.widget(), current.widget()
            if old_widget is not None and new_widget is not None:
                direction = 1 if docks.index(current) > docks.index(previous) else -1
                switch(old_widget, new_widget, self.ctx, direction)
        except (RuntimeError, AttributeError):
            pass  # 頁籤切換同時重建停靠區域

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ParentChange:
            QTimer.singleShot(0, self._attach_and_sync)
        return super().event(event)

    def _attach_and_sync(self) -> None:
        self._attach()
        self.sync()

    def eventFilter(self, obj, event) -> bool:
        if isinstance(obj, ads.CDockWidgetTab) and self._tab_drag.observe(obj, event):
            return True
        if event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Move,  # 拖動分頁時，分頁每動一下都會送來
            QEvent.Type.LayoutRequest,
            QEvent.Type.Show,
            QEvent.Type.Hide,
            QEvent.Type.ChildAdded,
        ):
            self._schedule_sync()  # 版面算完之後再量
        return False

    def _schedule_sync(self) -> None:
        """同一輪事件迴圈裡不管來了幾個事件，只量一次。

        切換工作區會一口氣送來上千個移動、縮放事件，原本每個事件都排一次 sync，
        光是量外框就花了 0.8 秒（實測 1676 次）；合併之後只剩一次。"""
        if not self._sync_pending:
            self._sync_pending = True
            QTimer.singleShot(0, self._run_pending_sync)

    def _run_pending_sync(self) -> None:
        self._sync_pending = False
        self.sync()

    def _watch_tabs(self) -> None:
        """每個分頁都要監看（新加入的分頁也一樣）：拖動時只有分頁自己會收到移動的訊息。

        分頁太多、一列放不下時，分頁列可以左右捲動。捲動只是移動內部的容器，分頁自己收不到任何
        移動事件，外框就不知道位置變了（還畫著舊位置，捲動時 Qt 又把畫面搬來搬去，線條就亂掉）。
        所以直接監看分頁列的水平捲軸。"""
        area = self.area  # 留著用到最後，分頁列才不會中途失效（見 _title_bar）
        for dock in area.dockWidgets():
            tab = dock.tabWidget()
            if _cpp_id(tab) not in self._watched_tabs:
                self._watched_tabs.add(_cpp_id(tab))
                tab.installEventFilter(self)
        try:
            strip = _tab_strip(area)
            if strip is None:
                return
            bar = strip.horizontalScrollBar()
        except (RuntimeError, AttributeError):
            return  # 版本沒有這個介面，或區域正在被刪除：退回只靠分頁的事件
        if _cpp_id(bar) not in self._watched_tabs:
            self._watched_tabs.add(_cpp_id(bar))
            bar.valueChanged.connect(self._on_tab_scroll)
            bar.rangeChanged.connect(self._on_tab_scroll)

    def _on_tab_scroll(self, *_args) -> None:
        bar = self.sender()
        if bar is not None and bar.property("qcsTabPeeking"):
            # 每一幀只擦掉頁籤和它與卡片相接的兩角，不要重畫下方整張圖表。
            area = self.area
            title = _title_bar(area)
            if title is not None:
                radius = self.ctx.services["theme"].tokens["radius.lg"]
                area.update(0, 0, area.width(), title.height() + int(radius) + 2)
                return
        self._schedule_sync()

    def _measurable(self, dock, tab) -> bool:
        """面板與它的頁籤現在都在這個面板區域裡才量得到位置。

        切換工作區、重排版面的途中，QtAds 會先把面板搬走再放回來，那一瞬間 mapTo 會對每一次呼叫
        各印一則「parent must be in parent hierarchy」（實測切換十幾次就上萬則，拖慢整個介面）。
        沒在區域裡就先不量：版面排好之後 Show／Resize 事件會再來，那時再量就好。"""
        area = self.area
        return area.isAncestorOf(dock) and area.isAncestorOf(tab)

    def _ribbon_geometry(self, dock):
        """功能區面板自己決定外框：回傳 (卡片 QRect, (分頁左, 分頁右, 分頁頂) 或 None)，座標已換成區域的。
        不是功能區（沒有 folder_geometry）、或還量不到就回傳 None，照一般面板畫。"""
        from PySide6.QtCore import QPoint, QRect

        widget = dock.widget()
        getter = getattr(widget, "folder_geometry", None)
        if not callable(getter):
            return None
        try:
            found = getter()
            if found is None or not self._measurable(dock, widget):
                return None
            origin = widget.mapTo(self.area, QPoint(0, 0))
        except (RuntimeError, AttributeError):
            return None
        card, tab = found
        card = QRect(card.topLeft() + origin, card.size())
        if tab is not None:
            tab = (tab[0] + origin.x(), tab[1] + origin.x(), tab[2] + origin.y())
        return card, tab

    def _outline_signature(self) -> tuple:
        """外框的樣子取決於這些：卡片與分頁的位置、有沒有焦點。沒變就不用重畫。"""
        dock = self.area.currentDockWidget()
        if dock is None:
            return (None,)
        tab = dock.tabWidget()
        if not self._measurable(dock, tab):
            return (None, "detached")
        tl = tab.mapTo(self.area, tab.rect().topLeft())
        top_left = dock.mapTo(self.area, dock.rect().topLeft())
        ribbon = self._ribbon_geometry(dock)
        ribbon_key = None if ribbon is None else (ribbon[0].getRect(), ribbon[1])
        return (
            top_left.x(), top_left.y(), dock.width(), dock.height(),
            tl.x(), tl.y(), tab.width(), tab.isVisible(),
            tab.property("focused") in (True, "true"),
            ribbon_key,
        )  # fmt: skip

    def sync(self) -> None:
        try:
            self._attach()  # 面板區域的物件換了就重新掛上監看（沒換就什麼也不做）
            self._watch_tabs()
            rect = self.area.rect()
            theme = self.ctx.services.get("theme")
            tokens = getattr(theme, "tokens", {})
            signature = (
                rect.width(),
                rect.height(),
                tokens.get("radius.lg"),
                tokens.get("radius.tab"),
                self._outline_signature(),
            )
            changed = signature != self._signature or self.geometry() != rect
            self.setGeometry(rect)
            self.raise_()
            if changed:
                self._signature = signature
                # 連底下的面板區域一起重畫，舊的線條才會被擦掉（見類別說明）
                self.area.update()
            self.update()
        except (RuntimeError, AttributeError):  # 區域已被 QtAds 刪除（或這個圖層暫時沒有父元件）
            pass

    def _outline(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainterPath

        dock = self.area.currentDockWidget()
        if dock is None:
            return None, False
        if not self._measurable(dock, dock.tabWidget()):
            return None, False
        top_left = dock.mapTo(self.area, dock.rect().topLeft())
        card = QRectF(top_left.x(), top_left.y(), dock.width(), dock.height())
        ribbon = self._ribbon_geometry(dock)  # 功能區：卡片是展開區，分頁在卡片上面
        if ribbon is not None:
            card = QRectF(ribbon[0])
        tab = dock.tabWidget()
        # 功能區選中的分頁一律用主色外框（和面板被點到時一樣）
        focused = ribbon is not None or tab.property("focused") in (True, "true")
        inset = DOCK_STROKE_INSET
        card.adjust(inset, inset, -inset, -inset)
        t = self.ctx.services["theme"].tokens
        rc = min(float(t["radius.lg"]), card.height() / 2, card.width() / 2)
        has_tab = tab.isVisible() or (ribbon is not None and ribbon[1] is not None)
        tab_geom = None
        if ribbon is not None and ribbon[1] is not None:
            x0, x1, y0 = ribbon[1]
            tab_geom = (x0 + 1.0, x1 - 1.0, y0 + inset)
        elif has_tab:
            tl = tab.mapTo(self.area, tab.rect().topLeft())
            tab_geom = (tl.x() + 1.0, tl.x() + tab.width() - 1.0, tl.y() + inset)
        radius = max(0.0, float(t["radius.tab"]))

        def shoulder(rise: float) -> float:
            """內凹圓角的半徑。限制在可用的高度內，避免放大圓角時整個頁籤凸起消失或線條折返。"""
            return min(radius * self.SHOULDER_RATIO, max(0.0, rise / 2))

        left_attached = right_attached = False
        if tab_geom is not None:
            # 分頁的左右邊緣貼近卡片的邊：像資料夾的標籤，卡片的邊線一路往上接到分頁頂端。不處理的話，
            # 內凹的曲線會畫到卡片外面，再折回角上，多出一個鉤子。要在對齊像素之前判斷：第一個分頁
            # 剛好從圓角結束的地方凸起，移動不到一個像素就會變成貼邊
            c = shoulder(card.top() - tab_geom[2])
            left_attached = tab_geom[0] - c <= card.left() + rc
            right_attached = tab_geom[1] + c >= card.right() - rc
        card, tab_geom = self._on_pixels(card, tab_geom, focused)
        rise = card.top() - tab_geom[2] if tab_geom is not None else 0.0
        if rise <= 0:
            tab_geom = None
        elif right_attached:
            tab_geom = (tab_geom[0], card.right(), tab_geom[2])
        c = shoulder(rise)
        path = QPainterPath()
        path.moveTo(card.left(), card.bottom() - rc)

        def finish_tab_right(x1: float, y0: float, r: float) -> None:
            """畫完分頁的頂端、準備接到卡片頂邊（或貼著右邊時直接往下）。"""
            path.quadTo(x1, y0, x1, y0 + r)
            if not right_attached:
                path.lineTo(x1, card.top() - c)
                path.quadTo(x1, card.top(), min(x1 + c, card.right() - rc), card.top())

        if tab_geom is not None and left_attached:
            _x0, x1, y0 = tab_geom
            r = max(0.0, min(radius, (x1 - card.left()) / 2, rise - c))
            path.lineTo(card.left(), y0 + r)
            path.quadTo(card.left(), y0, card.left() + r, y0)
            path.lineTo(x1 - r, y0)
            finish_tab_right(x1, y0, r)
        else:
            path.lineTo(card.left(), card.top() + rc)
            corner_arc(path, card, rc, "top-left")
            if tab_geom is not None:
                x0, x1, y0 = tab_geom
                r = max(0.0, min(radius, (x1 - x0) / 2, rise - c))
                path.lineTo(max(x0 - c, card.left() + rc), card.top())
                path.quadTo(x0, card.top(), x0, card.top() - c)
                path.lineTo(x0, y0 + r)
                path.quadTo(x0, y0, x0 + r, y0)
                path.lineTo(x1 - r, y0)
                finish_tab_right(x1, y0, r)
        if tab_geom is not None and right_attached:
            path.lineTo(card.right(), card.bottom() - rc)
        else:
            path.lineTo(card.right() - rc, card.top())
            corner_arc(path, card, rc, "top-right")
            path.lineTo(card.right(), card.bottom() - rc)
        corner_arc(path, card, rc, "bottom-right")
        path.lineTo(card.left() + rc, card.bottom())
        corner_arc(path, card, rc, "bottom-left")
        path.closeSubpath()
        return path, focused

    def _on_pixels(self, card, tab_geom, focused: bool):
        """把外框的直線對齊實際像素。不對齊的話每條線都攤成一深一淡兩列，100% 縮放時看起來糊。"""
        from PySide6.QtCore import QPoint, QPointF, QRectF

        origin = self.mapTo(self.window(), QPoint(0, 0))
        pen = {"width": self._stroke_width(focused), "scale": self.devicePixelRatioF()}
        across = {**pen, "origin": origin.x()}
        down = {**pen, "origin": origin.y()}
        width, height = self.area.width(), self.area.height()
        card = QRectF(
            QPointF(align_line(card.left(), **across), align_line(card.top(), **down)),
            QPointF(
                align_line(card.right(), **across, extent=width),
                align_line(card.bottom(), **down, extent=height),
            ),
        )
        if tab_geom is not None:
            x0, x1, y0 = tab_geom
            tab_geom = (
                align_line(x0, **across),
                align_line(x1, **across, extent=width),
                align_line(y0, **down),
            )
        return card, tab_geom

    def _stroke_width(self, focused: bool) -> float:
        """外框的線寬：整數個實際像素。被點到的面板在高縮放時粗一點，100% 時兩種都是一個像素。"""
        return device_width(1.25 if focused else 1.0, self.devicePixelRatioF())

    def paintEvent(self, _event) -> None:
        theme = self.ctx.services.get("theme")
        if theme is None or not theme.tokens:
            return
        try:
            path, focused = self._outline()
        except (RuntimeError, AttributeError):
            # 面板區域還沒建好、或剛被 QtAds 換掉：稍後重新掛上、重畫（最多重試 20 次）。
            # 如果只是 return，這個圖層就會一直是空白，因為沒有任何東西會再叫它重畫
            if self._paint_retries < 20:
                self._paint_retries += 1
                QTimer.singleShot(50, self._attach_and_sync)
            return
        self._paint_retries = 0
        if path is None:
            return
        from PySide6.QtGui import QPainter, QPen

        t = theme.tokens
        color = t["color.accent"] if focused else t["color.border"]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(parse_css_color(color), self._stroke_width(focused)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        self._paint_tab_fades(p, t)
        p.end()

    TAB_FADE_WIDTH = 28

    def tab_fade_edges(self) -> tuple[bool, bool]:
        """分頁列溢出時，(左邊還有分頁被捲出去, 右邊還有)。沒溢出就是 (False, False)。"""
        area = self.area  # 留著用到最後（見 _title_bar）
        strip = _tab_strip(area)
        if strip is None:
            return False, False
        try:
            bar = strip.horizontalScrollBar()
            return bar.value() > 2, bar.maximum() > 0 and bar.value() < bar.maximum() - 2
        except (RuntimeError, AttributeError):
            return False, False

    COVER_LEAD = 12  # 蓋住被切的分頁時，左（右）緣的柔和漸層寬度：落在分頁的內距裡，不會切到字

    def cut_tabs(self):
        """分頁列兩端被切掉一部分的分頁：(左邊那個, 右邊那個)，每個是 (區域座標的 QRect, 是不是
        目前選中的分頁)；那一端沒有分頁被切到（剛好切在兩個分頁之間）就是 None。"""
        from PySide6.QtCore import QPoint, QRect

        # 區域留著用到最後：寫成 _tab_strip(self.area)，分頁列下一行就失效了（見 _title_bar）
        area = self.area
        strip = _tab_strip(area)
        if strip is None:
            return None, None
        try:
            view = strip.viewport()
            origin = view.mapTo(area, QPoint(0, 0))
            visible = QRect(origin, view.size())
            current = area.currentDockWidget()
            docks = list(area.dockWidgets())
        except (RuntimeError, AttributeError):
            return None, None
        left = right = None
        for dock in docks:
            try:
                tab = dock.tabWidget()
                # 只看分頁本身在不在這個區域裡：QtAds 只把「目前那一頁」的內容掛在區域底下，
                # 用 _measurable（連面板內容一起檢查）會把其他分頁全部排除
                if tab is None or not tab.isVisible() or not area.isAncestorOf(tab):
                    continue
                rect = QRect(tab.mapTo(area, QPoint(0, 0)), tab.size())
            except RuntimeError:
                continue  # 這個面板正在被關掉：跳過它，其他分頁照算
            if rect.left() < visible.left() <= rect.right():
                left = (rect, dock is current)
            if rect.left() <= visible.right() < rect.right():
                right = (rect, dock is current)
        return left, right

    def _window_bg_at(self, point, tokens):
        """視窗底色在這一點的顏色。平面主題就是 color.bg；液態玻璃主題的底色是從左上到右下的
        斜向漸層（base.qss.tpl 的 QMainWindow），照同樣的方式內插，蓋上去的色塊才不會比旁邊深或淺。"""
        from PySide6.QtGui import QColor

        top = parse_css_color(tokens["color.bg-top"])
        bottom = parse_css_color(tokens["color.bg-bottom"])
        if top == bottom:
            return parse_css_color(tokens["color.bg"])
        window = self.window()
        w, h = max(window.width(), 1), max(window.height(), 1)
        p = self.mapTo(window, point)
        t = min(max((p.x() * w + p.y() * h) / (w * w + h * h), 0.0), 1.0)
        return QColor.fromRgbF(
            top.redF() + (bottom.redF() - top.redF()) * t,
            top.greenF() + (bottom.greenF() - top.greenF()) * t,
            top.blueF() + (bottom.blueF() - top.blueF()) * t,
        )

    def _paint_tab_fades(self, painter, tokens) -> None:
        """分頁太多、一列放不下時，兩端被切到一半的分頁整個蓋掉（只露完整的分頁），
        後面還有哪些分頁，看標題列右邊的「分頁清單」按鈕（TabOverflowWatcher）或左右捲動。

        以前只在邊緣淡出 28 px，被切掉的分頁還看得到前半個字（「逐步檢」），看起來是壞掉，
        不是「還有更多」。被切的剛好是目前選中的分頁時（外框連著卡片，不能蓋），才退回淡出。

        要不要蓋，看這一次重畫時分頁實際的位置（cut_tabs），不看捲軸的範圍（tab_fade_edges）：
        分頁列和這個圖層在同一次重畫裡畫，用同一份位置判斷，蓋的地方才一定對得上畫出來的分頁。"""
        from PySide6.QtCore import QPoint, QRect
        from PySide6.QtGui import QColor, QLinearGradient

        cut_left, cut_right = self.cut_tabs()
        if cut_left is None and cut_right is None:
            return  # 沒有分頁被切到（沒有溢出，或剛好切在兩個分頁之間）：露出來的都是完整的分頁
        area = self.area  # 留著用到最後（見 _title_bar）
        strip = _tab_strip(area)
        if strip is None:
            return
        try:
            origin = strip.mapTo(area, QPoint(0, 0))
            rect = QRect(origin, strip.size())
        except (RuntimeError, AttributeError):
            return
        base = self._window_bg_at(rect.center(), tokens)
        clear = QColor(base)
        clear.setAlpha(0)
        lead = self.COVER_LEAD

        def fade(x0: int, x1: int, solid_on_right: bool) -> None:
            band = QRect(x0, rect.top(), max(x1 - x0, 1), rect.height())
            gradient = QLinearGradient(band.left(), 0, band.right(), 0)
            gradient.setColorAt(0.0, clear if solid_on_right else base)
            gradient.setColorAt(1.0, base if solid_on_right else clear)
            painter.fillRect(band, gradient)

        bar = strip.horizontalScrollBar()
        travel = bar.property("qcsTabPeeking")

        def fade_moving_tab(cut: QRect, *, right: bool) -> bool:
            if not travel:
                return False
            # 只讓途中能完整出現的分頁漸顯／漸隱。全程被切到的下一頁維持遮住，
            # 否則它會在動畫結束前閃出半個標題。
            clipped = cut.right() - rect.right() if right else rect.left() - cut.left()
            edge = bar.value() + (clipped if right else -clipped)
            low, high = sorted(travel)
            if not low <= edge <= high:
                return False
            distance = edge - low if right else high - edge
            veil = QColor(base)
            veil.setAlphaF(min(1.0, clipped / max(1, min(cut.width(), distance))))
            painter.fillRect(cut.intersected(rect), veil)
            return True

        width = min(self.TAB_FADE_WIDTH, rect.width() // 3)
        if cut_right is not None:
            cut, is_current = cut_right
            if is_current or fade_moving_tab(cut, right=True):
                fade(
                    max(cut.left(), rect.right() + 1 - width), rect.right() + 1, solid_on_right=True
                )
            else:
                start = max(cut.left(), rect.left())
                # 露出的部分很窄（不到漸層的兩倍）時整段實心蓋掉，不然還會看到一小條字
                solid = start + lead if rect.right() + 1 - start > 2 * lead else start
                fade(start, solid, solid_on_right=True)
                # 多蓋 1 px：150% 縮放時分頁列的邊緣落在半個像素上，不多蓋會留一條細細的字邊
                painter.fillRect(QRect(solid, rect.top(), max(rect.right() + 2 - solid, 0),
                                       rect.height()), base)  # fmt: skip
        if cut_left is not None:
            cut, is_current = cut_left
            if is_current or fade_moving_tab(cut, right=False):
                fade(rect.left(), min(cut.right() + 1, rect.left() + width), solid_on_right=False)
            else:
                end = min(cut.right() + 1, rect.right() + 1)
                solid = end - lead if end - rect.left() > 2 * lead else end
                painter.fillRect(QRect(rect.left() - 1, rect.top(), max(solid - rect.left() + 1, 0),
                                       rect.height()), base)  # fmt: skip
                fade(solid, end, solid_on_right=False)


class AreaHelper(QObject):
    """跟著一個面板區域的小幫手：區域被刪掉就一起消失。"""

    _held = None  # Python 端被回收後，事件回呼會拿到沒有屬性的空殼：給預設值，不要丟例外

    def __init__(self, area) -> None:
        super().__init__(area)
        self._held = area

    @property
    def _area(self):
        """現在這個物件所在的面板區域。C++ 的區域還在，包裝物件也可能被標成「已刪除」（原因見
        _title_bar），那時向父元件重新拿。平常留著同一個，動畫用到的捲動列才不會中途失效。"""
        if self._held is None or not _alive(self._held):
            self._held = self.parent()
        return self._held


class TabOverflowWatcher(AreaHelper):
    """結果區常駐「開啟已關閉面板」選單；其他區域僅在分頁放不下時顯示。"""

    _menu: QMenu | None = None

    def __init__(self, area, host=None) -> None:
        super().__init__(area)
        self._host = host
        tab_bar = _tab_strip(area)
        if tab_bar is None:
            return  # 還原版面時區域可能只是普通的 QWidget 包裝
        try:
            targets = [w for w in (tab_bar, tab_bar.findChild(QWidget, "tabsContainerWidget")) if w]
        except (RuntimeError, AttributeError):
            return
        for w in targets:
            w.installEventFilter(self)
        self._install_closed_panels_menu()
        QTimer.singleShot(0, self.update)

    def _install_closed_panels_menu(self) -> None:
        """把按鈕的選單換成「目前沒開著的面板」清單：點一項就打開那個面板。

        QtAds 原本列的是這一列已有的分頁，使用者要的是找回被關掉的面板。選單每次展開才重建，
        所以不管面板是在哪裡被開關的，清單都是最新的。"""
        if self._host is None:
            return
        area = self._area  # 留著用到最後（見 _title_bar）
        try:
            button = _title_bar(area).button(ads.TitleBarButtonTabsMenu)
            if button is None:
                return
            menu = QMenu(button)
            menu.aboutToShow.connect(lambda m=menu: self._fill_closed_menu(m))
            button.setMenu(menu)
            self._menu = menu
        except (RuntimeError, AttributeError):
            return

    def _fill_closed_menu(self, menu: QMenu) -> None:
        host = self._host
        menu.clear()
        closed = [pid for pid in host.docks if not host.is_panel_open(pid)]
        if not closed:
            menu.addAction(host.ctx.tr("panel.closed_menu.empty")).setEnabled(False)
            return
        for pid in closed:
            dock = host.docks[pid]
            menu.addAction(dock.windowTitle(), lambda p=pid: host.show_panel(p))

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest, QEvent.Type.Show):
            QTimer.singleShot(0, self.update)
        return False

    def update(self) -> None:
        if not _alive(self):
            return
        area = self._area  # 留著用到最後（見 _title_bar）
        bar, tab_bar = _title_bar(area), _tab_strip(area)
        if bar is None or tab_bar is None:
            return
        try:
            container = tab_bar.findChild(QWidget, "tabsContainerWidget")
            button = bar.button(ads.TitleBarButtonTabsMenu)
            if container is None or button is None:
                return
            overflow = container.sizeHint().width() > tab_bar.width() + 1
            # 還原版面時區域有時只是 QWidget，直接從分頁取面板，不依賴 area.dockWidgets()。
            visible = overflow or (
                self._menu is not None
                and any(
                    (dock := tab.dockWidget()) is not None
                    and dock.objectName().startswith("results.")
                    for tab in container.findChildren(ads.CDockWidgetTab)
                )
            )
            if button.isVisibleTo(bar) != visible:
                button.setVisible(visible)
        except RuntimeError:  # 面板區域正在被 QtAds 銷毀
            return


def tab_strip_min_width(spans: list[tuple[int, int]], viewport: int) -> int:
    """分頁容器要撐到多寬：最後一個分頁要能在「最左邊是一個完整分頁」的捲動位置完整露出。

    spans 是每個分頁在容器裡的 (左緣, 右緣)。分頁放得下就回傳 0（不撐）。不撐的話，最右邊的捲動
    位置通常落在某個分頁的中間，只能二選一：左邊切一截，或最後一個分頁露不完整。"""
    if not spans or viewport <= 0:
        return 0
    total = max(right for _left, right in spans)
    if total <= viewport:
        return 0
    start = min((left for left, _right in spans if left + viewport >= total), default=None)
    return total if start is None else start + viewport  # 最後一個分頁比可見寬度還寬：照原樣


def snap_tab_scroll(
    value: int,
    lefts: list[int],
    *,
    maximum: int,
    viewport: int,
    direction: int = 0,
    keep: tuple[int, int] | None = None,
    previous_lefts: tuple[int, ...] = (),
    next_rights: tuple[int, ...] = (),
) -> int:
    """分頁列的捲動位置停在哪裡：一律停在某個分頁的左緣（或兩端），最左邊才永遠是完整的分頁。

    direction > 0（往右捲）停在右邊下一個分頁的左緣，否則停在左邊那一個：照捲動的方向走，
    滾輪一格（QtAds 一格只捲 60 px）才不會被拉回原位。keep 是一定要完整露出的範圍（剛切換到的分頁）。
    previous_lefts、next_rights 是左右鄰居的外緣（由近至遠）；兩邊各露出至多兩個完整分頁。"""
    value = min(max(value, 0), maximum)
    stops = sorted({0, maximum, *(x for x in lefts if 0 < x < maximum)})
    if value in stops:
        target = value
    elif direction > 0:
        target = min(s for s in stops if s > value)
    else:
        target = max(s for s in stops if s < value)
    if keep is not None:
        left, right = keep
        fits = [s for s in stops if s <= left and s + viewport >= right]
        if not fits:  # 分頁比視窗還寬，至少讓標題開頭可見。
            return max(s for s in stops if s <= left)
        # 寬度不足以同時露出兩邊時，先顧點選那一側；同樣多就只捲必要的距離。
        prefer_left = left - target < target + viewport - right

        def rank(stop: int) -> tuple[int, int, int]:
            before = sum(stop <= edge for edge in previous_lefts[:2])
            after = sum(stop + viewport >= edge for edge in next_rights[:2])
            return (before if prefer_left else after, before + after, -abs(stop - target))

        return max(fits, key=rank)
    return target


class TabScrollSnap(AreaHelper):
    """分頁多到一列放不下、要左右捲動時，捲動位置一律停在分頁的左緣。

    QtAds 自己捲動時停的位置是任意的（滾輪一格 60 px；切換分頁時捲到「剛好看得到」），最左邊的分頁
    常被切掉一截。外框圖層會把被切的分頁整個蓋掉（FolderOutline._paint_tab_fades），結果分頁列左邊
    空出一大段，看起來像分頁被改成置中。停在分頁左緣，第一個分頁就永遠貼著左邊。

    捲到最右邊也要停得住：分頁容器右邊撐出一段空白（tab_strip_min_width），最後一個分頁才能在
    左邊對齊的狀態下完整露出。撐的是容器的最小寬度，不影響 sizeHint，TabOverflowWatcher 判斷
    「有沒有溢出」照舊。只有點選或切換分頁才滑動露出鄰居；滾輪、拖曳、縮放都不套動畫。"""

    pressed = Signal()  # 使用者按住分頁，還不知道是點選還是要拖曳
    picked = Signal(object)  # 使用者點了這個區域的分頁，而且不是要拖曳

    def __init__(self, area, settings) -> None:
        super().__init__(area)
        self._settings = settings
        self._moving_bar = None
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(215)
        # 先快後慢：按下分頁的當下就看得到它動了，接近終點才慢下來
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._step)
        self._animation.finished.connect(self._stop)
        self._pressed = False
        self._realign = False
        self._ready = False
        self._busy = False  # 自己在改捲動位置：不要再觸發一次
        self._pending = False
        self._reveal_pending = False
        self._last_peek: tuple | None = None
        self._last = 0
        strip = _tab_strip(area)
        if strip is None:
            return  # 還原版面時區域可能只是普通的 QWidget 包裝
        try:
            bar = strip.horizontalScrollBar()
            container = strip.findChild(QWidget, "tabsContainerWidget")
            if container is None:
                return
            # 換分頁聽分頁列自己的訊號，不聽區域的：還原版面時區域可能只是普通的 QWidget 包裝，
            # 沒有 currentChanged（分頁列一定是 CDockAreaTabBar）
            strip.currentChanged.connect(self._on_current_changed)
            strip.tabBarClicked.connect(self._on_current_changed)  # 手動捲動後也能再按同一頁
            bar.valueChanged.connect(self._on_scrolled)
            bar.rangeChanged.connect(self._schedule)
            for w in (strip, strip.viewport(), container):
                w.installEventFilter(self)
            self._last = bar.value()
        except (RuntimeError, AttributeError):
            return
        self._ready = True
        self._schedule()

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if isinstance(obj, ads.CDockWidgetTab):
            if (
                kind == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton
            ):
                obj.removeEventFilter(self)
                self._pressed = False
                if obj.dragState() == ads.DraggingMousePressed and obj.isActiveTab():
                    self._queue_reveal()
                    self.picked.emit(self._area)
                else:
                    # QtAds 在放下重排後也會送 currentChanged；這不是再點選一次。
                    self._realign = True
                    self._reveal_pending = False
                    self._schedule()
            elif kind in (QEvent.Type.UngrabMouse, QEvent.Type.Hide, QEvent.Type.ParentChange):
                obj.removeEventFilter(self)
                self._pressed = False
                self._schedule()
        elif kind in (QEvent.Type.Wheel, QEvent.Type.Hide):
            self._reveal_pending = self._realign = False
            self._stop()
        elif kind in (QEvent.Type.Resize, QEvent.Type.LayoutRequest, QEvent.Type.Show):
            # 換頁會移動關閉鈕、改變容器右方補白，這不是使用者調整視窗寬度。
            if (
                kind == QEvent.Type.Resize
                and self._moving_bar is not None
                and obj.objectName() != "tabsContainerWidget"
                and event.size().width() != event.oldSize().width()
            ):
                self._stop()
                self._realign = True
            self._schedule()
        return False

    def _schedule(self, *_args) -> None:
        """大小或分頁變了：合併成一次，等版面排好再重新撐寬、對齊。"""
        if self._ready and not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._refresh)

    def _refresh(self) -> None:
        self._pending = False
        if self._moving_bar is not None or self._pressed or self._reveal_pending:
            return
        realign, self._realign = self._realign, False
        self._apply(direction=0, reveal_current=False, keep_selected=realign)

    def _on_scrolled(self, value: int) -> None:
        if self._busy:
            return
        self._stop()
        self._last_peek = None
        self._apply(direction=value - self._last, reveal_current=False)

    def _on_current_changed(self, *_args) -> None:
        # QtAds 在按下時已經選中分頁，放開前不能移走拖曳的起點。
        self._stop()
        strip = self.sender()
        tab = strip.currentTab() if isinstance(strip, ads.CDockAreaTabBar) else None
        if tab is not None and tab.dragState() != ads.DraggingInactive:
            self._reveal_pending = False
            if tab.dragState() == ads.DraggingMousePressed:
                self._realign = False
                self._pressed = True
                tab.installEventFilter(self)
                self.pressed.emit()
            return
        if not self._realign:
            self._queue_reveal()

    def _queue_reveal(self) -> None:
        # QtAds 換分頁時，捲到新分頁的動作也是排在下一輪事件（singleShot(0)）才做；
        # 這裡排在它後面，確定新分頁捲完之後完整露出
        if self._ready and not self._reveal_pending:
            self._reveal_pending = True
            QTimer.singleShot(0, self._reveal)

    def _reveal(self) -> None:
        if not self._reveal_pending:
            return
        self._reveal_pending = False
        self._apply(direction=0, reveal_current=True)

    def _stop(self) -> None:
        bar, self._moving_bar = self._moving_bar, None
        if bar is None:
            return
        self._animation.stop()
        if _alive(bar):
            bar.setProperty("qcsTabPeeking", None)
        area = self._area
        if area is not None:
            area.update()

    def _set_scroll(self, bar, value: int) -> None:
        # 每一幀都須略過 valueChanged 的吸附，只在終點貼齊分頁左緣。
        self._busy = True
        try:
            bar.setValue(value)
            self._last = bar.value()
        finally:
            self._busy = False

    def _step(self, value: float) -> None:
        bar = self._moving_bar
        if bar is None:
            return
        if not _alive(bar):
            self._stop()
            return
        if self._settings.get("appearance.motion") != "on":
            value = self._animation.endValue()
            self._stop()
        self._set_scroll(bar, round(value))

    @staticmethod
    def _measure_tabs(strip, container):
        viewport = strip.viewport().width()
        spans: list[tuple[int, int]] = []
        current_span = None
        for tab in container.findChildren(ads.CDockWidgetTab):
            if not tab.isVisibleTo(container):
                continue
            span = (tab.x(), tab.x() + tab.width())
            spans.append(span)
            if tab.isActiveTab():
                current_span = span
        need = tab_strip_min_width(spans, viewport)
        # 剛重開時分頁可能被擠窄。先容納它們的最小寬度，避免取整誤差
        # 使容器在相差一像素的兩個寬度之間不停重排。
        if need:
            need = max(need, container.minimumSizeHint().width())
        return viewport, spans, current_span, need

    def _apply(self, *, direction: int, reveal_current: bool, keep_selected: bool = False) -> None:
        if not _alive(self) or not self._ready:
            return
        area = self._area  # 留著用到最後（見 _title_bar）
        strip = _tab_strip(area)
        if strip is None:
            return
        try:
            bar = strip.horizontalScrollBar()
            container = strip.findChild(QWidget, "tabsContainerWidget")
            if container is None:
                return
            for attempt in range(2):
                viewport, spans, current_span, need = self._measure_tabs(strip, container)
                if container.minimumWidth() == need:
                    break
                container.setMinimumWidth(need)
                if not reveal_current:
                    break
                # 加寬後先在同一輪確認分頁的最終位置，避免先畫一次、下一輪
                # 才整排跳到選取的分頁。只有還沒排好才延後，不能在這裡忙等。
                if attempt or container.width() < need:
                    self._queue_reveal()
                    return
                layout = container.layout()
                if layout is not None:
                    layout.activate()
            previous_lefts = next_rights = ()
            if reveal_current and current_span is not None:
                spans.sort()
                left, right = current_span
                previous_lefts = tuple(x for x, end in reversed(spans) if end <= left)[:2]
                next_rights = tuple(end for x, end in spans if x >= right)[:2]
                # 窄視窗若只能露出一側，再點同一頁不能往回跳；手動捲動後就重新計算。
                peek = (current_span, previous_lefts, next_rights, viewport)
                if self._last_peek == (peek, bar.value()):
                    return
            target = snap_tab_scroll(
                bar.value(),
                [left for left, _right in spans],
                maximum=bar.maximum(),
                viewport=viewport,
                direction=direction,
                keep=current_span if reveal_current or keep_selected else None,
                previous_lefts=previous_lefts,
                next_rights=next_rights,
            )
            if reveal_current and current_span is not None:
                # 連按同一頁時從中途接著走，不因目前位置更靠近另一側而反向。
                if self._last_peek is not None and self._last_peek[0] == peek:
                    target = self._last_peek[1]
                self._last_peek = (peek, target)
                if (
                    target != bar.value()
                    and self._settings.get("appearance.motion") == "on"
                    and strip.isVisible()
                    and not _transition_active(strip.window())
                    and bar.value() <= left < right <= bar.value() + viewport
                ):
                    self._animation.setStartValue(float(bar.value()))
                    self._animation.setEndValue(float(target))
                    self._animation.setCurrentTime(0)
                    self._moving_bar = bar
                    bar.setProperty("qcsTabPeeking", (bar.value(), target))
                    self._animation.start()
                    return
            self._set_scroll(bar, target)
        except (RuntimeError, AttributeError):  # 面板區域正在被 QtAds 銷毀
            return


class BottomGrip(QWidget):
    """貼在視窗最下面的面板（閘屬性、實驗設定、結果面板…）的下緣把手。

    面板之間的縫（QSplitter 的分隔線）只在「上面那張卡片的下緣」才有；最下面的面板，
    下緣就是視窗邊緣，沒有縫可以抓，使用者抓它的下緣什麼也不會發生。這個把手蓋在那種面板的
    下緣：往下拉面板就變高、往上拉就變矮（上方的縫反向移動，上面的面板跟著變矮／變高）。
    只有「在上下分割器裡排最後一個」的面板才會顯示；面板重新停靠之後會自己重新判斷。"""

    HEIGHT = 8  # 可以抓的高度（像素）
    INSET = 24  # 兩端縮進，不頂到卡片的圓角

    @property
    def area(self):
        """現在這個把手所在的面板區域（永遠用「當下真正的父元件」，原因見 FolderOutline.area）。
        以前記著建立當時的物件，重新套用版面之後它變成「已刪除」，一拖曳就跳出錯誤對話框。"""
        return self.parentWidget()

    def __init__(self, area, ctx: AppContext) -> None:
        super().__init__(area)
        self.ctx = ctx
        self.setObjectName("DockBottomGrip")
        self.setCursor(Qt.CursorShape.SplitVCursor)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self._hot = False
        self._drag: tuple[float, list[int]] | None = None  # （按下時的全域 y, 按下時各區域的高度）
        self._attached: int | None = None
        self._attach()
        self.sync()

    def _attach(self) -> None:
        """監看目前的父元件（第一次、以及父元件換掉之後）。"""
        try:
            area = self.area
            if area is not None and _cpp_id(area) != self._attached:
                self._attached = _cpp_id(area)
                area.installEventFilter(self)
        except RuntimeError:
            pass

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ParentChange:
            self._drag = None
            QTimer.singleShot(0, self._attach_and_sync)
        return super().event(event)

    def _attach_and_sync(self) -> None:
        self._attach()
        self.sync()

    def target(self):
        """（上下分割器, 這個區域在其中的位置）；不是排在最後一個（或面板區域已經不在了）就是 (None, -1)。"""
        try:
            area = self.area
            splitter = area.parentWidget() if area is not None else None
            if (
                isinstance(splitter, QSplitter)
                and splitter.orientation() == Qt.Orientation.Vertical
                and splitter.count() >= 2
                and splitter.indexOf(area) == splitter.count() - 1
            ):
                return splitter, splitter.count() - 1
        except RuntimeError:  # 面板區域已被 QtAds 刪除
            pass
        return None, -1

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.ParentChange,
            QEvent.Type.Show,
            QEvent.Type.LayoutRequest,
        ):
            QTimer.singleShot(0, self.sync)
        return False

    def sync(self) -> None:
        try:
            splitter, _index = self.target()
            self.setVisible(splitter is not None)
            area = self.area
            if area is None:
                return
            self.setGeometry(
                self.INSET,
                area.height() - self.HEIGHT,
                max(area.width() - 2 * self.INSET, 0),
                self.HEIGHT,
            )
            self.raise_()
        except RuntimeError:  # 區域已被 QtAds 刪除
            pass

    # ── 拖曳 ──
    def mousePressEvent(self, event) -> None:
        splitter, _index = self.target()
        if event.button() == Qt.MouseButton.LeftButton and splitter is not None:
            self._drag = (event.globalPosition().y(), splitter.sizes())
            self.update()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag is None:
            return
        splitter, index = self.target()
        start_y, start = self._drag
        if splitter is None or len(start) != splitter.count():
            self._drag = None  # 版面在拖曳中途被換掉了：結束這次拖曳，不要當掉
            return
        dy = round(event.globalPosition().y() - start_y)
        prev, this = splitter.widget(index - 1), splitter.widget(index)
        # 往下拉：這個面板變高 dy，上面那個變矮 dy；兩邊都不能小於自己的最小高度
        low = this.minimumSizeHint().height() - start[index]
        high = start[index - 1] - prev.minimumSizeHint().height()
        dy = max(min(dy, high), low)
        sizes = list(start)
        sizes[index] = start[index] + dy
        sizes[index - 1] = start[index - 1] - dy
        splitter.setSizes(sizes)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag = None
        self.update()
        event.accept()

    # ── 滑鼠移上去就亮起，和面板之間的縫一樣 ──
    def enterEvent(self, event) -> None:
        self._hot = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hot = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        theme = self.ctx.services.get("theme")
        if not (self._hot or self._drag is not None) or theme is None or not theme.tokens:
            return
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(parse_css_color(theme.tokens["color.accent"]))
        painter.drawRoundedRect(QRectF(0, self.height() - 5, self.width(), 3), 1.5, 1.5)
        painter.end()


class _ClearManagerStyle(QObject):
    """QtAds 的管理員只要樣式表不是空的，就清掉（見 DockingHost.__init__ 的說明）。

    清掉之後還要補一件事：那份預設樣式表用 `qproperty-icon` 把關閉鈕的圖示裝回去了，
    圖示不會因為樣式表被清掉而消失，結果關閉鈕變成「圖示＋文字 ✕」兩個東西並排，
    看起來像「‹ ✕」，✕ 的位置也跟著偏。所以清掉樣式表之後，叫 on_cleared 把關閉鈕重新整理一遍。"""

    def __init__(self, manager, on_cleared=None) -> None:
        super().__init__(manager)
        self._manager = manager
        self._on_cleared = on_cleared

    def eventFilter(self, obj, event) -> bool:
        if (
            obj is self._manager
            and event.type() == QEvent.Type.StyleChange
            and self._manager.styleSheet()
        ):
            self._manager.setStyleSheet("")  # 清空後的 StyleChange 不會再進到這裡（樣式表已空）
            if self._on_cleared is not None:
                self._on_cleared()
                QTimer.singleShot(0, self._on_cleared)  # 樣式套用完之後再來一次，才不會被蓋回去
        return False


class DoubleClickFilter(QObject):
    """在某個元件上雙擊就呼叫 callback（不吃掉事件）。"""

    def __init__(self, callback) -> None:
        super().__init__()
        self._callback = callback

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonDblClick:
            self._callback()
        return False


# 結果分頁區裡的「工具」分頁：有自己的執行流程，不是「看這次模擬的結果」。
# 使用者在這些分頁時按 F5，跑完要把畫面帶回直方圖（原本會停在最後加進去的分頁，
# 結果在可見範圍之外）
TOOL_RESULT_TABS = frozenset(
    {
        "results.compare",
        "results.steps",
        "results.scan",
        "results.transpile",
        "physics.model",
        "results.vqe",
    }
)


class _ProportionalColumns(QObject):
    """視窗變寬變窄時，左中右三欄依目前的寬度比例分配；不然只有畫布那一欄在伸縮。

    左右欄縮到放不下內容的寬度（SIDE_COLUMN_FLOOR）就不再縮，剩下的由畫布吸收；
    使用者自己拉得更窄的欄，維持原樣。裝在三欄的分割器上。"""

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._wanted: list[int] = []  # 使用者的欄寬：縮小碰到下限後再放大，要回到原本的比例
        self._applied: list[int] = []  # 上次自己套用的；現在的欄寬和它不同＝使用者改過
        self._pending = False
        self._window_width = 0  # 上次看到的視窗寬度：沒變就只是版面內部重排，不介入
        self._generation = 0  # 別處重排版面後，先前排入的套用作廢

    def reset(self, window_width: int) -> None:
        """版面由別處重排了：忘掉記住的欄寬，以新的版面為準。"""
        self._wanted, self._applied, self._pending = [], [], False
        self._window_width = window_width
        self._generation += 1

    def eventFilter(self, obj, event) -> bool:
        if event.type() != QEvent.Type.Resize or event.oldSize().width() <= 0:
            return False
        width = obj.window().width()
        if width == self._window_width:
            return False
        self._window_width = width
        sizes = obj.sizes()  # 分割器還沒重新分配：是舊的
        if len(sizes) != 3 or not sizes[1]:  # 不是左中右三欄：照 Qt 原本的分配
            self.reset(width)
            return False
        total = sum(sizes)
        new = total + event.size().width() - event.oldSize().width()
        if total <= 0 or new <= 0:
            return False
        ours = len(self._applied) == 3 and all(
            abs(a - b) <= 4 for a, b in zip(sizes, self._applied, strict=True)
        )
        # 有欄收起或重開：記住的比例過期了（收起的欄寬是 0，下面算出來也維持 0）
        reopened = [bool(w) for w in self._wanted] != [bool(w) for w in sizes]
        if reopened or (not self._pending and not ours):
            self._wanted = sizes
        wanted = self._wanted or sizes
        left, right = (
            max(wanted[i] * new / sum(wanted), min(wanted[i], SIDE_COLUMN_FLOOR)) for i in (0, 2)
        )
        self._applied = [round(left), round(max(new - left - right, 1)), round(right)]
        self._pending = True
        generation = self._generation
        QTimer.singleShot(0, obj, lambda: self._apply(obj, generation))  # 等它分配完再套用
        return False

    def _apply(self, columns, generation: int) -> None:
        if generation != self._generation:
            return
        self._pending = False
        columns.setSizes(self._applied)
        self._applied = columns.sizes()  # 實際套用的可能被最小寬度調整過


class DockingHost:
    def __init__(self, window: QMainWindow, ctx: AppContext) -> None:
        self.window = window
        self.ctx = ctx
        # 由 TabOverflowWatcher 決定按鈕可見性。啟用 QtAds 的動態選單旗標會在
        # markTabsMenuOutdated() 排隊更新時，把仍有用途的結果區選單再次藏起來。
        ads.CDockManager.setConfigFlags(
            ads.CDockManager.DefaultOpaqueConfig
            | ads.CDockManager.FocusHighlighting
            | ads.CDockManager.EqualSplitOnInsertion
            | ads.CDockManager.AlwaysShowTabs
        )
        self.manager = ads.CDockManager(window)
        self.apply_outer_margins()
        theme = ctx.services.get("theme")
        self._outlines: list = []
        if theme is not None:
            theme.changed.connect(self._on_theme_changed)
        self._grips: list = []
        # 放大之前的大小，「還原」用。之後又用別的方式改了大小就作廢（見 _forget_maximized）
        self._ratio_before_max: float | None = None
        self._ratio_before_zoom: float | None = None  # 結果區放大之前的比例
        self._saved_sizes: dict[str, list[int]] = {}
        self._watched_splitters: set[int] = set()
        self._dbl_filter = DoubleClickFilter(self.toggle_canvas_maximized)
        self.manager.dockAreaCreated.connect(self._on_area_created)
        # QtAds 內建樣式表會蓋掉我們的主題，清掉它，改由 base.qss.tpl 統一管理
        self.manager.setStyleSheet("")
        # 換主題時 QtAds 會把它自己的預設樣式表又裝回來（一萬多字元，用 palette() 的顏色），
        # 蓋過我們的主題：從深色切到淺色，面板的底就變成一片灰色。裝回來的時機不固定，
        # 所以不去猜，直接盯著管理員：樣式表一變成非空就清掉
        self._style_guard = _ClearManagerStyle(self.manager, self._restyle_tab_buttons)
        self.manager.installEventFilter(self._style_guard)
        self._column_guard = _ProportionalColumns(self.manager)
        self.manager.stateRestored.connect(self.guard_columns)  # 還原版面會換掉分割器
        self.docks: dict[str, ads.CDockWidget] = {}
        self._center_area = None
        self.areas: dict[str, object] = {}
        self._default_state: QByteArray | None = None
        self._startup_panels: frozenset[str] = frozenset()
        self._default_topology: tuple | None = None
        # 內建工作區的版面快取：{打開的面板集合: QtAds 狀態}。第一次切過去才慢（要全開再關），
        # 之後直接還原那份狀態，不必每次把二十幾個面板全部開了又關
        self._workspace_states: dict[frozenset[str], QByteArray] = {}
        # 目前的版面結構是不是「預設版面的子集」（內建工作區切來切去、沒被還原成別的結構）。
        # 是的話切換內建工作區只要開關面板，不必還原整個版面（還原要 0.8 秒）
        self._pristine = False
        self._panels_connected = False
        self._was_running = False
        # 啟動時已載入的外掛不會再觸發 panels.changed。趁 CommandActions 還沒建立，
        # 補齊「顯示面板」，避免每個外掛都重建一次整份選單。內建命令會自動略過。
        for spec in ctx.panels:
            self._register_show_command(spec)

    def _on_theme_changed(self, _tokens) -> None:
        self.apply_outer_margins()  # 介面縮放改變，縫的寬度也變
        for outline in self._outlines:
            if _alive(outline):
                outline._schedule_sync()  # 只改圓角也要擦去底下舊的外框

    OUTER_GAP_FALLBACK = 8

    def apply_outer_margins(self) -> None:
        """最外圍的留白：左、右、下和「面板之間的縫」（space.2）一樣寬，看起來四邊一致；
        上面緊貼標題列（標題列自己已經有高度）。以前左、右、下都是 0，卡片直接貼著視窗邊緣，
        而上面又因為標題列太高顯得離很遠。

        用版面的邊距而不是樣式表的 padding：QtAds 的容器不理會後者。"""
        theme = self.ctx.services.get("theme")
        tokens = getattr(theme, "tokens", None) or {}
        gap = int(tokens.get("space.2", self.OUTER_GAP_FALLBACK))
        layout = self.manager.layout()
        if layout is not None:
            layout.setContentsMargins(gap, 0, gap, gap)

    # ── 建立 ───────────────────────────────────────────
    def build_default_layout(self) -> None:
        """依 PanelSpec 的 default_area 與 relative_to 建立所有面板（註冊順序＝建立順序）。

        先把空的停靠元件排好，最後才放內容：樣式表生效時，每搬一次家整棵子樹就重新解析一次樣式，
        裝滿內容才搬，1800 個元件總共要解析八千多次，占開主視窗的一半時間。"""
        self.areas = {}
        specs = list(self.ctx.panels)
        center_spec = next((s for s in specs if s.id == CENTER_PANEL_ID), None)
        if center_spec is not None:
            self._center_area = self.manager.setCentralWidget(self._make_dock(center_spec))
            self.areas[CENTER_PANEL_ID] = self._center_area
        for spec in specs:
            if spec.id == CENTER_PANEL_ID:
                continue
            dock = self._make_dock(spec)
            if spec.relative_to == "root":  # 整個視窗最上方（工具列）
                target = None
            else:
                target = self.areas.get(spec.relative_to) if spec.relative_to else self._center_area
            if spec.default_area == "center" and spec.relative_to:
                area = self.manager.addDockWidgetTabToArea(dock, target)  # 疊成分頁
            else:
                direction = _AREAS.get(spec.default_area, ads.RightDockWidgetArea)
                area = self.manager.addDockWidget(direction, dock, target)
            self.areas[spec.id] = area
        for spec in sorted(
            specs, key=lambda s: s.id != CENTER_PANEL_ID
        ):  # 畫布先建，其餘照註冊順序
            self._fill_dock(spec)
        self.apply_default_sizes()
        self.tidy_title_bars()
        self._default_state = self.manager.saveState()  # 「重設版面」直接還原這份
        self._startup_panels = frozenset(self.docks)
        self._default_topology = self._dock_topology()
        self._pristine = True  # 剛建好的就是預設結構，第一次切換不必再還原一次
        if not self._panels_connected:  # 之後外掛啟用或停用，面板跟著長出或收掉
            self._panels_connected = True
            self.ctx.panels.changed.connect(self.sync_panels)
            self.ctx.results.run_state_changed.connect(self._on_run_state)

    def _dock_topology(self) -> tuple | None:
        """記錄分割方向及各區域的面板；不看分頁順序、開關狀態、選取分頁或欄寬。"""
        panels: set[str] = set()

        def walk(widget) -> tuple:
            if isinstance(widget, ads.CDockAreaWidget):
                tabs = tuple(sorted(dock.objectName() for dock in widget.dockWidgets()))
                panels.update(tabs)
                return "area", tabs, widget.dockAreaFlags().value, widget.allowedAreas().value
            if isinstance(widget, QSplitter):
                return (
                    "split",
                    widget.orientation(),
                    tuple(walk(widget.widget(i)) for i in range(widget.count())),
                )
            raise ValueError("Unexpected docking layout node")

        try:
            # 浮動／自動隱藏面板不在主視窗的分割樹裡，不能走快速路徑。
            if len(self.manager.dockContainers()) != 1:
                return None
            tree = walk(self.manager.rootSplitter())
            return tree if panels == set(self.docks) else None
        except (RuntimeError, ValueError):
            return None

    def _has_default_topology(self) -> bool:
        # QtAds 的拖曳和浮動不會經過 restore_state，不能只相信上次切換留下的旗標。
        return (
            self._default_topology is not None and self._dock_topology() == self._default_topology
        )

    @staticmethod
    def _find_column_splitter(splitter) -> QSplitter | None:
        """往下找「橫向、剛好三欄」的分割器（左欄、畫布欄、右欄）。"""
        if splitter is None:
            return None
        if splitter.orientation() == Qt.Orientation.Horizontal and splitter.count() == 3:
            return splitter
        for i in range(splitter.count()):
            child = splitter.widget(i)
            if isinstance(child, QSplitter):
                found = DockingHost._find_column_splitter(child)
                if found is not None:
                    return found
        return None

    def _make_dock(self, spec: PanelSpec) -> ads.CDockWidget:
        """空的停靠元件。排進版面之後再用 `_fill_dock` 放內容。"""
        dock = ads.CDockWidget(self.manager, self.ctx.panel_title(spec))
        dock.setObjectName(spec.id)  # QtAds 靠 objectName 還原版面，一定要穩定
        # 內容往內縮一圈，圓角面板的角才不會被方形的內容蓋住
        layout = dock.layout()
        if layout is not None:
            m = DOCK_MARGIN
            if spec.id == "app.toolbar":
                m = TOOLBAR_MARGIN
            elif spec.id == CENTER_PANEL_ID:
                m = CANVAS_DOCK_MARGIN  # 功能區卡片的邊留小一點
            top = 0 if spec.id == "app.toolbar" else m  # 功能區的分頁列貼著視窗上緣，不留空
            layout.setContentsMargins(m, top, m, m)
        if spec.id == CENTER_PANEL_ID:
            dock.setFeature(ads.CDockWidget.DockWidgetClosable, False)
        self._style_tab_close(dock)
        if spec.id == CENTER_PANEL_ID:  # 雙擊畫布分頁＝畫布最大化／還原
            dock.tabWidget().installEventFilter(self._dbl_filter)
        if spec.id == "app.toolbar":  # 工具列不要分頁方框，只留下面的卡片
            dock.setFeature(ads.CDockWidget.NoTab, True)
        self.docks[spec.id] = dock
        return dock

    def _fill_dock(self, spec: PanelSpec) -> None:
        dock = self.docks[spec.id]
        try:
            widget = spec.factory(self.ctx)
        except Exception as exc:  # 一個面板建不起來，不能讓整個視窗（或外掛的啟用）跟著失敗
            log.exception("面板 %s 建立失敗", spec.id)
            widget = self._failed_panel(spec, exc)
        dock.setWidget(widget)
        install_content_reveal(dock, self.ctx)  # 每個頁籤的內容都從後面慢慢出來（motion.py）
        # 面板自己想知道「被關掉」（不是被別的分頁蓋住）：被蓋住的面板關掉時不會收到 hideEvent
        on_closed = getattr(widget, "on_dock_closed", None)
        if callable(on_closed):
            dock.closed.connect(lambda: on_closed())
        self._make_transparent(dock)

    def _failed_panel(self, spec: PanelSpec, exc: BaseException) -> QWidget:
        """面板的工廠函式出錯時，放這個說明頁當替身：白話說明，技術細節收在下面。"""
        from PySide6.QtWidgets import QLabel, QVBoxLayout

        ctx = self.ctx
        panel = QWidget()
        panel.setObjectName("PanelFailed")
        layout = QVBoxLayout(panel)
        title = QLabel(ctx.tr("panel.failed.title", title=ctx.panel_title(spec)))
        title.setProperty("qcsRole", "title")
        title.setWordWrap(True)
        body = QLabel(ctx.tr("panel.failed.body"))
        body.setProperty("qcsRole", "warning")
        body.setWordWrap(True)
        detail = QLabel(ctx.tr("panel.failed.detail", detail=f"{type(exc).__name__}: {exc}"))
        detail.setProperty("qcsRole", "muted")
        detail.setWordWrap(True)
        detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        for label in (title, body, detail):
            layout.addWidget(label)
        layout.addStretch(1)
        return panel

    @staticmethod
    def _make_transparent(dock: ads.CDockWidget) -> None:
        """QtAds 把面板包在捲動區裡，捲動區和面板預設自己填滿底色（方角），改成透明。"""
        from PySide6.QtWidgets import QFrame, QScrollArea

        area = dock.findChild(QScrollArea, "dockWidgetScrollArea")
        if area is not None:
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.viewport().setAutoFillBackground(False)
            if area.widget() is not None:
                area.widget().setAutoFillBackground(False)

    def _restyle_tab_buttons(self) -> None:
        """每個分頁的關閉鈕都重新整理（換主題、QtAds 又裝回它的圖示之後）。"""
        for dock in list(self.docks.values()):
            with contextlib.suppress(RuntimeError):  # 面板剛被 QtAds 刪掉
                self._style_tab_close(dock)

    @staticmethod
    def _style_tab_close(dock: ads.CDockWidget) -> None:
        """分頁的關閉鈕：把方框 X 圖示換成文字 ✕，樣式表才能把它畫成圓形小按鈕。

        不用乘號 ×：它由中文字型畫，換字型大小就跟著變（微軟正黑體的比 Noto Sans TC 的小三成）。"""
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QPushButton

        tab = dock.tabWidget()
        label = tab.findChild(QWidget, "dockWidgetTabLabel")
        if label is not None and hasattr(label, "setElideMode"):  # 分頁名稱不要被截成「機率直…」
            label.setElideMode(Qt.TextElideMode.ElideNone)
        button = tab.findChild(QPushButton, "tabCloseButton")
        if button is not None:
            button.setIcon(QIcon())
            button.setText("✕")

    def guard_columns(self) -> None:
        """讓目前的三欄分割器跟著視窗等比例伸縮（重裝同一個過濾器不會重複）。"""
        columns = self._find_column_splitter(self.manager.rootSplitter())
        if columns is not None:
            columns.installEventFilter(self._column_guard)

    def apply_default_sizes(self) -> None:
        """依視窗大小分配預設比例：左窄、中寬、右中等；上面的畫布高、下面的結果矮。"""
        width = max(self.window.width(), 1000)
        height = max(self.window.height(), 700)
        columns = self._find_column_splitter(self.manager.rootSplitter())

        def sizes(panel_id: str, parts: list[float], total: int) -> None:
            # 每次都向面板現在所在的區域要，不用建立時存下的 self.areas：
            # 還原版面或切換工作區後，QtAds 會刪掉舊的區域物件，存著的參照就失效了
            area = _area_of(self.docks.get(panel_id))
            if area is None:
                return
            try:
                self.manager.setSplitterSizes(area, [int(total * p) for p in parts])
            except RuntimeError:
                log.warning("面板 %s 所在的區域已不存在，略過調整大小", panel_id)

        self.guard_columns()
        self._column_guard.reset(self.window.width())
        if columns is not None:  # 最外層：左 | 中 | 右
            # 開關整欄後 Qt 會等到下一輪才增減分隔把手。先同步一次，讓稍後
            # 還原記憶比例時拿到扣掉「目前」把手的可用寬度。
            columns.refresh()
            total = columns.width() if columns.isVisible() and columns.width() > 300 else width
            columns.setSizes([int(total * p) for p in (0.21, 0.50, 0.29)])
            width = int(total * 0.50)  # 下面各行用「畫布欄」的寬度來分
        bar = self._toolbar_fraction(height)
        sizes("app.toolbar", [bar, 1 - bar], height)  # 最上面：功能區 / 其餘
        sizes("gates.palette", [0.55, 0.45], height)  # 左邊：閘清單 / 閘屬性
        sizes(
            "circuit.canvas", [0.78, 0.22], height
        )  # 中央：畫布 / 下方結果（還沒有結果時，結果區小一點）
        self._ratio_is_auto = True
        self.set_canvas_ratio(0.78, auto=True)  # 用實際高度再校正一次，之後才量得準
        sizes("code.view", [0.42, 0.58], height)  # 右邊：程式碼 / 實驗設定（設定卡片較高）

    def _toolbar_fraction(self, total: int) -> float:
        """功能區需要的高度（含卡片四周的留白）占 total 的比例。"""
        dock = self.docks.get("app.toolbar")
        widget = dock.widget() if dock is not None else None
        needed = widget.needed_height() if hasattr(widget, "needed_height") else 0
        if needed <= 0:
            return 0.075
        return min(0.4, (needed + 2 * TOOLBAR_MARGIN + 2) / max(total, 1))

    def fit_toolbar_height(self) -> None:
        """功能區展開／收合後，把它所在的區域調成剛好的高度。"""
        area = _area_of(self.docks.get("app.toolbar"))
        if area is None:
            return
        height = max(self.window.height(), 1)
        bar = self._toolbar_fraction(height)
        try:
            self.manager.setSplitterSizes(area, [int(height * bar), int(height * (1 - bar))])
        except RuntimeError:
            log.warning("工具列所在的區域已不存在，略過調整高度")

    # ── 操作 ───────────────────────────────────────────
    def show_panel(self, panel_id: str) -> bool:
        dock = self.docks.get(panel_id)
        if dock is None:
            return False
        had_results = self._results_shown()
        dock.toggleView(True)
        area = _area_of(dock)
        if area is not None:
            area.setCurrentDockWidget(dock)
        self._results_picked(area, animate=had_results)  # 結果區剛打開就直接是最後的大小
        return True

    def hide_panel(self, panel_id: str) -> None:
        dock = self.docks.get(panel_id)
        if dock is not None:
            dock.toggleView(False)

    def is_panel_open(self, panel_id: str) -> bool:
        dock = self.docks.get(panel_id)
        return dock is not None and not dock.isClosed()

    def open_panel_ids(self) -> list[str]:
        return [pid for pid in self.docks if self.is_panel_open(pid)]

    def toggle_actions(self) -> dict[str, Any]:
        """每個面板的「顯示／隱藏」勾選動作（給選單用）。"""
        return {pid: dock.toggleViewAction() for pid, dock in self.docks.items()}

    # ── 存取版面 ───────────────────────────────────────
    # ── 外掛面板：執行中加入、移除 ─────────────────────
    def _place_panel(self, spec: PanelSpec, dock: ads.CDockWidget):
        """依註冊位置停靠，還原後一律重新取得目標分區。"""
        if spec.relative_to == "root":
            target = None
        else:
            target = _area_of(self.docks.get(spec.relative_to or CENTER_PANEL_ID))
            if target is None:
                target = _area_of(self.docks.get(CENTER_PANEL_ID))
        if spec.default_area == "center" and target is not None:
            return self.manager.addDockWidgetTabToArea(dock, target)
        direction = _AREAS.get(spec.default_area, ads.RightDockWidgetArea)
        return self.manager.addDockWidget(direction, dock, target)

    def add_panel(self, spec: PanelSpec) -> bool:
        """在執行中加入一個面板（外掛啟用時）。回傳是否成功。"""
        if spec.id in self.docks:
            return False
        dock = self._make_dock(spec)
        try:
            area = self._place_panel(spec, dock)
        except RuntimeError:
            log.exception("面板 %s 無法加入", spec.id)
            self.docks.pop(spec.id, None)
            return False
        self.areas[spec.id] = area
        self._fill_dock(spec)
        self.tidy_title_bars()
        return True

    def remove_panel(self, panel_id: str) -> bool:
        """在執行中移除一個面板（外掛停用時）：從停靠區拿掉並銷毀，空掉的區域由 QtAds 收掉。"""
        dock = self.docks.pop(panel_id, None)
        if dock is None:
            return False
        self.areas.pop(panel_id, None)
        try:
            self.manager.removeDockWidget(dock)
        except RuntimeError:
            log.warning("面板 %s 已經不在停靠區裡", panel_id)
        dock.deleteLater()
        self.tidy_title_bars()
        return True

    def sync_panels(self) -> None:
        """面板註冊表有變動（外掛啟用或停用）：讓停靠區的面板和註冊表一致，
        並為新的外掛面板加上「顯示面板：…」命令（命令的擁有者是外掛，停用時一起移除）。"""
        specs = {s.id: s for s in self.ctx.panels}
        # 依註冊規格新增或移除外掛面板，不算使用者拖動版面。只更新原本符合預設的結構。
        was_default = self._pristine and self._has_default_topology()
        self._workspace_states.clear()
        for panel_id in [p for p in self.docks if p not in specs]:
            self.remove_panel(panel_id)
        for spec in specs.values():
            if spec.id in self.docks:
                continue
            if self.add_panel(spec):
                self._register_show_command(spec)
        if was_default:
            self._default_topology = self._dock_topology()

    def _register_show_command(self, spec: PanelSpec) -> None:
        command_id = f"view.show_panel.{spec.id}"
        if command_id in self.ctx.commands:
            return
        title = self.ctx.panel_title(spec)
        self.ctx.commands.register(
            Command(
                id=command_id,
                title_key=f"cmd.view.show_panel.{spec.id}",  # 沒有這個字串，改用下面的文字
                title_literal=self.ctx.tr("view.show_panel.plugin", title=title),
                category="cat.view",
                handler=lambda _cc, panel_id=spec.id: self.show_panel(panel_id),
                keywords=("panel", "show", "面板", "顯示", "開啟", title),
                owner=spec.owner,
            )
        )

    def _on_area_created(self, area) -> None:
        """每個新建的面板區域都蓋上一層資料夾輪廓，並讓分頁離卡片左緣留一段。"""
        bar = _title_bar(area)
        layout = bar.layout() if bar is not None else None
        if layout is not None:
            layout.insertSpacing(0, TAB_INSET)
        else:  # 拿不到標題列也照樣加上外框與下緣把手；只是分頁少了左邊的留白
            log.warning("新面板區域的標題列無法取得，分頁左側不留白")
        self._outlines = [o for o in self._outlines if _alive(o)]
        self._outlines.append(FolderOutline(area, self.ctx))
        self._grips = [g for g in self._grips if _alive(g)]
        self._grips.append(BottomGrip(area, self.ctx))
        # 一定要保留參照：Python 物件被回收後，事件回呼拿到的是沒有屬性的空殼（切換主題時就會當掉）
        self._tab_watchers = [w for w in getattr(self, "_tab_watchers", []) if _alive(w)]
        self._tab_watchers.append(TabOverflowWatcher(area, self))
        snap = TabScrollSnap(area, self.ctx.settings)
        snap.pressed.connect(self._hold_divider)
        snap.picked.connect(self._results_picked)
        self._tab_watchers.append(snap)

    # ── 版面比例預設 ───────────────────────────────────
    CANVAS_RATIOS: ClassVar[dict[str, float]] = {
        "circuit": 0.80,
        "balanced": 0.52,
        "results": 0.28,
    }  # 畫布占中央欄高度的比例
    MAXIMIZED_RATIO = 0.94
    RESULT_RATIO = 0.48  # 第一次有結果時，畫布占的比例（結果圖要有足夠的高度才讀得清楚）
    _ratio_is_auto = False  # 目前的上下比例是程式設的；使用者拖過、或選了預設比例就不是

    def _center_splitter(self):
        """電路畫布和結果面板所在的上下分割器，以及畫布區域在其中的位置。"""
        area = _area_of(self.docks.get(CENTER_PANEL_ID))
        if area is None:
            return None, -1
        splitter = area.parentWidget()
        while splitter is not None and not isinstance(splitter, QSplitter):
            splitter = splitter.parentWidget()
        if splitter is None or splitter.orientation() != Qt.Orientation.Vertical:
            return None, -1
        return splitter, splitter.indexOf(area)

    def _watch_drag(self, splitter) -> None:
        """記下使用者有沒有親手拖過分隔線。中央那一條用來決定要不要自動拉大結果區。

        以前用「目前比例和程式設的比例差多少」判斷，但改變視窗大小時分割器會因各區的最小高度
        而改變比例（實測 1360×820 縮到 1280×720：0.78 → 0.74），就被誤判成使用者拖過，
        第一次有結果時結果區不會拉大，小視窗下直方圖只剩一條縫。splitterMoved 只在拖分隔線時
        發出（setSizes 與彈簧滑動都不會），才是可靠的訊號。

        用 C++ 物件的位址辨識：同一個分割器每次拿到的 Python 包裝可能不同，id() 會被別的物件重複使用。"""
        key, watched = _cpp_id(splitter), self._watched_splitters
        if key in watched:
            return
        watched.add(key)
        splitter.splitterMoved.connect(lambda *_: self._on_dragged(key))
        splitter.destroyed.connect(lambda *_: watched.discard(key))

    def _on_dragged(self, key: int) -> None:
        """親手調過大小就不再是「放大中」（和作業系統的視窗一樣）。中央和右欄各管各的。"""
        center, _index = self._center_splitter()
        if center is not None and _cpp_id(center) == key:
            self._ratio_is_auto = False
            self._ratio_before_max = self._ratio_before_zoom = None
        else:
            self._saved_sizes.clear()

    def _forget_maximized(self) -> None:
        """換了版面：放大之前的大小是上一個版面的，下一次按「最大化」要放大，不是跳回那個大小。"""
        self._ratio_before_max = self._ratio_before_zoom = None
        self._saved_sizes.clear()

    def _results_heights(self, splitter, index: int) -> tuple[int, int]:
        """目前顯示的結果面板需要的高度（含分頁列等外框）：（無論如何都要有的, 有空間時想要的）。

        面板可以用 wanted_heights() 自己說；沒有的話，想要的是最小高度（不用捲動），沒有硬性的下限。"""
        other = splitter.widget(1 - index)
        current = getattr(other, "currentDockWidget", lambda: None)()
        content = current.widget() if current is not None else None
        if content is None or current.height() <= 0:
            return 0, 0
        other.layout().activate()  # 剛打開時分頁列還沒長到字要的高度，照那時候量，圖會少幾個像素
        # QtAds 把面板包在捲動區裡，四周還有留白：外框＝停靠元件高度 − 捲動區可見高度。
        # 面板比可見範圍高時不能用面板本身的高度量（那樣外框會算成 0，結果區少 24 px）
        shown = content.parentWidget()
        inner = current.height() - (shown.height() if shown is not None else content.height())
        frame = max(other.height() - current.height(), 0) + max(inner, 0)
        ask = getattr(content, "wanted_heights", None)
        if callable(ask):
            least, wanted = ask()
            return least + frame, wanted + frame
        return 0, max(content.minimumHeight(), content.minimumSizeHint().height()) + frame

    def _results_shown(self) -> bool:
        splitter, index = self._center_splitter()
        return (
            splitter is not None
            and splitter.count() == 2
            and not splitter.widget(1 - index).isHidden()
        )

    def ratio_is_automatic(self) -> bool:
        """目前的上下比例是程式設的（不是使用者拖過或選過的）：之後還可以自動調整。"""
        return self._ratio_is_auto

    def _results_picked(self, area, *, animate: bool = True) -> None:
        """使用者選了結果區的面板（點分頁、用選單或命令打開）：還是一開始的兩成高就拉大。

        狀態向量、布洛赫球不用執行就有圖，掃描、比較、模型、VQE 有自己的計算。等第一次執行才拉大的話，
        1280×720 時切過去只有 123 px，圖幾乎都在畫面外。拉大過一次之後，換分頁時分界不再跟著跳。"""
        splitter, index = self._center_splitter()
        if area is None or splitter is None or splitter.count() != 2:
            return
        results = splitter.widget(1 - index)
        if results is not area and not results.isAncestorOf(area):
            return
        splitter.refresh()  # 結果區可能剛打開，還沒有排到高度
        ratio = self.canvas_ratio()
        if ratio is not None and ratio > self.RESULT_RATIO:
            self.expand_results(animate=animate)

    def _hold_divider(self) -> None:
        """按住分頁時，還在滑動的分界停在原地：分頁列從滑鼠底下移走的話，拖曳會放到別的位置。"""
        splitter, _index = self._center_splitter()
        if splitter is not None:
            self.glide_sizes(splitter, splitter.sizes())

    def expand_results(self, *, animate: bool = False) -> bool:
        """有結果了：把結果區拉大。使用者親手拖過分隔線（或選了預設比例）就不動，手動優先。
        只會拉大，不會縮小；已經夠大、或目前沒有顯示結果就回傳 False。

        視窗矮的時候（例如 1280×720），RESULT_RATIO 給結果的高度不夠直方圖用，就再讓畫布讓出來，
        但先保住畫布的最小高度（每條量子線都要看得到）。量子位元多到兩邊放不下時，圖要整張看得到，
        畫布可以捲動。"""
        if not self.ratio_is_automatic() or not self._results_shown():
            return False
        splitter, index = self._center_splitter()
        splitter.refresh()  # 結果區可能剛打開，還沒有排到高度
        total = sum(splitter.sizes())
        if total <= 0:
            return False
        least, wanted = self._results_heights(splitter, index)
        canvas_min = splitter.widget(index).minimumSizeHint().height()
        dock = self.docks.get(CENTER_PANEL_ID)
        if dock is not None and dock.widget() is not None:
            canvas_min = max(canvas_min, dock.widget().minimumSizeHint().height())
        canvas = min(int(total * self.RESULT_RATIO), max(total - wanted, canvas_min), total - least)
        if splitter.sizes()[index] <= canvas:
            return False
        return self.set_canvas_ratio(canvas / total, auto=True, animate=animate)

    def glide_sizes(self, splitter, sizes: list[int], animate: bool = False) -> None:
        """把分割器的各區塊設成 sizes；animate=True 用彈簧滑過去（動態不是「開」就直接設定）。"""
        from qcs.gui.docking.splitter_glide import SplitterGlide

        glides = self.__dict__.setdefault("_glides", {})
        key = id(splitter)
        glide = glides.get(key)
        if glide is not None and glide._splitter is not splitter:
            glide = None
        if not animate:
            if glide is not None:
                glide.stop()  # 還在滑的話，下一格又會把大小拉走
            splitter.setSizes(sizes)
            return
        if glide is None:
            glide = glides[key] = SplitterGlide(self.ctx, splitter)
        glide.to(sizes)

    def set_canvas_ratio(
        self, fraction: float, *, auto: bool = False, animate: bool = False
    ) -> bool:
        """設定中央欄「電路畫布 / 結果」的上下比例（畫布占 fraction）。
        auto=True 是程式自己調的；其他情況視為使用者的選擇，之後不再自動改。
        animate=True：用彈簧滑過去（使用者按的：畫布最大化／還原、三種版面比例）。"""
        splitter, index = self._center_splitter()
        if splitter is None or splitter.count() != 2:
            return False
        splitter.refresh()  # 結果區剛開啟或收起，分隔把手也會改變可用高度
        total = sum(splitter.sizes())
        if total <= 0:
            return False
        self._ratio_before_max = self._ratio_before_zoom = None
        self._watch_drag(splitter)
        top = round(total * min(max(fraction, 0.1), 0.95))
        sizes = [total - top, top] if index == 1 else [top, total - top]
        self.glide_sizes(splitter, sizes, animate)
        self._ratio_is_auto = auto
        return True

    def canvas_ratio(self) -> float | None:
        splitter, index = self._center_splitter()
        if splitter is None:
            return None
        sizes = splitter.sizes()
        total = sum(sizes)
        return sizes[index] / total if total else None

    def toggle_panel_maximized(self, panel_id: str, share: float = 0.9) -> bool:
        """讓某個面板在它所在的上下分割裡占大部分高度；再按一次還原成原本的高度。"""
        area = _area_of(self.docks.get(panel_id))
        splitter = self._vertical_splitter_of(area)
        if splitter is None:
            return False
        if self._restore_panel(panel_id, animate=True):
            return True
        columns = self._find_column_splitter(self.manager.rootSplitter())
        sizes = splitter.sizes()
        total, index = sum(sizes), splitter.indexOf(area)
        if total <= 0 or splitter.count() < 2:
            return False
        self._saved_sizes[panel_id] = sizes
        self._watch_drag(splitter)
        self._widen_column_of(area, columns, panel_id)
        rest = (total - int(total * share)) // (splitter.count() - 1)
        self.glide_sizes(
            splitter,
            [int(total * share) if i == index else rest for i in range(splitter.count())],
            animate=True,  # 展開：面板長大、其他面板縮小，邊界滑過去
        )
        return True

    @staticmethod
    def _vertical_splitter_of(area) -> QSplitter | None:
        """面板區域所在的上下分割器。"""
        splitter = area.parentWidget() if area is not None else None
        while splitter is not None and not isinstance(splitter, QSplitter):
            splitter = splitter.parentWidget()
        if splitter is None or splitter.orientation() != Qt.Orientation.Vertical:
            return None
        return splitter

    def _restore_panel(self, panel_id: str, *, animate: bool) -> bool:
        """展開過的面板還原成原本的高度，它那一欄的寬度也還原。沒有展開過就回傳 False。"""
        saved = self._saved_sizes.pop(panel_id, None)
        cols_saved = self._saved_sizes.pop(f"{panel_id}:columns", None)
        columns = self._find_column_splitter(self.manager.rootSplitter())
        if cols_saved is not None and columns is not None and len(cols_saved) == columns.count():
            self.glide_sizes(columns, cols_saved, animate)
        splitter = self._vertical_splitter_of(_area_of(self.docks.get(panel_id)))
        if saved is None or splitter is None or len(saved) != splitter.count():
            return False
        self.glide_sizes(splitter, saved, animate)
        return True

    def leave_maximized(self) -> None:
        """還原放大的畫布和展開的面板。放大是暫時的：換工作區之前先還原，不然會帶到別的工作區，
        又被記成使用者調過的比例。"""
        if self._ratio_before_max is not None:
            self.set_canvas_ratio(self._ratio_before_max)
        for panel_id in [key for key in self._saved_sizes if not key.endswith(":columns")]:
            self._restore_panel(panel_id, animate=False)
        self._saved_sizes.clear()

    def _widen_column_of(self, area, columns, panel_id: str, share: float = 0.78) -> None:
        """展開面板時，連它所在的那一欄也撐寬（長行才不會被截在原本的窄欄裡）。"""
        if columns is None or columns.count() < 2:
            return
        node = area
        while node is not None and node.parentWidget() is not columns:
            node = node.parentWidget()
        if node is None:
            return  # 面板不在這個三欄分割器裡
        index = columns.indexOf(node)
        sizes = columns.sizes()
        total = sum(sizes)
        if index < 0 or total <= 0:
            return
        self._saved_sizes[f"{panel_id}:columns"] = sizes
        self._watch_drag(columns)
        wide = int(total * share)
        rest = (total - wide) // (columns.count() - 1)
        self.glide_sizes(
            columns, [wide if i == index else rest for i in range(columns.count())], animate=True
        )

    def toggle_canvas_maximized(self) -> None:
        """電路畫布最大化／還原（雙擊畫布分頁，或用命令）。"""
        if self._ratio_before_max is not None:
            self.set_canvas_ratio(self._ratio_before_max, animate=True)
            return
        splitter, index = self._center_splitter()
        if splitter is None or splitter.count() != 2 or (total := sum(splitter.sizes())) <= 0:
            return
        current = splitter.sizes()[index] / total
        # 結果區有最小高度，視窗矮的時候到不了 MAXIMIZED_RATIO
        room = 1 - splitter.widget(1 - index).minimumSizeHint().height() / total
        if current >= min(self.MAXIMIZED_RATIO, room) - 0.01:
            # 已經最大、又沒有記錄（自己拖的，或上次關閉時就放大了）：按了要有反應
            self.set_canvas_ratio(self.CANVAS_RATIOS["balanced"], animate=True)
            return
        self.set_canvas_ratio(self.MAXIMIZED_RATIO, animate=True)
        self._ratio_before_max = current  # 要在設定之後：設定比例會讓舊的記錄作廢

    def _results_come_first(self, splitter, index: int) -> bool:
        """結果區已經是「結果優先」的大小，或畫布已經縮到最小（視窗矮、量子位元多時到不了）。"""
        total = sum(splitter.sizes())
        smallest = splitter.widget(index).minimumSizeHint().height() / max(total, 1)
        first = max(self.CANVAS_RATIOS["results"], smallest)
        return splitter.sizes()[index] / max(total, 1) <= first + 0.01

    def results_zoomed(self, panel_id: str) -> bool | None:
        """結果區是不是已經放大了。這個面板不在畫布下方那一格（拖到別處、變成獨立視窗）時是 None：
        畫布和結果的比例和它無關。"""
        splitter, index = self._center_splitter()
        area = _area_of(self.docks.get(panel_id))
        if splitter is None or splitter.count() != 2 or area is None:
            return None
        below = splitter.widget(1 - index)
        if _cpp_id(below) != _cpp_id(area) and not below.isAncestorOf(area):
            return None
        return self._ratio_before_zoom is not None or self._results_come_first(splitter, index)

    def toggle_results_zoom(self) -> None:
        """結果區放大到「結果優先」／還原（直方圖右上角的按鈕，或用命令）。
        和畫布最大化不同，它是三種版面比例之一：工作區會記住，不算暫時的。"""
        splitter, index = self._center_splitter()
        if splitter is None or splitter.count() != 2:
            return
        back = self._ratio_before_zoom
        if back is None and self._results_come_first(splitter, index):
            back = self.CANVAS_RATIOS["balanced"]  # 自己選的，或上次就停在這裡：按了要有反應
        if back is not None:
            self.set_canvas_ratio(back, animate=True)
            return
        current = self.canvas_ratio()
        self.set_canvas_ratio(self.CANVAS_RATIOS["results"], animate=True)
        self._ratio_before_zoom = current  # 要在設定之後：設定比例會讓舊的記錄作廢

    def top_tabs_center(self) -> int | None:
        """最上面那排面板的分頁中線（視窗座標）；沒有看得到的面板就回傳 None。"""
        rows = []
        for dock in self.docks.values():
            area = _area_of(dock)
            if area is None or not dock.isVisible() or area.window() is not self.window:
                continue  # 沒打開、被別的分頁蓋住，或浮動在別的視窗
            top = area.mapTo(self.window, area.rect().topLeft()).y()
            rows.append((top, dock.mapTo(self.window, dock.rect().topLeft()).y()))
        return sum(min(rows)) // 2 if rows else None

    def refresh_toolbar_outline(self) -> None:
        """功能區換了分頁：外框的凸起跟著移（FolderOutline 只認得 QtAds 自己的分頁切換）。"""
        dock = self.docks.get("app.toolbar")
        area = _area_of(dock)
        if area is None:
            return
        for outline in area.findChildren(FolderOutline):
            outline.sync()

    def tidy_title_bars(self) -> None:
        """工具列沒有分頁，它所在區域的標題列是空的一條，收起來。每次版面變動後都要做，
        因為還原版面時 QtAds 會重建區域物件。"""
        area = _area_of(self.docks.get("app.toolbar"))
        # 還原版面之後，PySide 有時把新的區域包成普通的 QWidget（沒有 dockWidgetsCount）：略過這次，
        # 版面排好之後的下一次整理會處理
        count = getattr(area, "dockWidgetsCount", None)
        if area is not None and callable(count) and count() == 1:
            bar = _title_bar(area)
            if bar is not None:
                was_visible = bar.isVisible()
                bar.hide()
                # QtAds 還原時短暫顯示空標題列。功能區不受過場遮罩保護，
                # 要在首幀前收回這一列的高度，不能等下一輪 LayoutRequest。
                if was_visible and (layout := area.layout()) is not None:
                    layout.activate()
        self.lock_toolbar_handle()

    def lock_toolbar_handle(self) -> None:
        """功能區和下面面板之間的分隔把手：功能區的高度是自己算好的（展開／收合時自動調整），
        不需要也不該被拖動；停用之後滑鼠移上去不會出現那條橘色長線、也不會變成拖曳游標。"""
        from PySide6.QtWidgets import QSplitter

        area = _area_of(self.docks.get("app.toolbar"))
        if area is None:
            return
        try:
            splitter = area.parentWidget()
            if not isinstance(splitter, QSplitter):
                return
            index = splitter.indexOf(area)
            if 0 <= index < splitter.count() - 1:
                handle = splitter.handle(index + 1)
                handle.setEnabled(False)
                handle.unsetCursor()
        except (RuntimeError, AttributeError):
            pass  # 區域正在被 QtAds 重建：下一次版面變動後會再鎖一次

    def apply_panels(self, panel_ids, *, results_tab: str | None = None) -> None:
        """回到預設版面，再只顯示指定的面板（內建工作區用）。畫布一定保留。"""
        self._forget_maximized()
        wanted = set(panel_ids) | {CENTER_PANEL_ID}
        key = frozenset(wanted)
        # 中間會把二十幾個面板開了又關：先停止重繪，做完再一次畫出來，
        # 不然每開關一個面板就重畫一次整個視窗
        was_enabled = self.window.updatesEnabled()  # 外層（切換工作區）可能已經停止重繪了
        self.window.setUpdatesEnabled(False)
        try:
            if (
                self._pristine
                and self._has_default_topology()
                and self._toggle_only(wanted, results_tab)
            ):
                return
            cached = self._workspace_states.get(key)
            if cached is not None and self._restore_cached(cached, wanted):
                self._pristine = True
                return
            self.reset_layout(reopen=False)
            for pid, dock in self.docks.items():
                if dock.isClosed() == (pid in wanted):  # 狀態不同才切換
                    dock.toggleView(pid in wanted)
            self.tidy_title_bars()
            self._pristine = self._has_default_topology()
            if self._pristine:
                self._workspace_states[key] = self.manager.saveState()
        finally:
            if not self.window.isVisible():
                self._hide_empty_splitters()
            self.window.setUpdatesEnabled(was_enabled)

    def _hide_empty_splitters(self) -> None:
        """關掉一欄裡最後一個面板時，QtAds 會收起整欄，但只在視窗看得到的時候。
        視窗顯示前就關掉的（啟動時直接進入門模式），顯示後右邊三分之一會是空白。"""
        for splitter in reversed(self.manager.findChildren(ads.CDockSplitter)):  # 先裡層再外層
            if not splitter.hasVisibleContent():
                splitter.hide()

    def _toggle_only(
        self, wanted: set[str], results_tab: str | None = None, *, use_defaults: bool = True
    ) -> bool:
        """快路徑：只開關面板、保留版面結構。開完開著的面板不對就回傳 False，由呼叫端走完整流程。"""
        closing, visible_closing, opening = [], [], []
        for pid, dock in self.docks.items():
            if dock.isClosed():
                if pid in wanted:
                    opening.append(dock)
            elif pid not in wanted:
                (visible_closing if dock.isVisible() else closing).append(dock)
        # 先收起背景分頁，避免 QtAds 選到即將關閉的另一張圖表。
        for dock in closing:
            dock.toggleView(False)
        primary = self.docks.get("results.histogram")
        area = _area_of(primary)
        # 自訂版面可以關掉直方圖，仍直接回到結果區原先選取的分頁。
        selected = self.docks.get(results_tab) if results_tab in wanted else None
        if selected is None or _area_of(selected) is not area:
            selected = primary if "results.histogram" in wanted else None
        if not isinstance(area, ads.CDockAreaWidget):
            selected = None
        if selected is not None:
            if selected.isClosed():
                selected.toggleView(True)
                opening.remove(selected)
            elif area.currentDockWidget() is not selected:
                area.setCurrentDockWidget(selected)
        for dock in visible_closing:
            dock.toggleView(False)
        for dock in opening:
            if not self._open_result_in_background(dock, selected):
                dock.toggleView(True)
        opened = {pid for pid, dock in self.docks.items() if not dock.isClosed()}
        if opened != wanted:
            return False
        if not use_defaults:
            return True  # 自訂版面會依存檔還原每個分隔器和分頁
        self.apply_default_sizes()
        self.tidy_title_bars()
        if selected is None:
            self.show_primary_result()
        else:
            # 開關面板和調整分隔器都可能重建停靠區，舊的 C++ 物件此時可能已被釋放。
            area = _area_of(selected)
            if not isinstance(area, ads.CDockAreaWidget) or area is not _area_of(primary):
                return False
            if area.currentDockWidget() is not selected:
                area.setCurrentDockWidget(selected)
        return True

    def _open_result_in_background(
        self, dock: ads.CDockWidget, selected: ads.CDockWidget | None
    ) -> bool:
        """還原同一結果區的未選取分頁，不讓 QtAds 依次切到每一張圖表。"""
        pid = dock.objectName()
        if (
            pid not in ALL_PANELS
            or dock is selected
            or not (pid.startswith("results.") or pid == "physics.model")
        ):
            return False
        area = _area_of(dock)
        if (
            selected is None
            or selected.isClosed()
            or not isinstance(area, ads.CDockAreaWidget)
            or area is not _area_of(selected)
            or area.window() is not self.window
            or not area.isVisible()
            or not hasattr(area, "isAutoHide")
            or area.isAutoHide()
            or dock.isVisible()
            or area.currentDockWidget() is dock
            or dock.widget() is None
        ):
            return False
        try:
            # QtAds 的 toggleView(True) 同時會 setCurrentDockWidget。這裡只恢復
            # 已顯示停靠區內的頁籤及開關狀態，保留使用者原先選取的結果。
            dock.setClosedState(False)
            dock.setToggleViewActionChecked(True)
            dock.tabWidget().show()
            area.toggleDockWidgetView(dock, True)
        except (AttributeError, RuntimeError, TypeError):
            # 有些綁定不能直接還原分頁；把開關交還給 QtAds 的完整路徑。
            with contextlib.suppress(AttributeError, RuntimeError, TypeError):
                dock.setClosedState(True)
            return False
        dock.viewToggled.emit(True)
        return True

    def _restore_cached(self, state, wanted: set[str]) -> bool:
        """直接還原快取的版面；結果和預期不同（開著的面板不對）就放棄，回頭走完整流程。"""
        if not self.manager.restoreState(state):
            return False
        opened = {pid for pid, dock in self.docks.items() if not dock.isClosed()}
        if opened != wanted or not self._has_default_topology():
            return False
        self.apply_default_sizes()
        self.tidy_title_bars()
        self.show_primary_result()
        return True

    def panel_states(self) -> dict[str, Any]:
        """面板自己的狀態（例如直方圖顯示計數還是機率）。面板有 save_state() 就會被存下來。"""
        states: dict[str, Any] = {}
        for pid, dock in self.docks.items():
            save = getattr(dock.widget(), "save_state", None)
            if callable(save):
                states[pid] = save()
        return states

    def restore_panel_states(self, states: dict[str, Any]) -> None:
        for pid, state in states.items():
            dock = self.docks.get(pid)
            widget = dock.widget() if dock else None
            restore = getattr(widget, "restore_state", None)
            if callable(restore):
                try:
                    save = getattr(widget, "save_state", None)
                    unchanged = False
                    if callable(save):
                        # 外掛狀態不能直接比較時，仍照原流程還原。
                        with contextlib.suppress(TypeError, ValueError, RuntimeError):
                            unchanged = bool(save() == state)
                    if unchanged:
                        continue  # 相同狀態不必重建圖表或重新繪製
                    restore(state)
                except (KeyError, ValueError, TypeError):
                    log.warning("面板 %s 的狀態無法還原", pid)

    def save_state(self) -> dict[str, Any]:
        center = self.window.frameGeometry().center()
        screen = QGuiApplication.screenAt(center) or self.window.screen()
        return {
            "panel_states": self.panel_states(),
            "screen": screen.name() if screen is not None else "",
            "window_center": [center.x(), center.y()],
            "format_version": LAYOUT_FORMAT_VERSION,
            "dock_state": base64.b64encode(bytes(self.manager.saveState())).decode("ascii"),
            "geometry": base64.b64encode(bytes(self.window.saveGeometry())).decode("ascii"),
            "open_panels": self.open_panel_ids(),
            "all_panels": sorted(self.docks),  # 還原時用來偵測「程式多了或少了面板」
            "canvas_ratio_auto": self.ratio_is_automatic(),
        }

    def _restore_in_place(self, state: QByteArray) -> bool:
        """切回自訂版面，若只是開關面板、選分頁、拖過分隔線，就不重建整棵停靠樹。"""
        if self.manager.isRestoringState() or any(
            glide.gliding() for glide in getattr(self, "_glides", {}).values()
        ):
            return False
        layout = matching_layout(bytes(self.manager.saveState()), bytes(state))
        if (
            layout is None
            or CENTER_PANEL_ID not in layout.opened
            or not layout.opened <= self.docks.keys()
        ):
            return False
        splitters = splitters_for(self.manager.rootSplitter(), layout)
        if splitters is None:
            return False
        results = _area_of(self.docks.get("results.histogram"))
        tab = next((pid for pid in layout.selected if _area_of(self.docks[pid]) is results), None)
        was_enabled = self.window.updatesEnabled()
        self.window.setUpdatesEnabled(False)
        try:
            if not self._toggle_only(set(layout.opened), tab, use_defaults=False):
                return False
            for pid in layout.selected:
                dock = self.docks[pid]
                area = _area_of(dock)
                if not isinstance(area, ads.CDockAreaWidget):
                    return False
                if area.currentDockWidget() is not dock:
                    area.setCurrentDockWidget(dock)
                    if area.currentDockWidget() is not dock:
                        return False
            for splitter, (_, sizes) in zip(splitters, layout.sizes, strict=True):
                splitter.setSizes(list(sizes))
            if layout.focused in layout.selected:
                self.manager.setDockWidgetFocused(self.docks[layout.focused])
            return True
        except (AttributeError, RuntimeError, TypeError):
            return False  # 區域被重建或綁定不支援，交給 QtAds 原本的完整流程
        finally:
            self.window.setUpdatesEnabled(was_enabled)

    def restore_state(self, data: dict[str, Any], *, restore_window_geometry: bool = True) -> bool:
        """還原停靠版面；啟動時也還原主視窗，手動切換工作區時則保留目前視窗。"""
        self._pristine = False
        self._forget_maximized()
        try:
            if data.get("format_version") != LAYOUT_FORMAT_VERSION:
                return False
            saved = data.get("all_panels")
            if not isinstance(saved, list) or not set(saved) <= set(self.docks):
                # 存檔裡有現在沒有的面板（例如外掛被停用了、版本更新拿掉了面板）：還原不了，改用預設版面。
                # 反過來，現在多了新的面板（版本更新新增的）沒關係：舊版面照樣還原，新面板會是關著的，
                # 用命令面板的「顯示面板」打開；不能因為新增面板就把使用者排好的版面全部重設
                return False
            state = QByteArray(base64.b64decode(data["dock_state"]))
            ok = not restore_window_geometry and self._restore_in_place(state)
            if not ok:
                ok = bool(self.manager.restoreState(state))
            geometry = data.get("geometry")
            if restore_window_geometry and geometry:
                self.window.restoreGeometry(QByteArray(base64.b64decode(geometry)))
            self.restore_panel_states(data.get("panel_states", {}))
            self.tidy_title_bars()
            if ok:
                # 舊版沒有記是誰設的：上次關閉時的版面當作程式設的，自己另存的工作區當作使用者要的
                self._ratio_is_auto = bool(data.get("canvas_ratio_auto", restore_window_geometry))
            # last.json 常只改了欄寬或開著的頁籤；結構相同就不用在第一次切換重建全部面板。
            self._pristine = ok and self._has_default_topology()
            return ok
        except (KeyError, ValueError, TypeError):
            log.exception("版面資料不完整")
            return False

    def save_to_file(self, path: Path) -> None:
        data = self.save_state()
        # 返回位置只跟隨上次關閉的視窗，不放進自訂工作區或電路專案。
        workspaces = self.ctx.services.get("workspaces")
        if workspaces is not None and workspaces.before_beginner is not None:
            data["before_beginner"] = workspaces.before_beginner
        write_json(path, data)

    def restore_from_file(self, path: Path) -> bool:
        self._pristine = False
        if not path.exists():
            return False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("版面檔讀取失敗：%s", path)
            return False
        if not isinstance(data, dict) or not self.restore_state(data):
            return False
        workspaces = self.ctx.services.get("workspaces")
        if workspaces is not None and self.ctx.settings.get("ui.mode") == "beginner":
            target = data.get("before_beginner")
            workspaces.before_beginner = target if isinstance(target, str) else None
        return True

    def show_primary_result(self, *, only_from_tool_tab: bool = False) -> None:
        """把結果分頁區帶到「機率直方圖」。

        預設版面存下來時，結果分頁區停在最後加進去的分頁（轉譯），機率直方圖與狀態向量被擠出
        分頁列可見的範圍，跑完 Bell 電路卻看不到結果。only_from_tool_tab：只有目前停在工具分頁
        （比較、逐步檢視、掃描、轉譯）時才切，使用者正在看數值、布洛赫球…就不打擾他。"""
        dock = self.docks.get("results.histogram")
        if dock is None or dock.isClosed():
            return
        area = dock.dockAreaWidget()
        if area is None:
            return
        if only_from_tool_tab:
            current = area.currentDockWidget()
            if current is None or current.objectName() not in TOOL_RESULT_TABS:
                return
        # 直接設定分頁區的目前分頁。dock.raise_() 在視窗還沒顯示的建構階段呼叫，會讓 QtAds 之後
        # 切換工作區、分頁列捲動時把面板區域重建（實測：外框測試裡區域被銷毀）
        area.setCurrentDockWidget(dock)

    def _on_run_state(self) -> None:
        """模擬跑完（結果有效）：停在工具分頁的話，帶回直方圖。"""
        running = bool(self.ctx.results.running)
        finished = self._was_running and not running
        self._was_running = running
        if finished and self.ctx.result_state() == "valid":
            self.show_primary_result(only_from_tool_tab=True)

    def reset_layout(self, *, reopen: bool = True) -> None:
        """還原成剛建立時的預設版面。

        不能「全部移除再重建」：QtAds 的中央面板（電路畫布）只能設定一次，重建後畫布會消失。
        """
        self._forget_maximized()
        if self._default_state is None:
            self.build_default_layout()
            return
        for dock in self.docks.values():
            dock.toggleView(True)  # 先全部打開，再還原位置
        if self.manager.restoreState(self._default_state):
            # 啟動後才加入的面板不在快照裡，QtAds 會解除停靠。先依註冊順序放回去，
            # 否則接下來的 toggleView(True) 會為它們另開浮動視窗。
            for spec in self.ctx.panels:
                if spec.id not in self._startup_panels and spec.id in self.docks:
                    self.areas[spec.id] = self._place_panel(spec, self.docks[spec.id])
            self._default_topology = self._dock_topology()
        if (
            reopen
        ):  # 預設版面存的是「全部打開」，通常不必再開一遍（切換工作區馬上要關掉一半，更不必）
            for dock in self.docks.values():
                if dock.isClosed():
                    dock.toggleView(True)
        self.apply_default_sizes()
        self.tidy_title_bars()
        self.show_primary_result()
