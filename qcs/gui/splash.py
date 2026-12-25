"""啟動畫面。

獨立成很輕的模組（只用 PySide6 與字型清單）：啟動時要在匯入 qiskit、matplotlib、整個應用層
**之前**就把它顯示出來，使用者才不會對著空白等好幾秒。畫面用設計權杖畫，不需要圖檔。

版面（720×360）：左上是品牌圖示（Q 字母與量子線融合）、左中是字標（Qircuit 為主、Studio 為次）與中文副標，
右邊是量子電路（Bell 態的 H、CNOT、Z，線條約 35%、閘約 60% 的不透明度，往左淡出），
最下面是真實的初始化狀態（等寬字）、版本號，緊接著一條 2 px 的進度條。

進度條不是假的：每個里程碑對應啟動程序真的走到的那一步（`STAGES`），數字取自實測的啟動耗時比例；
某一步卡住（例如第一次啟動匯入 qiskit 很久），進度條就停在那一步，不會自己往前爬。
背景的電路也跟著進度一個一個出現（Bell 態接好時就是啟動完成），不是另外跑的動畫，所以不會拖長啟動。
結束時淡出，不是直接切換；啟動失敗時畫面上寫出原因與日誌位置。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QScreen,
)
from PySide6.QtWidgets import QWidget

from qcs import __version__
from qcs.gui.theme.fonts import MONO_FONTS, UI_FONTS, resolve_family

SPLASH_W, SPLASH_H, SPLASH_MARGIN = 720, 360, 48  # 邏輯像素
SPLASH_BASELINE = SPLASH_H - 44  # 進度訊息與版本號共用同一條基線，不同字型也對得齊
TRACK_Y, TRACK_H = SPLASH_H - 32, 2  # 進度條：離文字只有一小段距離
SPLASH_REF_SCALE = 1.75  # 字型規格是在 175% 螢幕上量的實際像素；除以它換成邏輯像素
MAX_RADIUS = 12.0  # 視窗圓角（規格 8–12 px）
MIN_SHOW_MS = 700  # 最短顯示時間：載入很快時也停一下，不要閃一下就不見
FADE_MS = 260  # 結束時淡出：太短的話看起來像閃一下就不見

# 啟動程序的里程碑：鍵 → 進度（0～1）。數字是實測啟動耗時的累計比例
# （Qt 0.1 s、qiskit 0.6 s、Aer 0.1 s、matplotlib 0.3 s、應用層 0.2 s、設定與主題 0.4 s、
# 外掛 0.01 s、建立主視窗 1.9 s、顯示 0.3 s），該步「開始」時的進度；做完最後一步才是 1.0
STAGES: dict[str, float] = {
    "qiskit": 0.03,  # 畫面剛出來，開始匯入 qiskit
    "aer": 0.17,  # 模擬器
    "plots": 0.20,  # matplotlib
    "ui": 0.26,  # 應用層與介面
    "settings": 0.32,  # 讀設定、套用主題
    "plugins": 0.43,  # 載入外掛
    "window": 0.44,  # 建立主視窗（最久的一步）
    "show": 0.92,  # 顯示視窗
    "done": 1.0,
}
# 背景電路的每個元件在進度到達這個值時出現（Bell 態一格一格接起來）
CIRCUIT_STEPS = (0.03, 0.17, 0.26, 0.32, 0.44, 0.92)


@dataclass(frozen=True)
class SplashText:
    """啟動畫面的一種文字：字型候選（找第一個系統有的）、規格大小、粗細。"""

    families: tuple[str, ...]
    spec_px: float  # 175% 螢幕上的實際像素（= 邏輯像素 × 1.75）
    bold: bool = False

    def font(self) -> QFont:
        font = QFont(resolve_family(list(self.families)))
        font.setPixelSize(round(self.spec_px / SPLASH_REF_SCALE))
        font.setWeight(QFont.Weight.Bold if self.bold else QFont.Weight.Normal)
        font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        font.setStyleStrategy(
            QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality
        )
        return font


# 啟動畫面字型規格。Inter 不隨程式發佈，沒裝時退回介面字型。
SPLASH_TEXT = {
    "title": SplashText(("Inter", *UI_FONTS), 101, bold=True),  # 字標主體 Qircuit：約 58 px，Bold
    "brand": SplashText(("Inter", *UI_FONTS), 42),  # 字標次要 Studio：約 24 px，Regular
    "subtitle": SplashText(("Noto Sans TC", *UI_FONTS), 33),  # 中文副標：約 19 px，Regular
    "status": SplashText(tuple(MONO_FONTS), 23),  # 初始化狀態：約 13 px，等寬
    "version": SplashText(tuple(MONO_FONTS), 23),  # 版本號：約 13 px，等寬
}


def _alpha(color: str, opacity: float) -> QColor:
    c = QColor(color)
    c.setAlphaF(opacity)
    return c


def _mix(a: str, b: str, t: float) -> QColor:
    """a 到 b 之間 t（0～1）的顏色。啟動畫面的次要文字在暗底上要比一般的次要色亮一點。"""
    ca, cb = QColor(a), QColor(b)
    return QColor(
        round(ca.red() + (cb.red() - ca.red()) * t),
        round(ca.green() + (cb.green() - ca.green()) * t),
        round(ca.blue() + (cb.blue() - ca.blue()) * t),
    )


class Splash(QWidget):
    """啟動畫面。靜態的部分（字標、邊框）和背景電路的每個元件都先畫成圖；
    狀態文字、進度條、已經出現的電路元件是動態的，依進度自己疊上去。

    為什麼不繼承 QSplashScreen：它在 Windows 上第一次 show() 固定要 1.0 秒（實測，不管圖多小、
    第幾次；同樣旗標的一般 QWidget 只要 0.01 秒），而這 1 秒正好卡在「使用者最想看到畫面」的時候。
    這裡用同樣的視窗旗標自己做一個，只實作用得到的幾個方法（pixmap、showMessage、message、finish）。
    """

    def __init__(
        self,
        pix: QPixmap,
        message_color: QColor,
        message_font: QFont,
        *,
        accent: QColor | None = None,
        track_color: QColor | None = None,
        error_color: QColor | None = None,
        circuit_layers: list[QPixmap] | None = None,
        screen: QScreen | None = None,
    ) -> None:
        flags = (
            Qt.WindowType.SplashScreen
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        super().__init__(None, flags)
        self._pix = pix
        self._message = ""
        self._progress = 0.0
        self._failed = False
        self._message_color = message_color
        self._message_font = message_font
        self._accent = accent or QColor(message_color)
        self._track_color = track_color or _alpha(message_color.name(), 0.25)
        self._error_color = error_color or QColor("#e5484d")
        # 背景電路：第 0 層是量子線與格線（一開始就在），之後每層是一個閘或 CNOT
        self._circuit = circuit_layers or []
        self._shown_at: float | None = None
        self._fade: QPropertyAnimation | None = None
        dpr = pix.devicePixelRatio() or 1.0
        self.setFixedSize(round(pix.width() / dpr), round(pix.height() / dpr))
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)  # 圓角外面是透明的
        screen = screen or QGuiApplication.primaryScreen()
        if screen is not None:
            self.move(screen.availableGeometry().center() - self.rect().center())

    def pixmap(self) -> QPixmap:
        return self._pix

    def message(self) -> str:
        return self._message

    def progress(self) -> float:
        return self._progress

    def failed(self) -> bool:
        return self._failed

    def visible_circuit_layers(self) -> int:
        """目前畫出來的背景電路層數（含第 0 層的量子線）。"""
        if not self._circuit:
            return 0
        steps = sum(1 for threshold in CIRCUIT_STEPS if self._progress >= threshold)
        return min(1 + steps, len(self._circuit))

    def showMessage(self, message: str, alignment=None, color=None) -> None:
        """進度訊息（alignment 只為了和 QSplashScreen 的呼叫方式相容；位置固定在左下角基線）。"""
        self._message = message
        if color is not None:
            self._message_color = QColor(color)
        self.repaint()

    def set_stage(self, stage: str, message: str | None = None) -> None:
        """啟動程序走到某一步：進度條移到那一步的里程碑（只往前，不會倒退），訊息換成這一步在做的事。"""
        self._progress = max(self._progress, STAGES[stage])
        if message is not None:
            self._message = message
        self.repaint()

    def fail(self, message: str) -> None:
        """啟動失敗：進度條與文字改成錯誤色，寫出原因與日誌位置；不再蓋在最上層，免得擋住錯誤對話框。"""
        self._failed = True
        self._message = message
        if self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, False)
            self.show()
        self.repaint()

    def showEvent(self, event) -> None:
        if self._shown_at is None:
            self._shown_at = time.monotonic()
        super().showEvent(event)

    def finish(self, widget: QWidget | None = None) -> None:
        """啟動完成。沒有主視窗（widget 是 None）就直接關；有的話先確保最短顯示時間，再淡出。
        主視窗早就顯示出來了，這裡只是讓啟動畫面慢慢退場，不會延後使用者開始操作的時間。"""
        if self._failed:
            return  # 失敗的畫面要一直留著，使用者才看得到原因
        if widget is None or not self.isVisible():
            self.close()
            return
        shown = self._shown_at if self._shown_at is not None else time.monotonic()
        wait = max(0, round(MIN_SHOW_MS - (time.monotonic() - shown) * 1000))
        QTimer.singleShot(wait, self._fade_out)

    def _fade_out(self) -> None:
        if not self.isVisible():
            return
        fade = QPropertyAnimation(self, b"windowOpacity", self)
        fade.setDuration(FADE_MS)
        fade.setStartValue(1.0)
        fade.setEndValue(0.0)
        # 前後都慢：一開始就變淡很多的曲線，看起來像直接消失
        fade.setEasingCurve(QEasingCurve.Type.InOutQuad)
        fade.finished.connect(self.close)
        self._fade = fade
        fade.start()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._pix)
        for layer in self._circuit[: self.visible_circuit_layers()]:
            painter.drawPixmap(0, 0, layer)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.drawContents(painter)

    def drawContents(self, painter: QPainter) -> None:
        color = self._error_color if self._failed else self._message_color
        painter.setFont(self._message_font)
        painter.setPen(color)
        if self._message:
            # 太長（錯誤原因加日誌位置）就在中間縮略，不能蓋到版本號
            room = SPLASH_W - 2 * SPLASH_MARGIN - 90
            text = QFontMetrics(self._message_font).elidedText(
                self._message, Qt.TextElideMode.ElideMiddle, room
            )
            painter.drawText(SPLASH_MARGIN, SPLASH_BASELINE, text)
        # 進度條：軌道＋已完成的部分（2 px，不加圓角陰影）
        left, right = SPLASH_MARGIN, SPLASH_W - SPLASH_MARGIN
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._track_color)
        painter.drawRect(QRectF(left, TRACK_Y, right - left, TRACK_H))
        fraction = 1.0 if self._failed else self._progress
        if fraction > 0:
            painter.setBrush(self._error_color if self._failed else self._accent)
            painter.drawRect(QRectF(left, TRACK_Y, (right - left) * fraction, TRACK_H))


# ── 靜態的畫面 ─────────────────────────────────────────────


def _draw_mark(p: QPainter, x: float, y: float, size: float, color: QColor) -> None:
    """品牌圖示：Q 字母和量子線融合。圓環是 Q 的身體，一條量子線穿過環、中間有控制點，
    右下的斜線是 Q 的尾巴，也像量子線伸出去。沒有外框（外框會讓它像工具列的功能按鈕）。"""
    cx, cy = x + size / 2, y + size / 2
    ring = size * 0.40
    pen = QPen(color, size * 0.075)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(cx, cy), ring, ring)
    p.drawLine(QPointF(cx - ring, cy), QPointF(cx + ring, cy))  # 穿過的量子線
    tail_from = QPointF(cx + ring * 0.40, cy + ring * 0.40)
    p.drawLine(tail_from, QPointF(cx + ring * 1.18, cy + ring * 1.18))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawEllipse(QPointF(cx, cy), size * 0.095, size * 0.095)  # 控制點


WIRE_COUNT = 4


def _circuit_parts(accent: str, left: float, right: float, top: float):
    """回傳背景電路的繪製函式清單：[第 0 層（格線與量子線）, 元件 1, 元件 2, …]。

    元件是 Bell 態接 H、CNOT、Z；每個元件一層，進度到了才疊上去。"""
    gap = 52.0
    wires = [top + gap * i for i in range(WIRE_COUNT)]
    box = 30.0
    gate_pen = QPen(_alpha(accent, 0.62), 1.6)  # 閘的外框（62%）
    fill = _alpha(accent, 0.12)

    def base(p: QPainter) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_alpha(accent, 0.16))  # 點狀格線（16%）
        step = 26.0
        y = top - gap / 2
        while y < wires[-1] + gap / 2:
            x = left
            while x < right:
                p.drawEllipse(QPointF(x, y), 1.0, 1.0)
                x += step
            y += step
        p.setPen(QPen(_alpha(accent, 0.34), 1.3))  # 量子線（34%）
        for wy in wires:
            p.drawLine(QPointF(left, wy), QPointF(right, wy))

    def gate(cx: float, wire: int, label: str):
        def draw(p: QPainter) -> None:
            wy = wires[wire]
            p.setPen(gate_pen)
            p.setBrush(fill)
            p.drawRoundedRect(QRectF(cx - box / 2, wy - box / 2, box, box), 6, 6)
            font = QFont(p.font())
            font.setPixelSize(13)
            font.setWeight(QFont.Weight.Medium)
            p.setFont(font)
            rect = QRectF(cx - box / 2, wy - box / 2, box, box)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

        return draw

    def cnot(cx: float, control: int, target: int):
        def draw(p: QPainter) -> None:
            p.setPen(gate_pen)
            p.drawLine(QPointF(cx, wires[control]), QPointF(cx, wires[target]))
            p.setBrush(_alpha(accent, 0.75))  # 控制點（75%）
            p.drawEllipse(QPointF(cx, wires[control]), 4.0, 4.0)
            p.setBrush(fill)
            wy = wires[target]
            p.drawEllipse(QPointF(cx, wy), 12.0, 12.0)
            p.drawLine(QPointF(cx - 12, wy), QPointF(cx + 12, wy))
            p.drawLine(QPointF(cx, wy - 12), QPointF(cx, wy + 12))

        return draw

    return [
        base,
        gate(left + 70, 0, "H"),
        gate(left + 70, 2, "H"),
        cnot(left + 130, 0, 1),
        cnot(left + 195, 1, 3),
        cnot(left + 255, 0, 1),
        gate(left + 310, 1, "Z"),
    ]


def _circuit_layers(accent: str, size, dpr: float, font: QFont) -> list[QPixmap]:
    """把背景電路的每個元件畫成一張透明的圖（左邊淡出、圓角之外裁掉），進度到了就疊上去。"""
    fade_from = SPLASH_W * 0.50
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0.5, 0.5, SPLASH_W - 1, SPLASH_H - 1), MAX_RADIUS, MAX_RADIUS)
    layers = []
    for draw in _circuit_parts(accent, fade_from - 20, SPLASH_W + 10, 96):
        layer = QPixmap(size)
        layer.setDevicePixelRatio(dpr)
        layer.fill(Qt.GlobalColor.transparent)
        lp = QPainter(layer)
        lp.setRenderHint(QPainter.RenderHint.Antialiasing)
        lp.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        lp.setClipPath(clip)
        lp.setFont(font)
        draw(lp)
        lp.setClipping(False)
        lp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        mask = QLinearGradient(
            fade_from - 20, 0, fade_from + 60, 0
        )  # 淡出只留在最左邊一小段，H 閘要看得清楚
        mask.setColorAt(0.0, QColor(0, 0, 0, 0))
        mask.setColorAt(1.0, QColor(0, 0, 0, 255))
        lp.fillRect(QRectF(0, 0, SPLASH_W, SPLASH_H), mask)
        lp.end()
        layers.append(layer)
    return layers


def draw_splash(tokens, name: str, subtitle: str, *, screen: QScreen | None = None) -> Splash:
    """用設計權杖畫一張啟動畫面，不需要圖檔。

    依螢幕縮放（例如 175%）用實際像素數畫，否則 Windows 會把小圖放大，字就糊了。
    name 的第一個字是字標主體（Qircuit），其餘是次要識別（Studio）。
    """
    t = tokens
    screen = screen or QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen is not None else 1.0
    pix = QPixmap(round(SPLASH_W * dpr), round(SPLASH_H * dpr))
    pix.setDevicePixelRatio(dpr)  # 之後一律用邏輯座標畫
    pix.fill(Qt.GlobalColor.transparent)
    accent = t["color.accent"]
    radius = min(float(t["radius.lg"]), MAX_RADIUS)
    card = QPainterPath()
    card.addRoundedRect(QRectF(0.5, 0.5, SPLASH_W - 1, SPLASH_H - 1), radius, radius)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.fillPath(card, QColor(t["color.card"]))

    # 品牌圖示（Q 與量子線融合），沒有外框
    _draw_mark(p, SPLASH_MARGIN, 40, 46, QColor(accent))

    # 字標：Qircuit 是主體，Studio 是次要識別（大小與粗細都不同），共用同一條基線
    text, muted = t["color.text"], t["color.text-muted"]
    main, _, rest = name.partition(" ")
    base_y = 192
    title_font = SPLASH_TEXT["title"].font()
    p.setFont(title_font)
    p.setPen(QColor(text))
    p.drawText(SPLASH_MARGIN, base_y, main)
    if rest:
        main_w = QFontMetrics(title_font).horizontalAdvance(main)
        p.setFont(SPLASH_TEXT["brand"].font())
        p.setPen(_mix(muted, text, 0.35))
        p.drawText(SPLASH_MARGIN + main_w + 14, base_y, rest)
    p.setFont(SPLASH_TEXT["subtitle"].font())
    p.setPen(_mix(muted, text, 0.45))  # 副標比一般的次要色亮一階（暗底上要看得清）
    p.drawText(SPLASH_MARGIN, base_y + 40, subtitle)

    # 版本號放右下角（和狀態文字同一條基線、同一套等寬字型）
    version_font = SPLASH_TEXT["version"].font()
    p.setFont(version_font)
    p.setPen(_mix(muted, text, 0.3))
    version = f"v{__version__}"
    width = QFontMetrics(version_font).horizontalAdvance(version)
    p.drawText(SPLASH_W - SPLASH_MARGIN - width, SPLASH_BASELINE, version)

    # 邊框（細）
    p.setPen(QPen(QColor(t["color.border"]), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(card)
    p.end()
    layers = _circuit_layers(accent, pix.size(), dpr, SPLASH_TEXT["version"].font())
    return Splash(
        pix,
        _mix(muted, text, 0.3),
        SPLASH_TEXT["status"].font(),
        accent=QColor(accent),
        track_color=QColor(t["color.border"]),
        error_color=QColor(t["color.error"]),
        circuit_layers=layers,
        screen=screen,
    )
