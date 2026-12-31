"""主題引擎：設定 → 設計權杖 → QSS、調色盤（QPalette）、字型，並即時套用。"""

from __future__ import annotations

import contextlib
import logging
import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QMainWindow,
    QMenu,
    QScrollBar,
    QTableView,
    QWidget,
)

from qcs.app.builtin import DEFAULT_RADIUS
from qcs.app.context import AppContext
from qcs.app.style.contrast import NON_TEXT_MIN, ensure_contrast
from qcs.app.style.oklch import hex_to_oklch
from qcs.app.style.render import render_qss
from qcs.app.style.snippets import (
    SETTING_ENABLED,
    Kind,
    Snippet,
    SnippetError,
    create_snippet,
    merged_token_overrides,
    render_snippet_qss,
    scan_snippets,
)
from qcs.app.style.themes import (
    ACCENT_TOKENS,
    BUILTIN_THEMES,
    ThemeSpec,
    import_theme,
    is_color_token,
    load_user_themes,
    resolve_accent,
    resolve_theme,
)
from qcs.app.style.tokens import FIXED_PHASE0, GATE_HUES, NOTICE_TONES, Tokens, build_tokens
from qcs.core.messages import lmsg
from qcs.gui.app_events import app_events_paused, listen_app_events
from qcs.gui.motion import crossfade
from qcs.gui.theme.fonts import (
    CRISP_BELOW_SCALE,
    CRISP_CJK_FONTS,
    MONO_FONTS,
    SYMBOL_FONTS,
    UI_FONTS,
    first_installed,
    resolve_family,
)
from qcs.gui.theme.qss_check import check_qss
from qcs.gui.theme.snippet_watcher import SnippetWatcher
from qcs.gui.theme.system import effective_theme_id, system_mode
from qcs.gui.widgets.combo_popup import (
    popup_delegates_kept,
    position_choice,
    prepare_choice,
)
from qcs.gui.widgets.data_table import DataTable
from qcs.gui.widgets.field_state import STATE_PROPERTY, field_state, set_spin_hover
from qcs.gui.widgets.interaction import (
    INTERACTION_EVENTS,
    interaction_event,
    reset_interaction,
)
from qcs.gui.widgets.rounded_rows import RowStyle
from qcs.gui.widgets.rounded_rows import install as install_rounded_rows
from qcs.gui.widgets.rounded_tip import hide_tip, show_tip, tip_visible

log = logging.getLogger(__name__)

_RESTYLE_NOTICES = (QEvent.Type.ApplicationFontChange, QEvent.Type.ApplicationPaletteChange)

TEMPLATE_PATH = Path(__file__).parent / "base.qss.tpl"


def _installed_choice(preferred: str) -> str | None:
    """只認實際安裝的單一字型；換電腦後保留設定，但顯示效果應和自動一樣。"""
    from PySide6.QtGui import QFontDatabase

    if preferred and preferred.casefold() in {f.casefold() for f in QFontDatabase.families()}:
        return preferred
    return None


def has_tabular_figures(family: str) -> bool:
    """開了 lnum、tnum 之後，0–9 是不是一樣寬。有些字型（例如部分版本的 DM Sans）沒有這些特性。"""
    from PySide6.QtGui import QFont, QFontMetricsF

    font = QFont(family)
    font.setPixelSize(32)
    for tag in ("lnum", "tnum"):
        font.setFeature(QFont.Tag(tag), 1)
    metrics = QFontMetricsF(font)
    advances = [metrics.horizontalAdvance(str(digit)) for digit in range(10)]
    return max(advances) - min(advances) < 0.1


def figures_font(preferred: str, fallbacks: list[str]) -> str:
    """數值欄用的字型：介面字型數字等寬就沿用，否則找第一個裝了、且等寬的後備字型。"""
    if has_tabular_figures(preferred):
        return preferred
    for family in fallbacks:
        if _installed_choice(family) and has_tabular_figures(family):
            return family
    return preferred


def pick_font(preferred: str, automatic: list[str]) -> str:
    return _installed_choice(preferred) or resolve_family(automatic)


def current_theme(ctx: AppContext) -> tuple[ThemeSpec, str | None]:
    """目前設定的主題。找不到就退回預設主題，並附一則白話警告。"""
    return resolve_theme(effective_theme_id(ctx), ctx.services.get("user_themes", {}))


def _stroke_icon_path(name: str, color: str, size: int, width: float, points) -> str:
    """一條圓頭圓角的折線畫成透明底的小 PNG。QSS 的 `image:` 只吃圖檔，所以用主題顏色畫好，
    放在暫存資料夾（同名同色同檔，已經有就直接用）。回傳 QSS 用的路徑（一律正斜線）。"""
    import tempfile

    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QImage, QPainter, QPen

    folder = Path(tempfile.gettempdir()) / "qcs-icons"
    path = folder / f"{name}-{color.lstrip('#').lower()}.png"
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        image = QImage(size, size, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline([QPointF(x, y) for x, y in points])
        painter.end()
        image.save(str(path))
    return path.as_posix()


def chevron_icon_path(color: str, *, up: bool = False) -> str:
    """下拉選單的小箭頭（V 形線條）。2 倍解析度（48 px，QSS 裡用 12px 顯示），高 DPI 螢幕才不糊。"""
    y1, y2 = (30, 18) if up else (18, 30)
    return _stroke_icon_path(
        f"chevron-{'up' if up else 'down'}", color, 48, 4.5, [(13, y1), (24, y2), (35, y1)]
    )


def check_icon_path(color: str) -> str:
    """勾選框裡的勾。勾選框內側只有 12 px（150% 縮放是 18 px），所以畫在 64 px 上再縮小；
    線寬 9（縮到 12 px 約 1.7 px）：試過 6、7.5，100% 縮放時勾太細、看起來像一點雜訊。"""
    return _stroke_icon_path("check", color, 64, 9.0, [(14, 33), (26, 45), (50, 20)])


def _shape_icon_path(name: str, color: str, logical: int, margin_right: int, draw) -> str:
    """小圖示畫成透明底 PNG：1 倍和 @2x 兩個檔。QSS 寫 1 倍的路徑，高 DPI 螢幕 Qt 會自己改拿 @2x 的。

    給 `background-image` 用（輸入框右邊的鎖頭、驚嘆號）：背景圖不會縮放，要畫成剛好的大小。
    圖檔右邊留 margin_right 的空白：背景圖貼齊外框右邊時，圖示和外框之間就有這段距離。"""
    import tempfile

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter

    folder = Path(tempfile.gettempdir()) / "qcs-icons"
    stem = f"{name}-{color.lstrip('#').lower()}-{logical}-{margin_right}"
    for scale, suffix in ((1, ".png"), (2, "@2x.png")):
        path = folder / f"{stem}{suffix}"
        if path.exists():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        image = QImage(
            (logical + margin_right) * scale, logical * scale, QImage.Format.Format_ARGB32
        )
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(scale, scale)
        draw(painter, QColor(color), float(logical))
        painter.end()
        image.save(str(path))
    return (folder / f"{stem}.png").as_posix()


def _draw_lock(painter, color: QColor, s: float) -> None:
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QPainterPath, QPen

    pen = QPen(color, s * 0.11)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    shackle = QPainterPath()  # 鎖環
    shackle.moveTo(s * 0.32, s * 0.46)
    shackle.lineTo(s * 0.32, s * 0.33)
    shackle.arcTo(QRectF(s * 0.32, s * 0.12, s * 0.36, s * 0.42), 180, -180)
    shackle.lineTo(s * 0.68, s * 0.46)
    painter.drawPath(shackle)
    painter.drawRoundedRect(QRectF(s * 0.2, s * 0.46, s * 0.6, s * 0.42), s * 0.1, s * 0.1)
    painter.setBrush(color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(s * 0.5, s * 0.66), s * 0.06, s * 0.06)  # 鑰匙孔


def _draw_alert(painter, color: QColor, s: float) -> None:
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QPen

    pen = QPen(color, s * 0.1)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QRectF(s * 0.08, s * 0.08, s * 0.84, s * 0.84))
    painter.drawLine(QPointF(s * 0.5, s * 0.28), QPointF(s * 0.5, s * 0.55))
    painter.setBrush(color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(s * 0.5, s * 0.71), s * 0.065, s * 0.065)


def lock_icon_path(color: str) -> str:
    """唯讀輸入框右邊的鎖頭（12 px，右邊留 12 px）。"""
    return _shape_icon_path("lock", color, 12, 12, _draw_lock)


def alert_icon_path(color: str, margin_right: int = 11) -> str:
    """不合法輸入框右邊圓圈裡的驚嘆號（14 px，右邊預設留 11 px）。數字框出現小膠囊時用另一張：
    右邊留到小膠囊左邊再隔 stepper.gap，驚嘆號就在小膠囊旁邊。"""
    return _shape_icon_path("alert", color, 14, margin_right, _draw_alert)


def _notice_pen(painter, color: QColor, s: float) -> None:
    from PySide6.QtGui import QPen

    pen = QPen(color, s * 0.09)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _draw_info(painter, color: QColor, s: float) -> None:
    """圓圈裡的 i（提示、中性）。"""
    from PySide6.QtCore import QPointF, QRectF

    _notice_pen(painter, color, s)
    painter.drawEllipse(QRectF(s * 0.08, s * 0.08, s * 0.84, s * 0.84))
    painter.drawLine(QPointF(s * 0.5, s * 0.45), QPointF(s * 0.5, s * 0.72))
    painter.setBrush(color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(s * 0.5, s * 0.29), s * 0.065, s * 0.065)


def _draw_success(painter, color: QColor, s: float) -> None:
    """圓圈裡的勾（成功）。"""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QPolygonF

    _notice_pen(painter, color, s)
    painter.drawEllipse(QRectF(s * 0.08, s * 0.08, s * 0.84, s * 0.84))
    points = [(0.3, 0.52), (0.44, 0.65), (0.7, 0.37)]
    painter.drawPolyline(QPolygonF([QPointF(s * x, s * y) for x, y in points]))


def _draw_warning(painter, color: QColor, s: float) -> None:
    """三角形裡的驚嘆號（警告）：和錯誤的圓圈形狀不同，色弱的人也分得出來。"""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPolygonF

    _notice_pen(painter, color, s)
    triangle = [(0.5, 0.1), (0.93, 0.86), (0.07, 0.86)]
    painter.drawPolygon(QPolygonF([QPointF(s * x, s * y) for x, y in triangle]))
    painter.drawLine(QPointF(s * 0.5, s * 0.38), QPointF(s * 0.5, s * 0.6))
    painter.setBrush(color)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(QPointF(s * 0.5, s * 0.73), s * 0.06, s * 0.06)


_NOTICE_DRAW = {
    "info": _draw_info,
    "success": _draw_success,
    "warning": _draw_warning,
    "error": _draw_alert,
    "neutral": _draw_info,
}


def notice_icon_path(tone: str, color: str, size: int) -> str:
    """行內提示的圖示（size × size，右邊不留白：和文字的間距由樣式表的 margin 決定）。"""
    return _shape_icon_path(f"notice-{tone}", color, size, 0, _NOTICE_DRAW[tone])


def follows_theme_radius(ctx: AppContext, spec: ThemeSpec | None = None) -> bool:
    """舊設定保持原本優先順序；勾選框明確指定後不再用數字猜測。"""
    settings = ctx.settings
    mode = settings.get("appearance.radius_mode")
    if mode != "legacy":
        return mode == "theme"
    if settings.get("appearance.radius") == DEFAULT_RADIUS:
        return True
    spec = spec if spec is not None else current_theme(ctx)[0]
    return not spec.builtin and any(k.startswith("radius.") for k in spec.overrides)


def _cjk_fallback(ui: str | None) -> str:
    """手選字型若能顯示繁中就照用，否則沿用 Clay 的中文後備順序。"""
    from PySide6.QtGui import QFontDatabase

    if ui and QFontDatabase.WritingSystem.TraditionalChinese in QFontDatabase.writingSystems(ui):
        return ui
    return resolve_family(UI_FONTS)


def _crisp_cjk(ctx: AppContext) -> str | None:
    """螢幕縮放不到 125% 時改用的中文字型；不需要換，或系統沒有，就是 None。

    `screen_scale` 是主視窗所在螢幕的縮放，由啟動流程與主視窗更新；還沒有主視窗時看主螢幕。"""
    scale = ctx.services.get("screen_scale")
    if scale is None:
        screen = QGuiApplication.primaryScreen()
        scale = screen.devicePixelRatio() if screen is not None else 1.0
    return first_installed(", ".join(CRISP_CJK_FONTS)) if scale < CRISP_BELOW_SCALE else None


def tokens_from_settings(
    ctx: AppContext,
    theme: ThemeSpec | None = None,
    snippet_tokens: dict[str, Any] | None = None,
) -> Tokens:
    """設定 → 權杖。theme 預設是目前設定的主題；外觀視窗預覽別的主題時才傳入。

    snippet_tokens 是使用者權杖片段合併後的結果，最後套用（蓋過主題檔的覆寫）。
    預覽別的主題時不帶它：預覽要呈現的是「那個主題本身」。
    """
    s = ctx.settings
    spec = theme if theme is not None else current_theme(ctx)[0]
    gate_colors = {name: color for name in GATE_HUES if (color := s.get(f"appearance.gate.{name}"))}
    accent, theme_overrides, accent_custom = resolve_accent(
        spec, s.get("appearance.accent"), s.get("appearance.accent_mode")
    )
    if spec.builtin:
        for name in gate_colors:
            for end in ("", ".hi", ".lo", ".on"):
                theme_overrides.pop(f"gate.{name}{end}", None)
    ui = _installed_choice(s.get("appearance.font_ui"))
    if ui and spec.builtin and not {"font.ui", "font.sans"} & (snippet_tokens or {}).keys():
        # 手選字型必須排在品牌字型之前。保留中文後備、標題與襯線字的獨立偏好，
        # 自訂主題與片段仍可明確指定自己的字型。
        theme_overrides["font.ui.prefer"] = ui
    crisp = _crisp_cjk(ctx)
    if crisp and spec.builtin:  # 內建主題指定的就是預設的 Noto Sans TC，不是另外挑的字型
        for key in ("font.cjk.prefer", "font.cjk.serif.prefer"):
            theme_overrides.pop(key, None)
    # 只用主題原本的品牌色當資料色預設值，不讓設定或樣式片段的介面色蓋過圖表。
    for slot, legacy in (
        ("ideal", "color.accent"),
        ("noisy", "gate.multi"),
        ("mitigated", "gate.phase"),
        ("reference", "gate.rotation"),
    ):
        key = f"chart.{slot}"
        if key not in theme_overrides and legacy in spec.overrides:
            theme_overrides[key] = spec.overrides[legacy]
    if not follows_theme_radius(ctx, spec):
        theme_overrides = {k: v for k, v in theme_overrides.items() if not k.startswith("radius.")}
    radius = (
        DEFAULT_RADIUS if s.get("appearance.radius_mode") == "theme" else s.get("appearance.radius")
    )
    overrides = {**theme_overrides, **(snippet_tokens or {})}
    cjk = _cjk_fallback(ui)
    if crisp and cjk != ui:  # 手選的中文字型照用
        cjk = crisp
    tokens = build_tokens(
        mode=spec.mode,
        accent=accent,
        font_size=s.get("appearance.font_size"),
        radius=radius,
        density=s.get("appearance.density"),
        font_ui=ui or cjk,
        font_mono=pick_font(s.get("appearance.font_mono"), MONO_FONTS),
        contrast=spec.contrast,
        surface=spec.surface,
        motion=s.get("appearance.motion"),
        gate_colors=gate_colors,
        overrides=overrides or None,
    )
    # 內文／標題有獨立的中文襯線偏好，沒有指定或找不到才跟著中文介面。
    for key in ("font.cjk", "font.cjk.serif"):
        if preferred := overrides.get(key) or overrides.get(f"{key}.prefer"):
            cjk = first_installed(preferred) or cjk
        tokens[key] = cjk
    # 相位配色：固定色環＝所有主題的相位 0 都是同一個顏色（預設跟著主題的強調色）。樣式片段自己指定了就用它的
    if s.get("appearance.phase_colors") == "fixed" and "color.phase0" not in (snippet_tokens or {}):
        tokens["color.phase0"] = FIXED_PHASE0
    if accent_custom and not (snippet_tokens or {}).keys() & set(ACCENT_TOKENS):
        # 使用者的強調色是依「基本款的底色」算出對比度的，但品牌主題換了底色：
        # 用主題最後的底色重新檢查文字色與焦點環
        surfaces = [tokens[f"color.{n}"] for n in ("bg", "surface", "card", "surface-raised")]
        tokens["color.accent-text"] = ensure_contrast(
            hex_to_oklch(tokens["color.accent-text"]), surfaces
        )
        tokens["color.focus-ring"] = ensure_contrast(
            hex_to_oklch(tokens["color.focus-ring"]),
            [tokens["color.card"], tokens["color.bg"]],
            NON_TEXT_MIN,
        )
    # 圖示路徑也是權杖（樣式片段可以覆寫成自己的圖）；顏色跟著次要文字色
    if not tokens.get("icon.chevron-down"):  # 樣式片段自己指定了圖就用它的
        tokens["icon.chevron-down"] = chevron_icon_path(tokens["color.text-muted"])
    if not tokens.get("icon.chevron-down-disabled"):  # 停用的下拉選單：箭頭和文字一起變淡
        tokens["icon.chevron-down-disabled"] = chevron_icon_path(tokens["color.text-disabled"])
    # 勾選框的勾：顏色和填色成對（填色上的文字色，對比已由 CONTRAST_PAIRS 保證）。
    # 停用時填色是 color.text-disabled，勾用卡片色：兩者至少 3:1（停用字的規則）
    checks = {
        "icon.check": "color.on-accent",
        "icon.check-ideal": "chart.ideal.on",
        "icon.check-noisy": "chart.noisy.on",
        "icon.check-mitigated": "chart.mitigated.on",
        "icon.check-disabled": "color.card",
    }
    for key, color in checks.items():
        if not tokens.get(key):
            tokens[key] = check_icon_path(tokens[color])
    # 輸入框的狀態圖示：唯讀的鎖頭用次要文字色（和唯讀的字同色）、不合法的驚嘆號和紅框同色；
    # 數字框小膠囊裡的上下箭頭用文字色（小膠囊底色對文字色的對比由 CONTRAST_PAIRS 保證）
    painters = {
        "icon.lock": lambda: lock_icon_path(tokens["color.text-muted"]),
        "icon.alert": lambda: alert_icon_path(tokens["color.error"]),
        "icon.alert-stepper": lambda: alert_icon_path(
            tokens["color.error"],
            int(tokens["stepper.inset"])
            + int(tokens["stepper.width"])
            + int(tokens["stepper.gap"]),
        ),
        "icon.stepper-up": lambda: chevron_icon_path(tokens["color.text"], up=True),
        "icon.stepper-down": lambda: chevron_icon_path(tokens["color.text"]),
        # 行內提示的圖示：顏色是 notice.<語氣>.icon（對提示底色至少 3:1，CONTRAST_PAIRS 會驗）
        **{
            f"icon.notice-{tone}": (
                lambda tone=tone: notice_icon_path(
                    tone, tokens[f"notice.{tone}.icon"], int(tokens["notice.icon-size"])
                )
            )
            for tone in NOTICE_TONES
        },
    }
    for key, paint in painters.items():
        if not tokens.get(key):
            tokens[key] = paint()
    return tokens


def build_palette(t: Tokens) -> QPalette:
    """讓沒有被 QSS 涵蓋到的元件（例如系統對話框）也使用相同配色。"""
    p = QPalette()

    def c(name: str) -> QColor:
        return QColor(t[name])

    pairs = {
        QPalette.ColorRole.Window: "color.bg",
        QPalette.ColorRole.WindowText: "color.text",
        QPalette.ColorRole.Base: "color.card",
        QPalette.ColorRole.AlternateBase: "color.surface",
        QPalette.ColorRole.Text: "color.text",
        QPalette.ColorRole.Button: "color.surface-raised",
        QPalette.ColorRole.ButtonText: "color.text",
        QPalette.ColorRole.ToolTipBase: "color.surface-raised",
        QPalette.ColorRole.ToolTipText: "color.text",
        QPalette.ColorRole.Highlight: "color.accent",
        QPalette.ColorRole.HighlightedText: "color.on-accent",
        QPalette.ColorRole.PlaceholderText: "color.text-muted",
        QPalette.ColorRole.Link: "color.accent-text",
    }
    for role, name in pairs.items():
        p.setColor(role, c(name))
    for role in (
        QPalette.ColorRole.Text,
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.ButtonText,
    ):
        p.setColor(QPalette.ColorGroup.Disabled, role, c("color.text-disabled"))
    return p


def _might_be_rich_text(text: str) -> bool:
    """Qt 的 mightBeRichText 在 PySide6 掛在 QtGui.Qt 上（QtCore.Qt 沒有）。"""
    from PySide6 import QtGui

    return bool(QtGui.Qt.mightBeRichText(text))


class RoundedPopupFilter(QObject):
    """讓選單的圓角真的看得到。

    QSS 的 border-radius 只畫了圓角的邊框，選單視窗本身還是方的，四個角會露出黑底。
    把選單設成無邊框、背景透明（並關掉系統陰影，系統陰影是方的），圓角才會透出下面的畫面。
    要在選單第一次顯示之前設定，所以攔 Polish 事件。
    """

    # 數字框裡文字離左右邊框的距離（像素）。樣式表的 padding 管不到數字框裡面那個輸入區（它的位置是 0，
    # 文字貼著邊框；一般的文字框 QLineEdit 就正常），所以改設輸入區自己的文字邊距。
    # 由 ThemeEngine.apply() 依 space.3 權杖更新，換密度時一起變
    spin_margin = 12
    # 錯誤的數字框右邊的文字邊距：驚嘆號會在小膠囊左邊，字要停在它左邊（stepper.alert-pad）
    spin_alert_margin = 20
    # 表格整列選取的圓角高亮（widgets/rounded_rows.py）：所有表格共用這一份，換主題時由 apply() 更新
    row_style = RowStyle()
    # 提示框的設計權杖（換主題時由 apply() 更新）
    tip_tokens: dict | None = None
    interaction_ctx: AppContext | None = None
    # 滑鼠一操作就收起提示框
    _TIP_DISMISS = (
        QEvent.Type.Leave,
        QEvent.Type.MouseButtonPress,
        QEvent.Type.Wheel,
        QEvent.Type.KeyPress,
        QEvent.Type.Hide,
        QEvent.Type.WindowDeactivate,
    )
    # 數字框的滑過狀態：進來、離開，以及停用（停用時滑鼠還停在上面也要把箭頭收起來）
    _SPIN_HOVER = (QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.EnabledChange)
    # 會用到的事件，其他的不會送進來。eventFilter 多看一種事件時，這裡也要加
    KINDS = frozenset(
        (
            *INTERACTION_EVENTS,
            *_TIP_DISMISS,
            *_SPIN_HOVER,
            QEvent.Type.ToolTip,
            QEvent.Type.Polish,
            QEvent.Type.Show,
            QEvent.Type.DynamicPropertyChange,
        )
    )
    # 上一格滾輪捲動面板時，滑鼠在哪裡（螢幕座標）。使用者按了滑鼠或鍵盤就清掉
    _scrolled_at: QPointF | None = None
    _WHEEL_WOBBLE = 10  # 轉滾輪時滑鼠難免晃動，這麼多像素以內都算沒有移動

    def apply_spin_margin(self, spin: QAbstractSpinBox) -> None:
        edit = spin.lineEdit()
        if edit is not None:
            right = self.spin_margin
            if field_state(spin) == "invalid":
                right = max(right, self.spin_alert_margin)
            edit.setTextMargins(self.spin_margin, 0, right, 0)

    @staticmethod
    def _will_scroll(bar: QScrollBar, event) -> bool:
        """往這個方向還捲得動嗎？已經到底就不算「正在捲動」。"""
        if event.angleDelta().y() < 0:
            return bar.value() < bar.maximum()
        return bar.value() > bar.minimum()

    def _leaves_wheel_to_panel(self, obj, event) -> bool:
        """滑鼠下面的欄位要不要把這一格滾輪讓給外層的面板。捲軸已隱藏，滾輪是唯一的捲動方式。"""
        if not isinstance(obj, (QAbstractSpinBox, QComboBox, QAbstractSlider)):
            return False
        at = self._scrolled_at
        if at is not None and (event.globalPosition() - at).manhattanLength() <= self._WHEEL_WOBBLE:
            return True  # 滑鼠沒動，是面板捲到一半，欄位剛好跑到滑鼠下面
        return not isinstance(obj, QAbstractSlider) and not obj.hasFocus()

    def eventFilter(self, obj, event) -> bool:
        # 整個 QApplication 的過濾器，在收到事件的執行緒裡被呼叫；背景執行緒物件的事件不能在這裡碰 Qt 元件
        # 直接查主執行緒，避免過濾事件時再替 QThread 取得 Python 包裝物件。
        if not QThread.isMainThread():
            return False
        kind = event.type()
        if kind in INTERACTION_EVENTS:
            interaction_event(obj, event, self.interaction_ctx)
        if kind == QEvent.Type.ToolTip and isinstance(obj, QWidget):
            # Qt 內建的提示框只有一行：很長的說明會橫跨整個螢幕。純文字的提示一律改用
            # 圓角、自動換行的 RoundedTip（寬度有上限，也不依賴視窗有沒有焦點）
            text = obj.toolTip()
            if text and not _might_be_rich_text(text):
                show_tip(text, event.globalPos(), self.tip_tokens)
                return True
        elif kind in self._TIP_DISMISS and tip_visible():
            hide_tip()
        if kind in self._SPIN_HOVER and isinstance(obj, QAbstractSpinBox):
            # 數字框的上下箭頭只在滑鼠移上去時出現（樣式表的 :hover 到不了那兩個小按鈕）
            if kind == QEvent.Type.EnabledChange:
                set_spin_hover(obj, obj.underMouse())  # 停用的不會出現（set_spin_hover 會檢查）
            else:
                set_spin_hover(obj, kind == QEvent.Type.Enter)
        if kind == QEvent.Type.Polish and isinstance(obj, QAbstractSpinBox):
            self.apply_spin_margin(obj)
        elif (
            kind == QEvent.Type.DynamicPropertyChange
            and isinstance(obj, QAbstractSpinBox)
            and bytes(event.propertyName().data()) == STATE_PROPERTY.encode()
        ):
            self.apply_spin_margin(obj)  # 變成錯誤（或改好了）：右邊的文字邊距跟著換
        if kind == QEvent.Type.Polish and isinstance(obj, QTableView):
            install_rounded_rows(obj, self.row_style)
        if kind == QEvent.Type.Polish and isinstance(obj, QComboBox):
            prepare_choice(obj)
        elif (
            kind == QEvent.Type.Show
            and isinstance(obj, QWidget)
            and obj.inherits("QComboBoxPrivateContainer")
        ):
            position_choice(obj, self.interaction_ctx)
        if kind == QEvent.Type.Polish and isinstance(obj, QMenu):
            obj.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
            obj.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
            obj.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        elif kind == QEvent.Type.Polish and isinstance(obj, (QAbstractSpinBox, QComboBox)):
            obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # 點一下才取得焦點，滾輪經過不會改值
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self._scrolled_at = None
        elif kind == QEvent.Type.Wheel and isinstance(obj, QScrollBar):
            if self._will_scroll(obj, event):
                self._scrolled_at = event.globalPosition()
        elif kind == QEvent.Type.Wheel and self._leaves_wheel_to_panel(obj, event):
            area = obj.parentWidget()
            while area is not None and not isinstance(area, QAbstractScrollArea):
                area = area.parentWidget()
            if area is None:
                return False
            QCoreApplication.sendEvent(area.viewport(), event)
            return True
        return False


def _valid_snippet_color(value: str) -> bool:
    """QColor 接受色名與十六進位值，樣式表另支援 rgb 和 rgba。"""
    if QColor.isValidColorName(value):
        return True
    match = re.fullmatch(r"(rgba?)\(([^()]+)\)", value.strip(), re.IGNORECASE)
    if not match:
        return False
    parts = [part.strip() for part in match[2].split(",")]
    if len(parts) != len(match[1]):
        return False
    for index, part in enumerate(parts):
        if index == 3 and re.fullmatch(r"(?:0?\.\d+|1\.0+)", part):
            continue
        if not re.fullmatch(r"\d{1,3}%?", part):
            return False
        if int(part.rstrip("%")) > (100 if part.endswith("%") else 255):
            return False
    return True


class ThemeEngine(QObject):
    """設定的 appearance.* 一改，就重新產生並套用整個介面。也負責使用者的樣式片段。

    safe_mode：安全模式（啟動時按住 Shift）。不套用任何樣式片段，也不監看資料夾，
    用來救援被壞片段弄得不能用的介面。
    """

    changed = Signal(dict)
    system_scheme_changed = Signal()  # 固定主題時，外觀視窗也能更新「跟隨系統」的暫選預覽。
    snippets_changed = Signal()  # 片段清單或狀態更新了（管理頁據此重畫）
    snippet_problem = Signal(str, str)  # (檔名, 白話原因)：某個已開啟的片段新出現了問題

    def __init__(
        self, app: QApplication, ctx: AppContext, *, safe_mode: bool = False, watch: bool = True
    ) -> None:
        super().__init__()
        self._app = app
        self._ctx = ctx
        self._template = TEMPLATE_PATH.read_text(encoding="utf-8")
        self.tokens: Tokens = {}
        self.stylesheet = ""
        self.user_themes: dict[str, ThemeSpec] = {}
        self.warnings: list[str] = []  # 載入主題時的白話警告（壞掉的主題檔、找不到的主題）
        self.safe_mode = safe_mode
        self.snippets: list[Snippet] = []
        self.stylesheet_error = ""  # 最後套用的整份樣式表有沒有解析失敗（空字串＝沒問題）
        self._reported: dict[str, str] = {}  # 已經提醒過的片段問題，同一個問題不重複提醒
        self._watcher: SnippetWatcher | None = None
        self._closed = False
        self._applied: tuple[str, Tokens] | None = None  # 上一次真的套用到介面的（樣式表, 權杖）
        ctx.services["theme"] = self
        ctx.services["safe_mode"] = safe_mode
        ctx.services["system_theme_mode"] = system_mode()
        self._scheme_connection = app.styleHints().colorSchemeChanged.connect(
            self._on_system_scheme_changed
        )
        self.reload_themes()
        self.snippets_dir.mkdir(parents=True, exist_ok=True)
        self._rescan_snippets()
        if watch and not safe_mode:
            self._watcher = SnippetWatcher(
                self.snippets_dir, lambda: [s.path for s in self.snippets], self.apply
            )
        # 這是整個 QApplication 的選單行為，換視窗、換主題都沿用同一個。
        popup_filter = app.findChild(
            RoundedPopupFilter, options=Qt.FindChildOption.FindDirectChildrenOnly
        )
        if popup_filter is None:
            popup_filter = RoundedPopupFilter(app)
            listen_app_events(popup_filter, popup_filter.KINDS)
        popup_filter.interaction_ctx = ctx
        ctx.settings.committed.connect(self._on_setting_changed)

    def _refresh_widgets(self, *, motion_only: bool = False) -> None:
        """同步提示與互動狀態。只改動態效果時保留元件的版面。"""
        popup_filter = self._app.findChild(
            RoundedPopupFilter, options=Qt.FindChildOption.FindDirectChildrenOnly
        )
        if popup_filter is None:
            return
        t = self.tokens
        popup_filter.tip_tokens = dict(t)
        if motion_only and t["motion"] == "on":
            return
        if not motion_only:
            popup_filter.spin_margin = int(t["space.3"])
            popup_filter.spin_alert_margin = int(t["stepper.alert-pad"])
            popup_filter.row_style.radius = float(t["radius.md"])
            popup_filter.row_style.fill = t["color.accent"]
            popup_filter.row_style.text = t["color.on-accent"]
            popup_filter.row_style.line = t["color.border"]
            popup_filter.row_style.muted = t["color.text-muted"]
            popup_filter.row_style.focus = t["color.focus-ring"]
        for widget in self._app.allWidgets():
            if t["motion"] != "on" and (
                hasattr(widget, "_qcs_feedback") or hasattr(widget, "_qcs_cue")
            ):
                reset_interaction(widget)
            if motion_only:
                continue
            if isinstance(widget, QAbstractSpinBox):
                popup_filter.apply_spin_margin(widget)
            elif isinstance(widget, QTableView):
                install_rounded_rows(widget, popup_filter.row_style)  # 已經建好的表格也套用
                if isinstance(widget, DataTable):
                    widget.restyle(t)
                widget.viewport().update()

    def _on_setting_changed(self, keys: tuple[str, ...]) -> None:
        if any(key.startswith("appearance.") or key == SETTING_ENABLED for key in keys):
            self.apply()

    def shutdown(self) -> None:
        """停止監看資料夾，之後不再套用任何東西。主視窗銷毀時呼叫，免得計時器在介面都沒了之後才觸發。"""
        if self._closed:
            return
        self._closed = True
        QObject.disconnect(self._scheme_connection)
        popup_filter = self._app.findChild(
            RoundedPopupFilter, options=Qt.FindChildOption.FindDirectChildrenOnly
        )
        if popup_filter is not None and popup_filter.interaction_ctx is self._ctx:
            popup_filter.interaction_ctx = None
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None

    def _on_system_scheme_changed(self, scheme: Qt.ColorScheme) -> None:
        mode = system_mode(scheme)
        ctx = self._ctx
        if self._closed or mode is None or mode == ctx.services["system_theme_mode"]:
            return
        previous = effective_theme_id(ctx)
        ctx.services["system_theme_mode"] = mode
        if effective_theme_id(ctx) != previous:
            self.apply()
        self.system_scheme_changed.emit()

    # ── 樣式片段 ───────────────────────────────────────
    @property
    def snippets_dir(self) -> Path:
        return self._ctx.paths.snippets_dir

    def _rescan_snippets(self) -> None:
        enabled = self._ctx.settings.get(SETTING_ENABLED)
        self.snippets = scan_snippets(self.snippets_dir, enabled)
        for snippet in self.snippets:
            for key, value in snippet.tokens.items():
                if key == "color.phase0" and value == "":
                    continue
                if is_color_token(key) and not _valid_snippet_color(value):
                    snippet.error = lmsg("app.style.themes.color", key=key)
                    break

    def set_snippet_enabled(self, name: str, enabled: bool) -> None:
        names = [n for n in self._ctx.settings.get(SETTING_ENABLED) if n != name]
        if enabled:
            names.append(name)
        self._ctx.settings.set(SETTING_ENABLED, names)

    def disable_all_snippets(self) -> None:
        """「停用全部」：壞片段把介面弄得不能用時的救援按鈕。"""
        self._ctx.settings.set(SETTING_ENABLED, [])

    def create_snippet(self, raw_name: str, kind: Kind) -> Path:
        """建立帶範例的新片段並開啟它。名稱不合法時丟 SnippetError（白話訊息）。"""
        path = create_snippet(self.snippets_dir, raw_name, kind)
        self.set_snippet_enabled(
            path.name, True
        )  # 設定一變就會重新套用（範例全是註解，不會改變外觀）
        return path

    def _apply_snippets(self, tokens: Tokens) -> str:
        """逐一驗證並接起所有會套用的 QSS 片段；壞的只略過它自己。回傳要接在基底後面的樣式表。"""
        parts: list[str] = []
        known: set[str] | None = None
        for snippet in self.snippets:
            snippet.applied = False
            snippet.warnings = []
            if self.safe_mode or not snippet.enabled or snippet.error:
                continue
            if snippet.kind == "tokens":
                snippet.applied = True
                if known is None:  # 沒有任何權杖覆寫時的權杖名稱＝「認得的名稱」
                    known = set(tokens_from_settings(self._ctx))
                # 打錯名稱不會報錯、也不會有效果，所以特別提醒（外掛可能新增權杖，所以只是提醒，不擋下）
                snippet.warnings = [
                    lmsg("gui.theme.engine.01", key=key)
                    for key in snippet.tokens
                    if key not in known
                ]
                continue
            try:
                rendered = render_snippet_qss(snippet.text, tokens)
            except SnippetError as exc:
                snippet.error = str(exc)
                continue
            checked = check_qss(rendered)
            if checked.error:
                snippet.error = checked.error
                continue
            snippet.warnings = checked.warnings
            snippet.applied = True
            parts.append(f"\n/* 樣式片段：{snippet.name} */\n{rendered}\n")
        return "".join(parts)

    def _verify_final_stylesheet(self, base_css: str) -> None:
        """驗證「最後真正要套用的」整份樣式表，並依結果更新片段的狀態。

        每個片段單獨驗證過了，但基底樣式表（例如權杖裡的圖示路徑含了特殊字元）和接起來的整份沒有人驗證，
        Qt 遇到壞掉的樣式表只印一行警告、然後靜默丟掉「壞處之後」的規則，片段管理卻還顯示「已套用」。
        這裡用 Qt 的警告判斷，壞了就如實標成沒有套用。"""
        self.stylesheet_error = ""
        check = check_qss(self.stylesheet)
        if not check.error:
            return
        base_ok = not check_qss(base_css).error
        self.stylesheet_error = check.error
        log.error(
            "樣式表解析失敗（%s）：%s",
            "片段接起來之後" if base_ok else "基底樣式表本身",
            check.error,
        )
        # 整份壞了：只保留基底（基底本身是好的才會有效），所有套用中的片段都要改成「沒有套用」
        self.stylesheet = base_css
        for snippet in self.snippets:
            if snippet.applied:
                snippet.applied = False
                snippet.error = lmsg("gui.theme.engine.02")

    def _report_snippet_problems(self) -> None:
        problems = {
            s.name: s.error for s in self.snippets if s.enabled and s.error and not self.safe_mode
        }
        for name, message in problems.items():
            if self._reported.get(name) != message:
                log.warning("樣式片段 %s 已略過：%s", name, message)
                self.snippet_problem.emit(name, message)
        self._reported = problems  # 修好的就從清單拿掉，之後再壞還會再提醒

    # ── 主題清單 ───────────────────────────────────────
    def reload_themes(self) -> None:
        """重新讀取使用者主題資料夾（themes\\*.json）。壞掉的檔案跳過，不影響其他主題。"""
        self.user_themes, self.warnings = load_user_themes(self._ctx.paths.themes_dir)
        self._ctx.services["user_themes"] = self.user_themes  # 純 app 層的命令（切換主題）要用

    def themes(self) -> dict[str, ThemeSpec]:
        """內建主題在前、使用者主題在後。"""
        return {**BUILTIN_THEMES, **self.user_themes}

    def theme_title(self, spec: ThemeSpec) -> str:
        return self._ctx.tr(spec.title_key) if spec.title_key else spec.title

    def import_theme(self, source: Path) -> ThemeSpec:
        """匯入一個主題檔（驗證後複製進 themes 資料夾）。不合法時丟 ThemeError（白話訊息）。"""
        spec = import_theme(source, self._ctx.paths.themes_dir)
        self.reload_themes()
        return self.user_themes.get(spec.id, spec)

    def preview_tokens(self, spec: ThemeSpec) -> Tokens:
        """某個主題在目前的強調色、圓角等設定下的權杖，給外觀視窗畫預覽用。"""
        return tokens_from_settings(self._ctx, spec)

    def apply(self) -> Tokens:
        if self._closed:
            return self.tokens
        _spec, missing = current_theme(self._ctx)
        if missing:
            log.warning(missing)
            if missing not in self.warnings:
                self.warnings.append(missing)
        self._rescan_snippets()  # 每次套用都重讀（片段檔很小），狀態永遠是最新的
        snippet_tokens = {} if self.safe_mode else merged_token_overrides(self.snippets)
        tokens = tokens_from_settings(self._ctx, None, snippet_tokens)
        if tokens.get("font.ui.prefer"):
            tokens["font.sans"] = first_installed(tokens["font.ui.prefer"]) or tokens["font.ui"]
        tokens["font.figures"] = figures_font(
            tokens["font.sans"], ["Segoe UI", tokens["font.ui"], *UI_FONTS]
        )
        if tokens.get("font.display.prefer"):  # 主題想用襯線標題字（有裝才用）
            tokens["font.display"] = (
                first_installed(tokens["font.display.prefer"]) or tokens["font.ui"]
            )
        tokens["font.headline"] = tokens["font.display"]
        if tokens.get("font.headline.prefer"):  # 大標題用 Display 版（字形為大字級調整過）
            tokens["font.headline"] = (
                first_installed(tokens["font.headline.prefer"]) or tokens["font.display"]
            )
        # 使用者自選的等寬字型優先於主題。
        if tokens.get("font.mono.prefer") and not self._ctx.settings.get("appearance.font_mono"):
            tokens["font.mono"] = first_installed(tokens["font.mono.prefer"]) or tokens["font.mono"]
        self.tokens = tokens
        base_css = render_qss(self._template, tokens)
        self.stylesheet = base_css + self._apply_snippets(tokens)
        self._verify_final_stylesheet(base_css)

        # 樣式表與權杖都和上一次一樣，就不用重畫整個介面：Qt 即使收到完全相同的樣式表，
        # 也會把所有元件重新套用一遍（約 0.4 秒）。例如資料夾多了一個還沒開啟的片段、
        # 存了一個沒開啟的片段，介面其實完全不用動，只要更新片段清單的狀態
        if (self.stylesheet, tokens) == self._applied:
            self._report_snippet_problems()
            self.snippets_changed.emit()
            return tokens
        # 重套相同的 QSS 會讓分頁在下一次排版前暫時變寬，拖曳時鄰頁就會跳動。
        # 自訂片段也能引用動態權杖，須確認渲染結果確實沒變。
        if self._applied and self._applied[0] == self.stylesheet == self._app.styleSheet():
            previous = self._applied[1]
            if previous.keys() == tokens.keys() and all(
                key in ("motion", "motion.fast", "motion.normal") or previous[key] == value
                for key, value in tokens.items()
            ):
                self._refresh_widgets(motion_only=True)
                return self._publish(tokens)
        self._applied = None  # 失敗時仍要能重試，等全部套用成功再寫入快取。

        # 整個介面換樣式：舊畫面淡出，深淺色之間不會亮度驟變（動態設定為「關」時直接換）
        windows = [w for w in self._app.topLevelWidgets() if isinstance(w, QMainWindow)]
        with contextlib.ExitStack() as fade:
            for window in windows:
                fade.enter_context(crossfade(window, self._ctx, response=0.20))
            # 先取完過場快照，再暫停重繪。離開時只恢復本次停用的視窗，
            # 外層工作區切換若已暫停更新，仍交由它決定何時恢復。
            replacing = bool(self._app.styleSheet()) and any(w.isVisible() for w in windows)
            if replacing:
                for window in windows:
                    if window.isVisible() and window.updatesEnabled():
                        window.setUpdatesEnabled(False)
                        fade.callback(window.setUpdatesEnabled, True)
            font = QFont()
            families = [tokens["font.cjk"], tokens["font.ui"], *UI_FONTS, *SYMBOL_FONTS]
            prefer = (
                first_installed(tokens["font.ui.prefer"]) if tokens.get("font.ui.prefer") else None
            )
            if prefer:  # 主題想用的品牌字型（有裝才用）排在最前面；中文字會落到後面的字型
                families.insert(0, prefer)
            elif not tokens.get("font.cjk.prefer"):
                # 沒有品牌偏好的自訂主題：中文只當後備，不能蓋掉手選的拉丁字型。
                families[0], families[1] = families[1], families[0]
            font.setFamilies(families)
            # 字距（像素）：Studio 的內文字距是收緊的。0 也要明確設定：QApplication.setFont 只覆蓋「有設定」
            # 的屬性，沒設的會留著上一個主題的值（Studio 換成 Emerald 後字距還是收緊的）
            tracking = float(tokens.get("font.tracking") or 0.0)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, tracking)
            font.setPixelSize(int(tokens["font.size.base"]))
            # 文字清晰度：完整字型微調（hinting）＋反鋸齒，比預設的 Windows 渲染銳利，
            # 小字（12–14 px）的中文筆畫比較不會糊
            font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
            font.setStyleStrategy(
                QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.PreferQuality
            )
            self._app.setFont(font)
            self._app.setPalette(build_palette(tokens))
            with app_events_paused(self._app):
                if replacing:
                    # 先卸下舊的再套新的：Qt 原地替換時，每個元件會隨著每一層父元件各重套一次，要將近兩秒。
                    with popup_delegates_kept(self._app):
                        self._app.setStyleSheet("")
                        # 換字型和配色的通知是投遞到各視窗的，平常要等下一輪事件迴圈。等新樣式套上才送達
                        # 的話，Qt 會把整個介面再重套一輪，還會弄丟「套樣式前的字型」，下次換主題就有元件
                        # 停在舊字型
                        for kind in _RESTYLE_NOTICES:
                            QCoreApplication.sendPostedEvents(None, kind)
                self._app.setStyleSheet(self.stylesheet)
            self._refresh_widgets()
            # 片段熱更新也會改變列高；選單開著時不會再收到 Show。
            for popup in self._app.topLevelWidgets():
                if popup.isVisible() and popup.inherits("QComboBoxPrivateContainer"):
                    position_choice(popup, self._ctx)
                    break
        return self._publish(tokens)

    def _publish(self, tokens: Tokens) -> Tokens:
        self._applied = (self.stylesheet, dict(tokens))
        self.changed.emit(dict[str, Any](tokens))
        self._report_snippet_problems()
        self.snippets_changed.emit()
        return tokens
