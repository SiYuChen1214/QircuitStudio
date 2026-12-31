"""Word 式的功能區：上面一排分頁，點哪個分頁，下面就展開那個分頁的按鈕群組。

兩種密度（設定 `ribbon.mode`）：
- 完整：大圖示（上圖下字）加小按鈕（三列一疊），每個群組底下有名稱；
- 精簡（預設）：一排單行的「圖示＋文字」，沒有群組名稱，只佔一列的高度，把空間讓給電路畫布。
分頁列右邊的齒輪與問號是設定與說明的選單，不占分頁。

按鈕都用 `setDefaultAction` 綁在命令動作上，所以文字、快捷鍵、停用狀態都跟著命令走；
圖示、短標題、提示文字直接設在 QAction 上（QToolButton 會在動作改變時重新讀取它們，
設在按鈕上會被蓋掉）。顏色、圓角、間距全部在 base.qss.tpl
（objectName：RibbonTab、RibbonStrip、RibbonButton、RibbonIconButton、RibbonSeparator；
qcsRole：ribbonGroupLabel）。
"""

from __future__ import annotations

import re
from collections.abc import Callable

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFontMetrics, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.spring import Spring1D
from qcs.gui.metrics import RIBBON_ICON_BUTTON_MIN_WIDTH, RIBBON_LARGE_BUTTON_MIN_WIDTH, space
from qcs.gui.motion import Ticker, crossfade, enter, switch
from qcs.gui.ribbon_layout import (
    HELP_MENU,
    SETTINGS_MENU,
    Group,
    Item,
    MenuItem,
    Tab,
    resolved_tabs,
)
from qcs.gui.widgets.anim import SpringValue, animation_allowed, tokens_of
from qcs.gui.widgets.focus_ring import FocusRingToolButton
from qcs.gui.widgets.ribbon_icons import PanelIconMenu, glyph_for_command

TAB_ROW_HEIGHT = 32  # 分頁區總高（含上面的 TAB_TOP_PAD）
TAB_TOP_PAD = 4  # 視窗上緣到分頁頂端：分頁凸起的上緣離視窗上緣留這一段
TAB_BOTTOM_PAD = 2  # 左右兩邊的按鈕離卡片線的距離（比分頁多留一段，才不會貼著下緣）
COLLAPSED_EXTRA = 2  # 收合時外框比分頁區多出的高度：列上的東西（中線約在 17 px）剛好在外框正中間
ITEM_HEIGHT = 22  # 快速存取鈕、齒輪、工作區切換的高度
TAB_CONTENT = TAB_ROW_HEIGHT - TAB_TOP_PAD  # 分頁列本身（凸起上緣到卡片上緣）
SMALL_ROWS = 2  # 完整模式：小按鈕一欄疊幾顆（三顆太高，使用者要整條約是執行鈕的 1.7 倍）
ROW_HEIGHT = 24
LABEL_HEIGHT = 16  # 群組名稱在預設字級（12 px 的小字）的高度，大字級等比例加高
STRIP_GAP = 0  # 分頁直接接在展開區上面（像資料夾的標籤）
FULL_PAD_TOP = 3  # 完整模式：展開區上緣到內容
FULL_PAD_BOTTOM = 4  # 完整模式：群組名稱到展開區下緣
STRIP_FULL = SMALL_ROWS * ROW_HEIGHT + LABEL_HEIGHT + FULL_PAD_TOP + FULL_PAD_BOTTOM
COMPACT_ROW = 28
STRIP_COMPACT = COMPACT_ROW + 12
WINDOW_BUTTONS_RESERVE = 124  # 右上角浮著最小化／放大／關閉，分頁列右邊要讓出來
LARGE_ICON = QSize(20, 20)  # 大按鈕：高度不變（LARGE_HEIGHT），把上下內距收到 1 px 換來的最大圖示
LARGE_HEIGHT = 42  # 完整模式的大按鈕（執行模擬、取消計算…）：以前撐滿整欄（78 px），使用者說太大
SMALL_ICON = QSize(18, 18)  # 小按鈕一列 24 px：18 放得下
COMPACT_ICON = QSize(20, 20)  # 精簡模式一列 28 px
MODES = ("full", "compact")
DEFAULT_FONT_SIZE = 14  # 上面這些高度是照這個字級定的
# 標籤超過 7 個中文字（或 14 個英數字）而且有專屬圖示，才只顯示圖示（命令標題太長的，先在 i18n 的
# ribbon.short.<命令 ID> 給簡短說法，盡量每個圖示旁邊都有文字）
MAX_LABEL_UNITS = 14
# 保留給需要跨語系固定縮寫的命令；一般命令改由 i18n 的 ribbon.short.<命令 ID> 提供短標籤
SHORT_LABELS: dict[str, str] = {}


def label_units(text: str) -> int:
    """標籤的顯示寬度：中日韓字元算 2，其他算 1。"""
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in text)


def shows_icon_only(text: str, *, has_own_icon: bool) -> bool:
    """文字太長又有一眼認得出的專屬圖示時，只顯示圖示（沒有專屬圖示的命令只有一個通用方塊，必須留文字）。"""
    return has_own_icon and label_units(text.split("\n")[0]) > MAX_LABEL_UNITS


def short_title(text: str) -> str:
    """命令標題通常是「分類：動作…」。群組名稱已經交代了分類，按鈕上只留動作，完整標題在提示裡。"""
    text = text.replace("&", "").rstrip("….").strip()
    # 「貼上閘（接在電路最後）」→「貼上閘」
    text = re.sub(r"\s*[（(][^）)]*[）)]$", "", text) or text
    parts = re.split(r"[：:]\s*", text, maxsplit=1)
    return parts[-1].strip() or text


class _TabBox(QWidget):
    """放分頁的容器：寬度變了就通知功能區重排（放不下的分頁收進「更多」）。"""

    def __init__(self, on_resize: Callable[[], None]) -> None:
        super().__init__()
        self._on_resize = on_resize

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._on_resize()


class _DragRow(QWidget):
    """分頁列的空白處：按住拖曳＝移動視窗、雙擊＝放大／還原（頂端的標題列拿掉後由這裡接手）。"""

    def mousePressEvent(self, event) -> None:
        handle = self.window().windowHandle()
        if event.button() == Qt.MouseButton.LeftButton and handle is not None:
            handle.startSystemMove()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        window = self.window()
        if event.button() == Qt.MouseButton.LeftButton and hasattr(window, "toggle_fill"):
            window.toggle_fill()
        super().mouseDoubleClickEvent(event)


class _MoreHint(QWidget):
    """右邊還有命令時，在外框右緣淡淡蓋上一層主題強調色。只是提示：滑鼠和焦點都穿過去。"""

    WIDTH = 32
    ALPHA = 0.28  # 最濃處；底下可能是按鈕，太濃會看不清楚字
    INSET = 2  # 讓出外框線

    def __init__(self, ctx: AppContext, parent: QWidget) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.fade = SpringValue(ctx, 0.0, response=0.2, parent=self)
        self.fade.changed.connect(self._on_fade)
        self.hide()

    @property
    def strength(self) -> float:
        return min(max(self.fade.value, 0.0), 1.0)

    def show_more(self, more: bool) -> None:
        self.fade.retarget(1.0 if more else 0.0)

    def place(self, area: QRect) -> None:
        width = min(self.WIDTH, area.width())
        self.setGeometry(area.right() + 1 - width, area.y(), width, area.height())
        self.raise_()

    def _on_fade(self, _value: float) -> None:
        self.setVisible(self.strength > 0)
        self.update()

    def paintEvent(self, _event) -> None:
        tokens = tokens_of(self._ctx)
        accent = QColor(tokens["color.accent"])
        clear = QColor(accent)
        clear.setAlphaF(0.0)
        accent.setAlphaF(self.ALPHA * self.strength)
        gradient = QLinearGradient(0, 0, self.width(), 0)
        gradient.setColorAt(0.0, clear)
        gradient.setColorAt(1.0, accent)
        # 沿著卡片外框的圓角裁掉，顏色不能跑到框外
        card = QRectF(self.parentWidget().rect()).translated(-self.x(), -self.y())
        inset = self.INSET
        radius = max(0.0, float(tokens["radius.lg"]) - inset)
        clip = QPainterPath()
        clip.addRoundedRect(card.adjusted(inset, inset, -inset, -inset), radius, radius)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipPath(clip)
        painter.fillRect(self.rect(), gradient)
        painter.end()


class _HScroll(QScrollArea):
    """放不下時用滾輪左右捲，和面板的分頁列一樣：一格前進一欄按鈕，沒有箭頭也沒有捲軸。

    左邊永遠對齊一欄的左緣，右邊放不下的那一欄整個不露，按鈕和群組名稱都不會被切一半。
    滾輪是滑過去；換分頁、改視窗大小則立刻到位。"""

    SLIDE_RESPONSE = 0.22  # 臨界阻尼，約 0.2 秒看起來就停了
    NOTCH = 120  # 滑鼠滾輪一格；觸控板把一格拆成多個事件，要累計

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self._ctx = ctx
        # 捲動位置和看得到的寬度一起滑：每一欄的寬度不同，右邊剛好放得下的寬度也跟著變
        self._slide = [Spring1D(0.0, response=self.SLIDE_RESPONSE, eps=0.4) for _ in range(2)]
        self._ticker = Ticker(self, self._tick)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._page: QWidget | None = None
        self._spans: list[tuple[int, int]] = []  # 各欄的左右緣；全部放得下時是空的
        self._index = 0  # 最左邊是第幾欄
        self._last = 0  # 捲到底時最左邊是第幾欄
        self._wheel = 0
        self._min_pad = space(ctx, 1) // 2
        self._group_pad = space(ctx, 1.5)
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.timeout.connect(self._fit)
        self.hint = _MoreHint(ctx, self)

    def select_page(self, page: QWidget) -> None:
        if self._page is not page:
            self._page = page
            self._index = 0  # 新的一頁從最左邊開始
            self._wheel = 0
            self._fit()

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.Wheel:
            # 游標在左右留白（內容區外面）時，滾輪送到捲動區本身，Qt 不會叫 wheelEvent
            self.wheelEvent(event)
            return event.isAccepted()
        result = super().event(event)
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.hint.place(self.rect())
            self._fit()  # 立刻排好，不要先畫出被切掉的按鈕
        elif event.type() == QEvent.Type.LayoutRequest:
            self._refresh.start()  # 文字或字型變了：等版面都通知完再量
        return result

    def reveal_focus(self) -> None:
        # Qt 的預設 ensureWidgetVisible 會自己捲到任意位置，等它完成再對齊。
        if self._spans:
            self._refresh.start()

    @staticmethod
    def _columns(page: QWidget) -> list[tuple[int, int]]:
        """可以停的位置。群組名稱跨到的幾欄併成一欄，名稱才不會被切斷。"""
        spans: list[tuple[int, int]] = []
        for group in page.findChildren(QWidget, "RibbonGroup"):
            pieces = []
            for button in group.findChildren(RibbonButton):
                x = button.mapTo(page, QPoint()).x()
                pieces.append((x, x + button.width()))
            label = group.findChild(QLabel)
            if label is not None:
                width = label.sizeHint().width()
                x = label.mapTo(page, QPoint()).x() + (label.width() - width) // 2
                pieces.append((x, x + width))
            for x, right in sorted(pieces):
                if spans and x < spans[-1][1]:
                    spans[-1] = (spans[-1][0], max(spans[-1][1], right))
                else:
                    spans.append((x, right))
        return spans

    def _measure(self, page: QWidget) -> int:
        """差一點就放得下：只收窄群組內側留白，不縮按鈕、外框邊距或文字。"""
        groups = page.findChildren(QWidget, "RibbonGroup")
        natural = page.sizeHint().width()
        if not groups:
            return natural
        current = groups[0].layout().contentsMargins().left()
        pad = min(self._group_pad, current + (self.width() - natural) // (2 * len(groups)))
        if pad < self._min_pad:
            pad = self._group_pad
        if current != pad:
            for group in groups:
                group.layout().setContentsMargins(pad, 0, pad, 0)
                group.layout().activate()
            page.layout().invalidate()
            natural = page.sizeHint().width()
        return natural

    def _fit(self) -> None:
        page = self._page
        if page is None or not self.isVisible():
            return
        # 大按鈕的 minimumSizeHint 可能只剩「…」，須保留原始文字所需的寬度。
        natural = self._measure(page)
        self.widget().setMinimumWidth(natural)
        self._spans = []
        if natural > self.width():
            # 先把內容撐到完整寬度再量各欄的位置
            self.widget().resize(max(natural, self.viewport().width()), self.widget().height())
            self.widget().layout().activate()
            page.layout().activate()
            self._spans = self._columns(page)
        if not self._spans:
            self._index = self._last = 0
            self._glide((0, 0), animate=False)
            self.hint.show_more(False)
            return
        room = self._room()
        end = self._spans[-1][1]
        self._last = next(
            (i for i, (left, _r) in enumerate(self._spans) if end - left <= room),
            len(self._spans) - 1,
        )
        self._index = min(self._index, self._last)
        focus = page.focusWidget()
        if focus is not None and focus.hasFocus():
            self._show_widget(focus.mapTo(page, QPoint()).x())
        self._position(animate=False)
        self.hint.show_more(self._index < self._last)

    def _inset(self) -> int:
        """第一欄離外框的距離，捲到哪裡都一樣。"""
        return self._spans[0][0]

    def _room(self) -> int:
        return max(1, self.width() - 2 * self._inset())

    def _shown_right(self, index: int) -> int:
        """從第 index 欄開始，最後一個放得下的欄的右緣。"""
        left, right = self._spans[index]
        for _l, edge in self._spans[index:]:
            if edge - left <= self._room():
                right = edge
        return right

    def _show_widget(self, x: int) -> None:
        """只捲必要的距離，讓 x 所在的那一欄完整露出（鍵盤走到畫面外的按鈕）。"""
        at = max((i for i, (left, _r) in enumerate(self._spans) if left <= x), default=0)
        if at < self._index:
            self._index = at
        while self._index < at and self._spans[at][1] > self._shown_right(self._index):
            self._index += 1
        self._index = min(self._index, self._last)

    def _position(self, *, animate: bool) -> None:
        left = self._spans[self._index][0]
        width = min(self._shown_right(self._index) - left, self._room())
        goal = (left, width)
        # 滑動途中也會重新量版面；目的地沒變就讓它繼續滑
        if not (self._ticker.running and goal == tuple(s.target for s in self._slide)):
            self._glide(goal, animate=animate)

    def _glide(self, goal: tuple[int, int], *, animate: bool) -> None:
        """滑到 goal（動態不是「開」就直接到位）。"""
        for spring, value in zip(self._slide, goal, strict=True):
            spring.retarget(value)
        if animate and animation_allowed(self._ctx):
            self._ticker.start()
            return
        self._ticker.stop()
        for spring in self._slide:
            spring.snap()
        self._show_slide()

    def _show_slide(self) -> None:
        if not self._spans:
            self.setViewportMargins(0, 0, 0, 0)
            self.horizontalScrollBar().setValue(0)
            return
        at, width = (round(spring.value) for spring in self._slide)
        inset = self._inset()
        self.setViewportMargins(inset, 0, max(inset, self.width() - inset - width), 0)
        self.horizontalScrollBar().setValue(at)

    def _tick(self, dt: float) -> bool:
        for spring in self._slide:
            spring.step(dt)
        self._show_slide()
        return not all(spring.settled for spring in self._slide)

    def _keep_focus(self) -> None:
        """焦點不能留在捲出去的按鈕上：移到看得到的、最靠近的那一顆。"""
        page = self._page
        focus = page.focusWidget()
        if focus is None or not focus.hasFocus():
            return
        left, right = self._spans[self._index][0], self._shown_right(self._index)
        x = focus.mapTo(page, QPoint()).x()
        if left <= x < right:
            return
        buttons = [
            b
            for b in page.findChildren(RibbonButton)
            if b.isEnabled() and left <= b.mapTo(page, QPoint()).x() < right
        ]
        if buttons:
            buttons[0 if x < left else -1].setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            focus.clearFocus()

    def _move(self, step: int) -> None:
        index = min(max(self._index + step, 0), self._last)
        if index == self._index:
            return
        self._index = index
        self._position(animate=True)
        self.hint.show_more(self._index < self._last)
        self._keep_focus()

    def wheelEvent(self, event) -> None:
        if not self._spans:
            event.ignore()
            return
        delta = event.angleDelta()
        threshold = self.NOTCH
        if delta.isNull():
            delta = event.pixelDelta()
            threshold = ROW_HEIGHT * 2
        # 觸控板左右滑時，垂直方向常帶一點雜訊：看哪個方向動得多
        movement = delta.x() if abs(delta.x()) > abs(delta.y()) else delta.y()
        if event.phase() == Qt.ScrollPhase.ScrollBegin or self._wheel * movement < 0:
            self._wheel = 0
        self._wheel += movement
        steps = int(self._wheel / threshold)
        if steps:
            self._wheel -= steps * threshold
            self._move(-steps)
        event.accept()


def line_height(size: int) -> int:
    """介面字型在這個字級的行高。同樣的字級，各平台、各字型的行高不一樣。"""
    font = QApplication.font()
    font.setPixelSize(size)
    return QFontMetrics(font).height()


def font_extra(ctx) -> int:
    """大字級時固定高度要加幾像素，不然字的上下被切掉；不超過預設字級時是 0。"""
    size = tokens_of(ctx)["font.size.base"]
    if size <= DEFAULT_FONT_SIZE:
        return 0
    return max(size - DEFAULT_FONT_SIZE, line_height(size) - ITEM_HEIGHT)


class RibbonButton(FocusRingToolButton):
    focus_received = Signal()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.focus_received.emit()

    CHEVRON_RIGHT = 12  # 下拉箭頭離按鈕右緣

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.menu() is None:
            return
        # Qt 內建的下拉記號每個樣式、字型都不一樣，很醜：樣式表把它藏起來，這裡自己畫一個 V 形
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPainter, QPen

        color = self.palette().buttonText().color()
        if not self.isEnabled():
            color.setAlphaF(0.4)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(color, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - self.CHEVRON_RIGHT
        # 大按鈕（上圖下字）：箭頭和文字同一列，不要貼在圖示旁邊；小按鈕在正中間
        cy = self.height() - 9.0 if self.property("qcsLarge") else self.height() / 2 + 0.5
        painter.drawPolyline(
            [QPointF(cx - 3.5, cy - 2), QPointF(cx, cy + 1.5), QPointF(cx + 3.5, cy - 2)]
        )
        painter.end()

    def __init__(self, *, large: bool = False, compact: bool = False, extra: int = 0) -> None:
        super().__init__()
        self.setObjectName("RibbonButton")
        self.setProperty("qcsLarge", large)
        self.setAutoRaise(True)  # 焦點策略（Tab 走得到、點擊不搶焦點）由 FocusRingToolButton 設定
        if large:
            self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            self.setIconSize(LARGE_ICON)
            self.setMinimumWidth(RIBBON_LARGE_BUTTON_MIN_WIDTH)
            self.setMaximumHeight(LARGE_HEIGHT + extra)
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        else:
            self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.setIconSize(COMPACT_ICON if compact else SMALL_ICON)
            self.setFixedHeight((COMPACT_ROW if compact else ROW_HEIGHT) + extra)
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)


class Ribbon(QWidget):
    """actions 是 `CommandActions.actions`（命令 ID → QAction）。

    leading／trailing 是放在分頁列最左、最右的元件（快速存取鈕、工作區切換）。
    icon_for(命令 ID)／glyph_for(圖示名稱) 回傳 QIcon（顏色由呼叫端依主題決定）。
    """

    height_changed = Signal()
    tab_changed = Signal(str)
    outline_changed = Signal()  # 外框（分頁凸起的位置）要重畫

    def __init__(
        self,
        ctx: AppContext,
        actions: dict[str, QAction],
        *,
        leading: list[QWidget] | None = None,
        trailing: list[QWidget] | None = None,
        icon_for: Callable[[str], object] | None = None,
        glyph_for: Callable[[str], object] | None = None,
        current: str | None = None,
        collapsed: bool = False,
        custom_ids: list[str] | None = None,
        hidden: list[str] | None = None,
        reserve: int = WINDOW_BUTTONS_RESERVE,
        mode: str = "full",
    ) -> None:
        super().__init__()
        self.ctx = ctx
        self.setObjectName("Ribbon")
        self._actions = actions
        self._icon_for = icon_for or (lambda _cid: None)
        self._glyph_for = glyph_for or (lambda _name: None)
        self.collapsed = collapsed
        self.mode = mode if mode in MODES else "full"
        self.custom_ids = list(custom_ids or [])
        # 設定 ribbon.hidden：藏起來的分頁、群組、按鈕路徑（hidden_tabs 是另一回事：窄視窗收進「更多」的分頁）
        self.hidden_paths = frozenset(hidden or [])
        self._tab_buttons: dict[str, QToolButton] = {}
        self.hidden_tabs: list[str] = []
        self._lifts: list[QWidget] = []  # 左右兩邊的東西各放在一個盒子裡（見 _lift）

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        # ── 分頁列 ──
        self.tab_row = _DragRow()
        self.tab_row.setObjectName("RibbonTabRow")
        self.tab_row.setFixedHeight(TAB_CONTENT + font_extra(self.ctx))
        row = QHBoxLayout(self.tab_row)
        row.setContentsMargins(space(self.ctx, 2), 0, space(self.ctx, 2), 0)
        row.setSpacing(space(self.ctx, 1))
        for widget in leading or []:
            row.addWidget(self._lift(widget))
        if leading:
            row.addSpacing(8)
        self._tabs = resolved_tabs(
            self.ctx.commands, self._actions, self.custom_ids, self.hidden_paths
        )
        # 分頁放在自己的容器裡，寬度不計入分頁列的最小寬度：視窗窄時是分頁收進「更多」，
        # 而不是右邊的工作區切換、收合鈕被擠出視窗外
        tab_box = _TabBox(self._fit_tabs)
        tab_box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        tab_box.setMinimumWidth(0)
        tab_row = QHBoxLayout(tab_box)
        tab_row.setContentsMargins(0, 0, 0, 0)
        tab_row.setSpacing(space(self.ctx, 1))
        for tab in self._tabs:
            button = FocusRingToolButton()
            button.setObjectName("RibbonTab")
            button.setFixedHeight(
                TAB_CONTENT + font_extra(self.ctx)
            )  # 分頁撐滿分頁列：文字就在凸起的正中間
            button.setText(self.ctx.tr(f"ribbon.tab.{tab.key}"))
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.clicked.connect(lambda _c=False, k=tab.key: self.select(k, expand=True))
            button.installEventFilter(self)
            tab_row.addWidget(button)
            self._tab_buttons[tab.key] = button
        self.more_button = FocusRingToolButton()
        self.more_button.setObjectName("RibbonTab")
        self.more_button.setFixedHeight(TAB_CONTENT + font_extra(self.ctx))
        self.more_button.setText(self.ctx.tr("ribbon.more"))
        self.more_button.setCheckable(True)
        self.more_button.setToolTip(self.ctx.tr("ribbon.more"))
        self._chevron(self.more_button, "chevron_down")
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_button.setMenu(QMenu(self.more_button))
        self.more_button.hide()
        tab_row.addWidget(self.more_button)
        tab_row.addStretch(1)
        self._tab_box = tab_box
        self._tab_spacing = tab_row.spacing()
        row.addWidget(tab_box, 1)
        # 設定、說明：圖示按鈕，展開選單
        self.settings_button = self._menu_icon_button("gear", SETTINGS_MENU, "ribbon.settings")
        self.help_button = self._menu_icon_button("help", HELP_MENU, "ribbon.help")
        for button in (self.settings_button, self.help_button):
            if button is not None:
                row.addWidget(self._lift(button))
        row.addSpacing(6)
        for widget in trailing or []:
            row.addWidget(self._lift(widget))
            row.addSpacing(6)
        self.collapse_button = FocusRingToolButton()
        self.collapse_button.setObjectName("RibbonCollapse")
        self.collapse_button.setFixedHeight(ITEM_HEIGHT + font_extra(self.ctx))
        self.collapse_button.clicked.connect(
            lambda _c=False: self.set_collapsed(not self.collapsed)
        )
        row.addSpacing(space(self.ctx, 2))  # 原本用樣式表的 margin-left，會讓文字左右留白不對稱
        row.addWidget(self._lift(self.collapse_button))
        self._reserve = QWidget()  # 右上角浮著視窗按鈕，這裡讓出等寬的空位
        self._reserve.setFixedWidth(reserve)
        row.addWidget(self._reserve)
        self._pad = QWidget()  # 視窗上緣到分頁列的留白（收合時沒有，整條置中）
        self._pad.setFixedHeight(TAB_TOP_PAD)
        column.addWidget(self._pad)
        column.addWidget(self.tab_row)
        column.addSpacing(STRIP_GAP)

        # ── 展開區：每個分頁一頁，橫向放不下時用滾輪左右捲 ──
        self.strip = _HScroll(ctx)
        self.strip.setObjectName("RibbonStrip")
        self.strip.setWidgetResizable(True)
        self.strip.setFrameShape(QFrame.Shape.NoFrame)
        self.strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.strip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.strip.setFixedHeight(self._strip_height())
        self._stack_host = QWidget()
        self._stack_host.setObjectName("RibbonPages")
        self._stack = QHBoxLayout(self._stack_host)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self.strip.setWidget(self._stack_host)
        column.addWidget(self.strip)

        self._page_widgets: dict[str, QWidget] = {}
        for tab in self._tabs:
            page = self._build_page(tab)
            self._page_widgets[tab.key] = page
            self._stack.addWidget(page)
            page.hide()

        self._decorate_actions()
        first = current if current in self._tab_buttons else self._tabs[0].key
        self.current = first
        self.select(first)
        self._apply_collapsed()

    # ── 內容 ────────────────────────────────────────────
    def _label_height(self) -> int:
        return max(LABEL_HEIGHT, round(LABEL_HEIGHT * tokens_of(self.ctx)["font.size.sm"] / 12))

    def _strip_height(self) -> int:
        if self.mode == "compact":
            return STRIP_COMPACT + font_extra(self.ctx)
        rows = SMALL_ROWS * font_extra(self.ctx)
        return STRIP_FULL + rows + self._label_height() - LABEL_HEIGHT

    def _group_title(self, key: str) -> str:
        title = self.ctx.tr(f"ribbon.group.{key}")
        if title == f"ribbon.group.{key}":  # 沒有字串＝是外掛的分類鍵
            title = self.ctx.tr(key)
        return title

    def _command_ids(self) -> set[str]:
        ids: set[str] = set()
        for tab in self._tabs:
            for group in tab.groups:
                for item in group.items:
                    ids.update([item.command] if isinstance(item, Item) else item.commands)
        ids.update(c for c in (*SETTINGS_MENU, *HELP_MENU) if c and c in self._actions)
        return ids

    def label_for(self, command_id: str, action: QAction) -> str:
        """按鈕上寫的字：固定的縮寫（CMD）優先，再來是 i18n 的簡短說法，最後才是命令標題去掉分類。"""
        if command_id in SHORT_LABELS:
            return SHORT_LABELS[command_id]
        key = f"ribbon.short.{command_id}"
        if self.ctx.catalog.has(key):
            return self.ctx.tr(key)
        return short_title(action.text())

    def _decorate_actions(self) -> None:
        """圖示、短標題、提示都設在動作上：同一個命令出現在好幾個地方，長相一致。"""
        for cid in self._command_ids():
            action = self._actions.get(cid)
            if action is None:
                continue
            icon = self._icon_for(cid)
            if icon is not None:
                action.setIcon(icon)
            action.setIconText(self.label_for(cid, action))
            action.setToolTip(self._tooltip(action))

    # ── 群組與按鈕 ───────────────────────────────────────
    def _build_page(self, tab: Tab) -> QWidget:
        page = QWidget()
        page.setObjectName("RibbonPage")
        row = QHBoxLayout(page)
        # 上下離外框線一樣遠（看得到的內容：上面是圖示頂端，下面是群組名稱的字底）：
        # 圖示上方本來就多約 3.5 px 內距，群組名稱字底下方約 2.5 px，所以上 3、下 4
        row.setContentsMargins(
            space(self.ctx, 3),
            FULL_PAD_TOP if self.mode == "full" else space(self.ctx, 1.25),
            space(self.ctx, 3),
            FULL_PAD_BOTTOM if self.mode == "full" else space(self.ctx, 1.25),
        )
        row.setSpacing(0)
        for i, group in enumerate(tab.groups):
            if i:
                row.addWidget(self._separator())
            row.addWidget(self._build_group(group))
        row.addStretch(1)
        return page

    @staticmethod
    def _separator() -> QFrame:
        line = QFrame()
        line.setObjectName("RibbonSeparator")
        line.setFrameShape(QFrame.Shape.VLine)
        return line

    def _build_group(self, group: Group) -> QWidget:
        box = QWidget()
        box.setObjectName("RibbonGroup")
        column = QVBoxLayout(box)
        column.setContentsMargins(space(self.ctx, 1.5), 0, space(self.ctx, 1.5), 0)
        column.setSpacing(0)
        compact = self.mode == "compact"
        host = QWidget()
        if compact:
            layout = QHBoxLayout(host)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(2)
            for item in group.items:
                layout.addWidget(self._make_button(item, large=False))
            column.addWidget(host, 1)
            return box
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2)
        grid.setVerticalSpacing(0)
        col = row = 0
        for item in group.items:
            if item.large:
                if row:  # 小按鈕疊到一半：先換到下一欄
                    col, row = col + 1, 0
                grid.addWidget(
                    self._make_button(item, large=True),
                    0, col, SMALL_ROWS, 1,
                    Qt.AlignmentFlag.AlignVCenter,  # 縮小之後在整欄裡垂直置中
                )  # fmt: skip
                col += 1
                continue
            grid.addWidget(self._make_button(item, large=False), row, col)
            row += 1
            if row == SMALL_ROWS:
                col, row = col + 1, 0
        column.addWidget(host, 1)
        label = QLabel(self._group_title(group.key))
        label.setProperty("qcsRole", "ribbonGroupLabel")
        label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        label.setFixedHeight(self._label_height())
        column.addWidget(label)
        return box

    def _make_button(self, item: Item | MenuItem, *, large: bool) -> RibbonButton:
        compact = self.mode == "compact"
        button = RibbonButton(large=large, compact=compact, extra=font_extra(self.ctx))
        button.focus_received.connect(self.strip.reveal_focus)
        if isinstance(item, MenuItem):
            icon = self._glyph_for(item.glyph)
            if icon is not None:
                button.setIcon(icon)
            label = self.ctx.tr(item.label_key)
            # 大按鈕的下拉記號接在文字後面同一行：大按鈕高度只有 LARGE_HEIGHT，
            # 放在文字下面（Word 的樣子）會變成兩行字，被截掉一半；小按鈕用 Qt 自己的記號
            button.setText(label)
            button.setProperty("qcsMenu", True)  # 右邊留位置給 V 形箭頭
            button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = (
                PanelIconMenu(button)
                if item.label_key in ("ribbon.menu.panels", "ribbon.menu.export")
                else QMenu(button)
            )
            for command_id in item.commands:
                menu.addAction(self._actions[command_id])
            button.setMenu(menu)
            return button
        command_id = item.command
        action = self._actions[command_id]
        button.setDefaultAction(action)
        button.setProperty("commandId", command_id)
        # 按鈕比動作的圖示／標籤先建好（_decorate_actions 在建完頁面之後才跑），所以這裡不能看 action.icon()
        label = self.label_for(command_id, action)
        own_icon = glyph_for_command(command_id) != "dot" and self._icon_for(command_id) is not None
        if shows_icon_only(label, has_own_icon=own_icon):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setProperty("qcsIconOnly", True)
            button.setToolTip(self._tooltip(action))  # 完整標題＋快捷鍵
            if large:
                button.setMinimumWidth(RIBBON_ICON_BUTTON_MIN_WIDTH)
        if command_id == "sim.run":
            button.setProperty("qcsVariant", "primary")
        if command_id != "ribbon.customize":
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, b=button, c=command_id: self._show_context_menu(b, c, pos)
            )
        return button

    def _menu_icon_button(
        self, glyph: str, entries: tuple[str | None, ...], tip_key: str
    ) -> QToolButton | None:
        ids = [e for e in entries if e is None or e in self._actions]
        if not any(ids):
            return None
        button = FocusRingToolButton()
        button.setObjectName("RibbonIconButton")
        icon = self._glyph_for(glyph)
        if icon is not None:
            button.setIcon(icon)
        else:
            button.setText(self.ctx.tr(tip_key))
        button.setIconSize(QSize(20, 20))
        button.setFixedHeight(ITEM_HEIGHT + font_extra(self.ctx))
        button.setToolTip(self.ctx.tr(tip_key))
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        for entry in ids:
            if entry is None:
                menu.addSeparator()
            else:
                menu.addAction(self._actions[entry])
        button.setMenu(menu)
        return button

    def _show_context_menu(self, button: QToolButton, command_id: str, pos) -> None:
        """右鍵：把這個按鈕加進（或移出）「常用」分頁最後面的「我的功能」。"""
        menu = QMenu(button)
        mine = command_id in self.custom_ids
        action = menu.addAction(self.ctx.tr("ribbon.ctx.remove" if mine else "ribbon.ctx.add"))
        chosen = self._exec_menu(menu, button.mapToGlobal(pos))
        menu.deleteLater()
        if chosen is action:
            ids = [c for c in self.custom_ids if c != command_id]
            self.ctx.settings.set("ribbon.custom", ids if mine else [*ids, command_id])

    @staticmethod
    def _exec_menu(menu: QMenu, global_pos):
        """彈出右鍵選單並等使用者選（獨立成方法，測試才能換掉，不會真的卡在彈出的選單上）。"""
        return menu.exec(global_pos)

    @staticmethod
    def _tooltip(action: QAction) -> str:
        title = action.text().replace("&", "")
        keys = action.shortcut().toString()
        heading = f"{title} ({keys})" if keys else title
        description = action.whatsThis()
        return f"{heading}\n{description}" if description else heading

    # ── 分頁與展開／收合 ─────────────────────────────────
    def select(self, key: str, *, expand: bool = False) -> None:
        if key not in self._tab_buttons:
            return
        old_key = getattr(self, "current", None)
        for k, page in self._page_widgets.items():
            page.setVisible(k == key)
        self.strip.select_page(self._page_widgets[key])
        self._tab_buttons[key].setChecked(True)
        changed = key != getattr(self, "current", None)
        self.current = key
        if expand and self.collapsed:
            self.set_collapsed(False)
        if old_key is not None and old_key != key and old_key in self._page_widgets:
            # 換分頁：新頁從切換的那一側進來、舊頁往反方向離開（motion.py）
            keys = list(self._page_widgets)
            switch(
                self._page_widgets[old_key],
                self._page_widgets[key],
                self.ctx,
                1 if keys.index(key) > keys.index(old_key) else -1,
            )
        if changed:
            self.tab_changed.emit(key)
        self.outline_changed.emit()
        self._fit_tabs()  # 選中的分頁若在「更多」裡，勾選標記要跟著換

    def _fit_tabs(self) -> None:
        """從左到右放分頁，放不下的收進「更多 ▾」下拉。"""
        if not hasattr(self, "_tab_box"):
            return
        buttons = list(self._tab_buttons.items())
        available = self._tab_box.width()
        more = self.ctx.tr("ribbon.more")
        self.more_button.setText(more)
        more_w = self.more_button.sizeHint().width() + self._tab_spacing
        # 大字級又窄到「更多」都會被擠掉時，收合指令只保留原本的箭頭。
        collapse = self.collapse_button
        if not collapse.icon().isNull():
            if (
                available < more_w
                and collapse.toolButtonStyle() != Qt.ToolButtonStyle.ToolButtonIconOnly
            ):
                width = collapse.sizeHint().width()
                collapse.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                self._collapse_extra = width - collapse.sizeHint().width()
            elif available >= more_w + getattr(self, "_collapse_extra", 0):
                collapse.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        total = sum(b.sizeHint().width() + self._tab_spacing for _k, b in buttons)
        budget = available if total <= available else available - more_w
        used, hidden = 0, []
        for key, button in buttons:
            width = button.sizeHint().width() + self._tab_spacing
            if not hidden and used + width <= budget:
                used += width
                button.setVisible(True)
            else:
                hidden.append(key)
                button.setVisible(False)
        current = getattr(self, "current", None)
        self.more_button.setChecked(current in hidden)
        if current in hidden:
            # 狹窄時仍看得出目前的分頁，毋須打開「更多」確認。
            self.more_button.setText(self._tab_buttons[current].text())
            if self.more_button.sizeHint().width() > available:
                self.more_button.setText(more)
            while used + self.more_button.sizeHint().width() > available and len(hidden) < len(
                buttons
            ):
                key, button = buttons[len(buttons) - len(hidden) - 1]
                used -= button.sizeHint().width() + self._tab_spacing
                hidden.insert(0, key)
                button.hide()
        self.more_button.setVisible(bool(hidden))
        menu = self.more_button.menu()
        menu.clear()
        for key in hidden:
            action = menu.addAction(self._tab_buttons[key].text())
            action.setCheckable(True)
            action.setChecked(key == getattr(self, "current", None))
            action.triggered.connect(lambda _c=False, k=key: self.select(k, expand=True))
        self.hidden_tabs = hidden

    def set_collapsed(self, collapsed: bool) -> None:
        if collapsed == self.collapsed:
            return
        # 高度只更新一次，快照在原處淡出，不要把鄰近面板來回推動。
        with crossfade(self.window() if collapsed else None, self.ctx, response=0.15):
            self.collapsed = collapsed
            self._apply_collapsed()
            self.height_changed.emit()

    def _lift(self, widget: QWidget) -> QWidget:
        """放進一個和分頁列一樣高的盒子，底下留 TAB_BOTTOM_PAD：東西的垂直中線在整條
        （視窗上緣到卡片線）正中間，不會貼著下緣。收合時沒有卡片，底下的留白跟著拿掉（_layout_row）。"""
        box = QWidget()
        box.setFixedHeight(TAB_CONTENT + font_extra(self.ctx))
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, TAB_BOTTOM_PAD)
        layout.setSpacing(0)
        layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        self._lifts.append(box)
        return box

    def _layout_row(self) -> None:
        """最上面那一列（快速存取鈕、分頁、齒輪…）展開和收合時位置完全一樣：用同一組留白，
        收合只是把下面的展開區藏起來。"""
        self._pad.setFixedHeight(TAB_TOP_PAD)
        self.tab_row.setFixedHeight(TAB_CONTENT + font_extra(self.ctx))
        for box in self._lifts:
            box.setFixedHeight(TAB_CONTENT + font_extra(self.ctx))
            box.layout().setContentsMargins(0, 0, 0, TAB_BOTTOM_PAD)

    def item_center_offset(self) -> int:
        """左右兩邊的東西（視窗按鈕也一樣）的中線，相對於分頁列中線的偏移（往上為負）。"""
        return -(TAB_BOTTOM_PAD // 2)

    def _chevron(self, button: QToolButton, glyph: str) -> None:
        """文字右邊接一個 V 形箭頭圖示（不用文字符號）。從右到左排版，圖示就在文字右邊。"""
        icon = self._glyph_for(glyph)
        if icon is None:
            return
        button.setIcon(icon)
        button.setIconSize(QSize(14, 14))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    def _fit_collapse_button(self) -> None:
        """寬度剛好等於內容（左右留白＋文字＋間距＋箭頭）。

        Qt 算出來的建議寬度比內容多約 11 px：平常文字靠左、箭頭靠右，中間留一大段空隙；
        按住時 Qt 改成把內容集中排，文字就往右跑了約 7 px。寬度剛好時兩種排法重合，按住不會動。"""
        button = self.collapse_button
        button.ensurePolished()
        icon_width = button.iconSize().width()
        spacing = 4  # Qt 的圖示與文字間距（QToolButton 繪製時固定用 4）
        text_width = button.fontMetrics().horizontalAdvance(button.text())
        button.setFixedWidth(2 * space(self.ctx, 2) + text_width + spacing + icon_width)

    def _apply_collapsed(self) -> None:
        self._layout_row()
        self.strip.setVisible(not self.collapsed)
        if not self.collapsed:
            enter(self.strip, self.ctx, 0)  # 展開時浮現；收合由外層快照淡出
        self.collapse_button.setText(
            self.ctx.tr("ribbon.expand.label" if self.collapsed else "ribbon.collapse.label")
        )
        self._chevron(self.collapse_button, "chevron_down" if self.collapsed else "chevron_up")
        self._fit_collapse_button()
        self.collapse_button.setToolTip(
            self.ctx.tr("ribbon.expand" if self.collapsed else "ribbon.collapse")
        )
        self.setFixedHeight(self.needed_height())

    def folder_geometry(self):
        """給 FolderOutline 畫外框用（座標是功能區自己的）：(卡片＝展開區的矩形, (分頁左, 分頁右, 分頁頂))。

        收合時外框退回圓角框。選中的分頁收在「更多」裡時，標籤跟著下拉鈕。"""
        from PySide6.QtCore import QRect

        if self.collapsed or not self.strip.isVisible():
            # 收合：只有一列，外框就是這一列的圓角框（上下留白一樣，裡面的東西置中）
            height = TAB_ROW_HEIGHT + font_extra(self.ctx) + COLLAPSED_EXTRA
            return QRect(0, 0, self.width(), height), None
        origin = self.strip.mapTo(self, QPoint(0, 0))
        card = QRect(origin, self.strip.size())
        tab = None
        button = (
            self.more_button
            if self.current in self.hidden_tabs
            else self._tab_buttons.get(self.current)
        )
        if button is not None and button.isVisibleTo(self):
            tl = button.mapTo(self, QPoint(0, 0))
            tab = (tl.x(), tl.x() + button.width(), tl.y())
        return card, tab

    def set_reserve(self, width: int) -> None:
        self._reserve.setFixedWidth(max(0, width))

    def needed_height(self) -> int:
        strip = 0 if self.collapsed else STRIP_GAP + self._strip_height()
        return TAB_ROW_HEIGHT + font_extra(self.ctx) + strip

    def eventFilter(self, obj, event) -> bool:
        # 雙擊分頁＝收合／展開（Word 的習慣）
        if event.type() == event.Type.MouseButtonDblClick and obj in self._tab_buttons.values():
            self.set_collapsed(not self.collapsed)
            return True
        return super().eventFilter(obj, event)
