"""捲動區邊緣的淡出提示：下面（或右邊）還有內容時，邊緣漸層淡出，讓人知道可以往那邊捲。

捲軸已經隱藏，沒有這個提示的話，被截斷的內容看起來像是「被切掉」而不是「可以捲」。

兩種用法：
- 一般的面板捲動區：淡出成面板底色 `color.bg`（預設）。
- `edge="right"`：右邊還有內容時淡出右緣（例如逐步檢視的數值表：各欄依內容撐開，窄的時候
  要左右捲動，最右邊那欄整個在外面時，看起來像表格只有那幾欄）。
- 有自己底色的框（程式碼編輯框，底色是半透明的玻璃色，每個主題都不一樣）：`match_background=True`，
  淡出的顏色是「框的邊緣實際畫出來的底色」，不用猜主題怎麼疊色。
  漸層只蓋在可捲動的內容區（viewport）內，不會蓋住框的圓角與邊線。

QtAds 把每個停靠面板包在一個外層捲動區裡（`dockWidgetScrollArea`），`install_dock_fades` 讓它們全部自動有這個提示，
不用一個面板一個面板去掛。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QThread, QTimer
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QRegion
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QScrollArea, QWidget

from qcs.app.context import AppContext
from qcs.gui.app_events import listen_app_events

FADE_HEIGHT = 36
DOCK_SCROLL_AREA = "dockWidgetScrollArea"  # QtAds 外層捲動區的 objectName
_OWN_LOOK = QWidget.RenderFlag(0)  # 只畫元件自己，不畫子元件


# 活著的淡出元件。從事件過濾器裡建立時，傳進來的 QScrollArea 是 C++（QtAds）建的，
# Python 端只有一個暫時的包裝物件，把參照掛在它身上會跟著消失；沒有任何地方留著參照的話，
# Python 物件被回收、C++ 元件還在，之後重畫呼叫到的是沒有任何屬性的空殼（視窗放大時一直丟 AttributeError）。
_ALIVE: dict[int, QWidget] = {}


def _forget(key: int) -> None:
    _ALIVE.pop(key, None)


class ScrollFade(QWidget):
    # 類別層級的預設值：Qt 建立子元件時可能在 __init__ 跑完之前就先要求重畫，
    # 那時實例屬性還沒設，paintEvent 會一直丟 AttributeError、重畫不停（畫面看起來卡死）
    _sampling = False
    _sampled: QColor | None = None
    _sampled_at: QPoint | None = None

    def __init__(
        self,
        area: QAbstractScrollArea,
        ctx: AppContext,
        *,
        match_background: bool = False,
        edge: str = "bottom",
    ) -> None:
        super().__init__(area)
        self.ctx = ctx
        self.edge = edge
        key = id(self)
        _ALIVE[key] = self
        self.destroyed.connect(lambda *_a, k=key: _forget(k))
        self.match_background = match_background
        self._sampled: QColor | None = None
        self._sampled_at: QPoint | None = None
        self._sampling = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        bar = self._bar(area)
        bar.valueChanged.connect(self.sync)
        bar.rangeChanged.connect(self.sync)
        watcher = self._watcher = _ResizeWatcher(self)  # 留 Python 端參照，否則會被回收成空殼
        area.installEventFilter(watcher)
        area.viewport().installEventFilter(
            watcher
        )  # 內容區自己的大小變了（捲軸出現／消失）也要跟著
        theme = self._theme()
        if match_background and theme is not None:
            theme.changed.connect(self._on_theme_changed)
        self.sync()

    @property
    def area(self) -> QAbstractScrollArea:
        # QtAds 還原版面後，原先的 Python 包裝物件可能已失效，淡出帶則仍在原生捲動區上。
        return self.parentWidget()

    def _bar(self, area: QAbstractScrollArea):
        if self.edge == "right":
            return area.horizontalScrollBar()
        return area.verticalScrollBar()

    def more_below(self) -> bool:
        """淡出的那一邊還有內容（右緣模式就是「右邊還有」）。"""
        area = self.area
        bar = self._bar(area)
        return bar.maximum() > 0 and bar.value() < bar.maximum() - 2

    def _band(self) -> QRect:
        """淡出蓋住的範圍（捲動區座標）：內容區（viewport）的最下面（或最右邊）FADE_HEIGHT 像素。"""
        # PySide 會在臨時父物件被回收時一併讓 viewport、捲軸的包裝物件失效。
        area = self.area
        view = area.viewport().geometry()
        if self.edge == "right":
            width = min(FADE_HEIGHT, view.width())
            return QRect(view.right() + 1 - width, view.y(), width, view.height())
        height = min(FADE_HEIGHT, view.height())
        return QRect(view.x(), view.bottom() + 1 - height, view.width(), height)

    def sync(self, *_args) -> None:
        try:
            self.setGeometry(self._band())
            visible = self.more_below()
            if visible and self.match_background:
                self._resample()
            self.setVisible(visible)
            self.raise_()
        except RuntimeError:  # 捲動區已被刪除
            pass

    # ── 淡出的顏色 ─────────────────────────────────────
    def _theme(self):
        return self.ctx.services.get("theme")

    def _token_color(self) -> QColor:
        theme = self._theme()
        return QColor(theme.tokens["color.bg"]) if theme and theme.tokens else QColor("#000000")

    def _on_theme_changed(self, *_args) -> None:
        """新主題已經全部套用。套用途中也會取樣，那時可能是換到一半的顏色，一律重取。"""
        self._sampled = self._sampled_at = None
        self.sync()

    def _resample(self) -> None:
        """取樣淡出最濃的那一端底下的顏色。位置或主題變了才重取（底下每一層都要畫一次，不能每次捲動都做）。"""
        band = self.geometry()
        spot = band.center()
        if self.edge == "right":
            spot.setX(band.right())
        else:
            spot.setY(band.bottom())
        if self._sampling or spot == self._sampled_at:
            return
        # render 會先補送還沒送出的移動、縮放事件，事件過濾器又會回到這裡；不擋就會一直遞迴
        self._sampling = True
        try:
            color = self._sample_background(spot)
        finally:
            self._sampling = False
        if color is None:
            return  # 還沒取到就不能記成取過了，顯示時再取
        self._sampled_at = spot
        if color != self._sampled:
            self._sampled = color
            self.update()

    def _sample_background(self, spot: QPoint) -> QColor | None:
        """從視窗往下，只畫捲動區的各層父元件和它自己，取 spot（捲動區座標）那一點的顏色。

        不能拍視窗現在的樣子：換主題、切換工作區時，最上層還蓋著舊畫面；面板剛打開時，內容還是透明的。
        過場結束後位置與主題都沒有再變，取錯就會一直留著。文字和這條淡出是捲動區的子元件，不會畫進來。"""
        if not self.area.isVisible():
            return None
        layers: list[QWidget] = [self.area]
        while not layers[-1].isWindow():
            layers.append(layers[-1].parentWidget())
        image = QImage(1, 1, QImage.Format.Format_RGB32)
        image.fill(self._token_color())
        for layer in reversed(layers):
            pixel = QRegion(QRect(self.area.mapTo(layer, spot), QSize(1, 1)))
            flags = QWidget.RenderFlag.DrawWindowBackground if layer.isWindow() else _OWN_LOOK
            effect = layer.graphicsEffect()
            fading = effect is not None and effect.isEnabled()
            if fading:
                effect.setEnabled(False)  # 要的是淡入結束後的樣子
            try:
                layer.render(image, QPoint(), pixel, flags)
            finally:
                if fading:
                    effect.setEnabled(True)
        return image.pixelColor(0, 0)

    def fade_color(self) -> QColor:
        if self.match_background and self._sampled is not None:
            return QColor(self._sampled)
        return self._token_color()

    def paintEvent(self, _event) -> None:
        base = self.fade_color()
        clear = QColor(base)
        clear.setAlpha(0)
        if self.edge == "right":
            gradient = QLinearGradient(0, 0, self.width(), 0)
        else:
            gradient = QLinearGradient(0, 0, 0, self.height())
        gradient.setColorAt(0.0, clear)
        gradient.setColorAt(1.0, base)
        painter = QPainter(self)
        painter.fillRect(self.rect(), gradient)
        painter.end()


class _ResizeWatcher(QObject):
    def __init__(self, fade: ScrollFade) -> None:
        super().__init__(fade)
        self._fade = fade

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Move):
            self._fade.sync()
            if obj is self._fade.area:
                # 事件過濾器在區域自己處理 Resize「之前」執行，這時內容區（捲軸出現、內距）還沒排好；
                # 晚一個事件週期再對一次，不然淡出的寬度會和內容區差幾個像素
                QTimer.singleShot(0, self._fade.sync)
        return False


def _is_toolbar(area: QWidget) -> bool:
    """功能區的高度固定成剛好放得下，不會捲動，不需要「下面還有內容」的淡出。"""
    parent = area.parentWidget()
    return parent is not None and parent.objectName() == "app.toolbar"


class _DockFadeInstaller(QObject):
    """QtAds 外層捲動區第一次顯示時，裝上淡出提示（每個捲動區只裝一次）。"""

    def __init__(self, parent: QObject, ctx: AppContext) -> None:
        super().__init__(parent)
        self.ctx = ctx

    def eventFilter(self, obj, event) -> bool:
        # 裝在 QApplication 上的過濾器，在「收到事件的那個執行緒」裡被呼叫：背景計算的執行緒物件
        # （QThread、計時器）收到事件時，這裡就在背景執行緒跑，碰 Qt 元件會 access violation、視窗開不起來。
        # 只在主執行緒處理。
        if not QThread.isMainThread():
            return False
        if (
            event.type() == QEvent.Type.Show
            and isinstance(obj, QScrollArea)
            and obj.objectName() == DOCK_SCROLL_AREA
            and not obj.property("qcsFade")
            and not _is_toolbar(obj)
        ):
            obj.setProperty("qcsFade", True)
            ScrollFade(obj, self.ctx)  # 參照由 _ALIVE 保管
        return False


def sync_dock_fades(window: QWidget) -> None:
    """還原工作區時可能沿用同尺寸的面板，沒有 Resize 或 Show 可重新對齊淡出帶。"""
    for fade in window.findChildren(ScrollFade):
        area = fade.area
        if area.objectName() == DOCK_SCROLL_AREA and area.isVisible():
            fade.sync()


def install_dock_fades(window: QObject, ctx: AppContext) -> QObject | None:
    """讓所有停靠面板的外層捲動區（含之後才建立的、浮動的）內容太長時有淡出提示。
    監聽整個程式的顯示事件，所以浮動視窗也涵蓋；跟著 window 一起結束。"""
    if QApplication.instance() is None:
        return None
    installer = _DockFadeInstaller(window, ctx)
    listen_app_events(installer, (QEvent.Type.Show,))
    return installer
