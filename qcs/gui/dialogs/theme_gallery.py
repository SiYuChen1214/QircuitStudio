"""主題選擇器：每個系列一張卡。只有確實提供兩種明暗的系列才有系統模式。"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QGridLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QToolTip,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.style.contrast import contrast_ratio
from qcs.app.style.themes import BASE_THEMES, ThemeSpec, theme_pair
from qcs.gui.corners import inset_radius
from qcs.gui.metrics import THEME_CARD_SIZE, THEME_PREVIEW_WIDTH, control_height, space
from qcs.gui.theme.fonts import first_installed
from qcs.gui.theme.system import resolve_pair_mode
from qcs.gui.widgets.layouts import discard_item

GROUPS = ("paired", "single", "base", "imported")
PALETTE_DETAILS = ("color.accent", "color.error", "notice.info.icon", "color.success")
SERIES = ("chart.ideal", "chart.noisy", "chart.mitigated")


class ThemeCard(QAbstractButton):
    """一個可操作的明暗選項，單一版本時點選整張卡。"""

    def __init__(self, spec: ThemeSpec, title: str, description: str, *, system: bool = False):
        super().__init__()
        self.spec, self.title, self.description = spec, title, description
        self.system = system
        self.tokens: dict[str, Any] = {}
        self.tile: ThemeTile
        self.setObjectName(("ThemeSystem_" if system else "ThemeCard_") + spec.id)
        self.setAccessibleName(title)
        self.setAccessibleDescription(description)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._keyboard_focus = False
        self.sample = QFont()

    def set_tokens(self, tokens: dict[str, Any], host: dict[str, Any]) -> None:
        self.tokens = tokens
        # 縮圖內用候選主題的標題字體，視窗其他地方仍然用統一的無襯線字體。
        family = first_installed(tokens.get("font.headline.prefer", "")) or first_installed(
            tokens.get("font.display.prefer", "")
        )
        self.sample = QFont(family or tokens.get("font.display") or tokens["font.ui"])
        self.sample.setPixelSize(min(21, max(16, int(tokens["font.size.lg"]) + 2)))
        self.sample.setWeight(QFont.Weight.DemiBold)
        # 色碼放在滑鼠與鍵盤都能查閱的說明裡，不再重複畫一排色點。
        details = [
            self.tile.ctx.tr("appearance.swatch." + key.split(".")[1])
            + " "
            + QColor(tokens[key]).name().upper()
            for key in PALETTE_DETAILS
        ]
        self._set_details(
            "\n".join(
                (
                    self.description,
                    self.tile.legend,
                    " · ".join(details[:2]),
                    " · ".join(details[2:]),
                )
            )
        )
        self.tile.host = host
        self.update()

    def _set_details(self, details: str) -> None:
        self.setAccessibleDescription(details)
        self.setToolTip(f"{self.title}\n{details}")

    def focusInEvent(self, event) -> None:
        self._keyboard_focus = event.reason() != Qt.FocusReason.MouseFocusReason
        super().focusInEvent(event)
        self.tile.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.tile.update()

    def mousePressEvent(self, event) -> None:
        self._keyboard_focus = False
        super().mousePressEvent(event)
        self.tile.update()

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self.tile.update()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        self.tile.update()

    def paintEvent(self, _event) -> None:
        if not self.tile.segmented or not self.tile.host:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        host = self.tile.host
        color = "color.text" if self.underMouse() or self.hasFocus() else "color.text-muted"
        if self.isChecked():
            color = "color.on-accent"
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(host["color.accent"]))
            p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        p.setPen(QColor(host[color]))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())
        if self.hasFocus() and self._keyboard_focus:
            p.setPen(QPen(QColor(host[color]), 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(
                rect.adjusted(2, 2, -2, -2), rect.height() / 2 - 2, rect.height() / 2 - 2
            )


class ThemeTile(QWidget):
    """一個系列：左方是樣張，右方是系列名稱及明暗選項。單一版本顯示靜態明暗標籤。"""

    def __init__(
        self, ctx: AppContext, variants: list[ThemeCard], group: str, gallery: ThemeGallery
    ):
        super().__init__(gallery)
        self.ctx, self.variants, self.group = ctx, variants, group
        self.host: dict[str, Any] = {}
        self.buttons = list(variants)
        self.system: ThemeCard | None = None
        self.family = variants[0].title
        if variants[0].spec.builtin:
            # 內建單一版本的明暗移到第二行；使用者自訂名稱則一字不改。
            suffix = ctx.tr(
                "appearance.classic", name="", mode=ctx.tr(f"theme.{variants[0].spec.mode}")
            )
            self.family = self.family.removesuffix(suffix)
        if len(variants) == 2:
            tid = variants[0].spec.id
            key = {"light": "glass", "high-contrast-light": "high_contrast"}.get(
                tid, tid.removesuffix("-light")
            )
            self.family = ctx.tr(f"theme.family.{key}")
            self.system = ThemeCard(
                variants[0].spec,
                self.family + " · " + ctx.tr("setting.appearance.follow_system"),
                "",
                system=True,
            )
            self.buttons.append(self.system)
        self.visible_buttons = self.buttons.copy()
        self.segmented = bool(self.system)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAccessibleName(self.family)
        self.preview_rect = QRectF()
        self.title_rect = QRectF()
        self.mode_rect = QRectF()
        self.legend = self.ctx.tr("appearance.legend")
        self._pressed = False
        for button in self.buttons:
            button.tile = self
            button.setParent(self)
            button.setText(
                ctx.tr("setting.appearance.follow_system")
                if button.system
                else ctx.tr(f"theme.{button.spec.mode}")
            )
            button.installEventFilter(gallery)
            button.clicked.connect(
                lambda _checked=False, b=button: gallery.picked.emit(b.spec.id, b.system)
            )

    def filter(self, mode: str) -> bool:
        self.segmented = self.system is not None and mode == "all"
        self.visible_buttons = [
            b for b in self.buttons if mode == "all" or (not b.system and b.spec.mode == mode)
        ]
        for button in self.buttons:
            button.setVisible(button in self.visible_buttons)
        self.setVisible(bool(self.visible_buttons))
        self.updateGeometry()
        self._place_buttons()
        return bool(self.visible_buttons)

    @property
    def displayed(self) -> ThemeCard:
        # 滑過或以方向鍵巡覽明暗，只換這張卡內的縮圖，不重畫整個程式。
        if self.segmented:
            for button in self.visible_buttons:
                if button.underMouse():
                    return button
            for button in self.visible_buttons:
                if button._keyboard_focus and button.hasFocus():
                    return button
        return next(
            (b for b in self.visible_buttons if b.isChecked()),
            next(
                (
                    b
                    for b in self.visible_buttons
                    if not b.system and b.spec.mode == self.host.get("mode")
                ),
                self.visible_buttons[0],
            ),
        )

    def update_system(self) -> None:
        if self.system:
            tid = resolve_pair_mode(self.ctx, *(b.spec.id for b in self.variants))
            effective = next(b for b in self.variants if b.spec.id == tid)
            self.system.spec, self.system.description = effective.spec, effective.description
            self.system.tokens, self.system.sample = effective.tokens, effective.sample
            self.system._set_details(effective.accessibleDescription())
        if self.visible_buttons:
            self.setToolTip(self.displayed.toolTip())
        self.update()

    def _title_font(self) -> QFont:
        font = self.font()
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def _mode_height(self) -> int:
        return max(control_height(self.ctx, "lg"), self.fontMetrics().height() + space(self.ctx, 2))

    def _button_pad(self) -> int:
        return space(self.ctx, 2)

    def _widths(self) -> list[int]:
        return [
            b.fontMetrics().horizontalAdvance(b.text()) + 2 * self._button_pad()
            for b in self.buttons
        ]

    def _text_left(self) -> int:
        return self._margin() + THEME_PREVIEW_WIDTH + space(self.ctx, 3)

    def _margin(self) -> int:
        return space(self.ctx, 2.5)

    def sizeHint(self) -> QSize:
        if not self.visible_buttons:
            return QSize()
        width, height = THEME_CARD_SIZE
        fm = QFontMetrics(self._title_font())
        left, margin = self._text_left(), self._margin()
        if self.variants[0].spec.builtin:
            width = max(width, left + fm.horizontalAdvance(self.family) + margin)
        if self.system is not None:
            # 明暗篩選不改欄寬，避免切換篩選時各組整排跳動。
            width = max(
                width,
                left - self._button_pad() + sum(self._widths()) + space(self.ctx, 1) + margin,
            )
        height = max(height, fm.height() + space(self.ctx, 1) + self._mode_height() + 2 * margin)
        return QSize(width, height)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_buttons()

    def _place_buttons(self) -> None:
        if not self.visible_buttons:
            return
        margin, left = self._margin(), self._text_left()
        height = self.height() - 2 * margin
        self.preview_rect = QRectF(margin, margin, THEME_PREVIEW_WIDTH, height)
        title_height = QFontMetrics(self._title_font()).height()
        h = self._mode_height()
        gap = space(self.ctx, 1)
        y = (self.height() - title_height - gap - h) // 2
        width = self.width() - left - margin
        self.title_rect = QRectF(left, y, width, title_height)
        self.mode_rect = QRectF(left, y + title_height + gap, width, h)
        if not self.segmented:
            self.visible_buttons[0].setGeometry(self.rect())
            return
        x = left - self._button_pad()
        widths = self._widths()
        gap = min(space(self.ctx, 2), max(0, (self.width() - margin - x - sum(widths)) // 2))
        for button, w in zip(self.visible_buttons, widths, strict=True):
            button.setGeometry(x, int(self.mode_rect.top()), w, h)
            x += w + gap

    def mouseMoveEvent(self, event) -> None:
        if self.visible_buttons:
            self.setToolTip(self.displayed.toolTip())
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._pressed and event.button() == Qt.MouseButton.LeftButton:
            self._pressed = False
            if self.rect().contains(event.position().toPoint()):
                self.displayed.click()
            event.accept()

    def _preview(self, p: QPainter, r: QRectF, shown: ThemeCard) -> None:
        t = shown.tokens
        gradient = QLinearGradient(r.topLeft(), r.bottomRight())
        for at, key in ((0, "color.bg-top"), (1, "color.bg-bottom")):
            bg = QColor(t[key])
            # 深色介面把亮色縮圖的白底稍微收斂，圖表、字體、狀態色及強調色仍用原色。
            if self.host["mode"] == "dark" and t["mode"] == "light":
                bg.setAlphaF(0.87)
            elif contrast_ratio(bg.name(), QColor(self.host["color.card"]).name()) < 1.08:
                # 同色底以少量明暗差保留樣張面積，不再描第二層外框。
                bg = (
                    bg.darker(107)
                    if t["mode"] == "light"
                    else QColor.fromRgbF(
                        min(1, bg.redF() + 0.10),
                        min(1, bg.greenF() + 0.10),
                        min(1, bg.blueF() + 0.10),
                    )
                )
            gradient.setColorAt(at, bg)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gradient)
        radius = min(r.height() / 2, float(t["radius.lg"]))
        p.drawRoundedRect(r, radius, radius)
        p.save()
        p.setFont(shown.sample)
        p.setPen(QColor(t["color.text"]))
        sample = QRectF(r.x() + 4, r.y() + 3, r.width() * 0.49, r.height() - 12)
        p.drawText(sample, Qt.AlignmentFlag.AlignCenter, "Aa")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["color.accent"]))
        p.drawRoundedRect(QRectF(sample.center().x() - 10, r.bottom() - 10, 20, 4), 2, 2)
        width = max(4, min(9, (r.width() * 0.45 - 11) / 3))
        for i, (key, factor) in enumerate(zip(SERIES, (0.40, 0.68, 0.51), strict=True)):
            h = r.height() * factor
            x = r.right() - 9 - (3 - i) * width - (2 - i) * 2
            p.setBrush(QColor(t[key]))
            p.drawRoundedRect(
                QRectF(x, r.bottom() - 8 - h, width, h), min(2, radius), min(2, radius)
            )
        p.restore()

    def paintEvent(self, _event) -> None:
        if not self.host or not self.visible_buttons:
            return
        shown = self.displayed
        if not shown.tokens:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = any(b.isChecked() for b in self.visible_buttons)
        panel = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        radius = min(float(self.host["radius.lg"]), panel.height() / 2)
        edge = (
            "color.focus-ring"
            if selected
            else ("color.border-strong" if self.underMouse() else "color.border")
        )
        p.setPen(QPen(QColor(self.host[edge]), 2 if selected else 1))
        p.setBrush(QColor(self.host["color.card"]))
        p.drawRoundedRect(panel, radius, radius)
        if not self.segmented and shown.hasFocus() and shown._keyboard_focus:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(self.host["color.text"]), 1, Qt.PenStyle.DashLine))
            p.drawRoundedRect(
                panel.adjusted(3, 3, -3, -3), inset_radius(radius, 3), inset_radius(radius, 3)
            )
        self._preview(p, self.preview_rect, shown)
        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        p.save()
        p.setFont(self._title_font())
        p.setPen(QColor(self.host["color.text"]))
        p.drawText(
            self.title_rect,
            align,
            p.fontMetrics().elidedText(
                self.family, Qt.TextElideMode.ElideRight, int(self.title_rect.width())
            ),
        )
        p.restore()
        if not self.segmented:
            p.setPen(QColor(self.host["color.text-muted"]))
            p.drawText(self.mode_rect, align, shown.text())
        if selected and not self.segmented:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.host["color.accent"]))
            p.translate(panel.right() - 18, self.mode_rect.center().y())
            p.drawEllipse(QRectF(-8, -8, 16, 16))
            tick = QPainterPath()
            tick.moveTo(-3.5, 0)
            tick.lineTo(-1, 2.5)
            tick.lineTo(3.5, -2.5)
            pen = QPen(QColor(self.host["color.on-accent"]), 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.strokePath(tick, pen)


class ThemeGallery(QWidget):
    """所有區段共用一個響應式網格。每個標題跨越整列，末列不足時不拉寬卡片。"""

    picked = Signal(str, bool)

    def __init__(self, ctx: AppContext, scroll: QScrollArea) -> None:
        super().__init__()
        self.ctx, self.scroll = ctx, scroll
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(space(ctx, 1.5))
        self.grid.setVerticalSpacing(space(ctx, 1))
        self.headings: dict[str, QLabel] = {}
        for key in GROUPS:
            heading = QLabel(ctx.tr(f"appearance.gallery.{key}"), self)
            heading.setProperty("qcsRole", "title")
            heading.setContentsMargins(space(ctx, 1), 0 if key == "paired" else space(ctx, 1), 0, 0)
            self.headings[key] = heading
        self.tiles: list[ThemeTile] = []
        self.groups: dict[str, list[ThemeTile]] = {}
        self.cards: list[ThemeCard] = []
        self.rows: list[list[ThemeTile]] = []
        self.columns = 0
        self._row_height = 0

    def rebuild(self, cards: dict[str, ThemeCard]) -> None:
        for tile in self.tiles:
            tile.hide()
            tile.deleteLater()
        self.tiles.clear()
        done = set()
        for tid, button in cards.items():
            if tid in done:
                continue
            pair = theme_pair(tid)
            if pair and all(key in cards for key in pair):
                variants = [cards[key] for key in pair]
                done.update(pair)
            else:
                variants = [button]
            if not button.spec.builtin:
                group = "imported"
            elif tid in BASE_THEMES:
                group = "base"
            else:
                group = "paired" if len(variants) > 1 else "single"
            self.tiles.append(ThemeTile(self.ctx, variants, group, self))

    def display(self, mode: str) -> None:
        self.groups = {}
        for key in GROUPS:
            visible = [tile for tile in self.tiles if tile.group == key and tile.filter(mode)]
            self.headings[key].setVisible(bool(visible))
            if visible:
                self.groups[key] = visible
        self.cards = [
            b for group in self.groups.values() for tile in group for b in tile.visible_buttons
        ]
        self._row_height = 0
        self.sync_selection()

    def sync_selection(self) -> None:
        self._arrange()
        if not self.cards:
            return
        selected = next((card for card in self.cards if card.isChecked()), self.cards[0])
        for card in self.cards:
            card.setFocusPolicy(
                Qt.FocusPolicy.StrongFocus if card is selected else Qt.FocusPolicy.ClickFocus
            )
        for tile in self.tiles:
            tile.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self) -> None:
        sizes = [t.sizeHint() for group in self.groups.values() for t in group]
        if not sizes:
            return
        gap = self.grid.horizontalSpacing()
        width = max(hint.width() for hint in sizes)
        height = max(hint.height() for hint in sizes)
        count = max(
            1, min(max(map(len, self.groups.values())), (self.width() + gap) // (width + gap))
        )
        if self.columns == count and self._row_height == height:
            return
        while self.grid.count():
            discard_item(self.grid, 0)
        for col in range(max(count, self.columns)):
            self.grid.setColumnStretch(col, int(col < count))
        self.columns, self._row_height = count, height
        self.rows = []
        line = 0
        for key, group in self.groups.items():
            self.grid.addWidget(self.headings[key], line, 0, 1, count)
            line += 1
            for start in range(0, len(group), count):
                row = group[start : start + count]
                self.rows.append(row)
                for col, tile in enumerate(row):
                    tile.setFixedHeight(height)
                    self.grid.addWidget(tile, line, col)
                line += 1

    def eventFilter(self, watched, event) -> bool:
        if event.type() != QEvent.Type.KeyPress or watched not in self.cards:
            return super().eventFilter(watched, event)
        key = event.key()
        if key == Qt.Key.Key_F1 and event.modifiers() == Qt.KeyboardModifier.ShiftModifier:
            QToolTip.showText(
                watched.mapToGlobal(watched.rect().bottomLeft()), watched.toolTip(), watched
            )
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            watched.click()
            return True
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            row = next(i for i, cells in enumerate(self.rows) if watched.tile in cells)
            target = row + (-1 if key == Qt.Key.Key_Up else 1)
            cells = self.rows[max(0, min(target, len(self.rows) - 1))]
            x = watched.mapTo(self, watched.rect().center()).x()
            destination = min(
                (b for tile in cells for b in tile.visible_buttons),
                key=lambda b: abs(b.mapTo(self, b.rect().center()).x() - x),
            )
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = -1 if key == Qt.Key.Key_Left else 1
            index = max(0, min(self.cards.index(watched) + step, len(self.cards) - 1))
            destination = self.cards[index]
        elif key in (Qt.Key.Key_Home, Qt.Key.Key_End):
            destination = self.cards[0 if key == Qt.Key.Key_Home else -1]
        else:
            return False
        destination.setFocus(Qt.FocusReason.OtherFocusReason)
        self.scroll.ensureWidgetVisible(destination.tile)
        return True
