"""外觀設定：主題、強調色、字型、圓角、密度、動態效果、介面縮放、閘的顏色。

每一項都直接寫進設定（appearance.*），主題引擎一收到變更就即時重畫整個介面，
所以這裡沒有「套用」按鈕。介面縮放例外：Qt 只能在啟動時決定，所以標明「重新啟動後生效」。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF, QRegularExpression, Qt, QUrl
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFontDatabase,
    QLinearGradient,
    QPainter,
    QPalette,
    QPen,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from qcs.app.builtin import DEFAULT_ACCENT
from qcs.app.context import AppContext
from qcs.app.style.themes import ThemeError, ThemeSpec
from qcs.app.style.tokens import GATE_HUES
from qcs.core.messages import lmsg
from qcs.gui.metrics import (
    APPEARANCE_GATE_LABEL_MIN_WIDTH,
    APPEARANCE_HEX_WIDTH,
    APPEARANCE_LABEL_MIN_WIDTH,
    APPEARANCE_RADIUS_LABEL_MIN_WIDTH,
    THEME_CARD_SIZE,
    space,
)
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets.apple_slider import AppleSlider
from qcs.gui.widgets.cards import Card
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.hue_orbit import HueOrbit

# 建議色：量子紫（預設）加七個色相均勻分布的顏色。實際用的配色由它自動算出，並保證文字夠清楚
ACCENT_SUGGESTIONS = (
    DEFAULT_ACCENT,
    "#5b8def",
    "#2ec4b6",
    "#4cc38a",
    "#e0b43a",
    "#f08a4b",
    "#e5534b",
    "#e86aa6",
)
SCALE_CHOICES = (75, 100, 125, 150, 175, 200)
APPEARANCE_PREFIX = "appearance."


def _hex_validator() -> QRegularExpressionValidator:
    return QRegularExpressionValidator(QRegularExpression(r"#?[0-9a-fA-F]{0,6}"))


class ThemeCard(QAbstractButton):
    """主題的預覽卡片：用那個主題自己的權杖畫出底色、卡片、文字與強調色。"""

    def __init__(self, spec: ThemeSpec, title: str, description: str) -> None:
        super().__init__()
        self.spec = spec
        self.title = title
        self.tokens: dict[str, Any] = {}
        self.setCheckable(True)
        self.setFixedSize(*THEME_CARD_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName(f"ThemeCard_{spec.id}")
        self.setToolTip(description)
        self.setAccessibleName(title)
        self.setAccessibleDescription(description)

    def set_tokens(self, tokens: dict[str, Any]) -> None:
        self.tokens = tokens
        self.update()

    def paintEvent(self, _event) -> None:
        t = self.tokens
        if not t:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        gradient = QLinearGradient(frame.topLeft(), frame.bottomRight())
        gradient.setColorAt(0.0, QColor(t["color.bg-top"]))
        gradient.setColorAt(1.0, QColor(t["color.bg-bottom"]))
        # 預覽底色可能和視窗背景一樣（例如黑底的主題放在深色視窗裡），所以加一圈細邊框
        p.setPen(QPen(QColor(t["color.border-strong"]), 1))
        p.setBrush(gradient)
        p.drawRoundedRect(frame, 12, 12)

        card = frame.adjusted(10, 10, -10, -32)
        p.setPen(QPen(QColor(t["color.border-strong"]), 1))
        p.setBrush(QColor(t["color.card"]))
        p.drawRoundedRect(card, 8, 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t["color.text"]))
        p.drawRoundedRect(QRectF(card.left() + 10, card.top() + 10, 56, 6), 3, 3)
        p.setBrush(QColor(t["color.text-muted"]))
        p.drawRoundedRect(QRectF(card.left() + 10, card.top() + 24, 38, 5), 2.5, 2.5)
        p.setBrush(QColor(t["color.accent"]))
        p.drawRoundedRect(QRectF(card.right() - 40, card.bottom() - 20, 30, 12), 6, 6)
        # 閘的小方塊：讓人看出這個主題的閘顏色
        for i, name in enumerate(("pauli", "clifford", "phase")):
            p.setBrush(QColor(t[f"gate.{name}"]))
            p.drawRoundedRect(QRectF(card.left() + 10 + i * 14, card.bottom() - 20, 10, 10), 3, 3)

        p.setPen(QColor(t["color.text"]))
        p.drawText(
            frame.adjusted(12, 0, -12, -7),
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
            self.title,
        )

        # 選取框：用目前介面的強調色，才在每個主題的預覽上都看得到
        ring = self.palette().color(QPalette.ColorRole.Highlight)
        if self.isChecked():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(ring, 3))
            p.drawRoundedRect(frame.adjusted(-1, -1, 1, 1), 13, 13)
        elif self.underMouse() or self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(ring, 1.5))
            p.drawRoundedRect(frame, 12, 12)


class ColorSwatch(QAbstractButton):
    """一個色塊按鈕。選取時外面套一圈強調色。"""

    def __init__(self, color: str, size: int = 28) -> None:
        super().__init__()
        self.color = color
        self.setCheckable(True)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(color)

    def set_color(self, color: str) -> None:
        self.color = color
        self.setToolTip(color)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        p.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid), 1))
        p.setBrush(QColor(self.color))
        p.drawRoundedRect(r, 7, 7)
        if self.isChecked():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(self.palette().color(QPalette.ColorRole.Highlight), 2.5))
            p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 9, 9)


class AppearanceDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.engine = ctx.services["theme"]
        self.setObjectName("AppearanceDialog")
        self.setWindowTitle(ctx.tr("appearance.title"))
        self.resize(640, 760)
        self._syncing = False  # 設定→控制項同步時，不要再回頭寫設定
        self._scale_at_launch = int(ctx.services.get("ui_scale_at_launch", 100))

        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setObjectName("AppearanceScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, space(self.ctx, 2), 0)
        self.body.setSpacing(space(self.ctx, 3))
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self._build_theme_section()
        self._build_color_section()
        self._build_type_section()
        self._build_shape_section()
        self._build_gate_section()
        self.body.addStretch(1)

        bottom = QHBoxLayout()
        self.message = QLabel(ctx.tr("appearance.hint"))
        self.message.setObjectName("AppearanceMessage")
        self.message.setProperty("qcsRole", "muted")
        self.message.setWordWrap(True)
        self.reset_all_button = QPushButton(ctx.tr("appearance.reset_all"))
        self.reset_all_button.setObjectName("AppearanceResetAll")
        self.reset_all_button.clicked.connect(lambda _c=False: self.reset_all())
        bottom.addWidget(self.message, 1)
        bottom.addWidget(self.reset_all_button)
        outer.addLayout(bottom)

        ctx.settings.changed.connect(self._on_setting_changed)
        self.sync()

    @staticmethod
    def installed_families() -> tuple[list[str], list[str]]:
        """（全部字型，等寬字型）。獨立成一個函式，測試才能在沒有字型的離屏環境換成假清單。"""
        families = QFontDatabase.families()
        return families, [f for f in families if QFontDatabase.isFixedPitch(f)]

    # ── 版面小工具 ─────────────────────────────────────
    def _section(self, title_key: str) -> tuple[Card, QVBoxLayout]:
        card = Card(object_name=f"AppearanceSection_{title_key.rsplit('.', 1)[-1]}")
        layout = QVBoxLayout()
        layout.setContentsMargins(
            space(self.ctx, 4), space(self.ctx, 3.5), space(self.ctx, 4), space(self.ctx, 3.5)
        )
        layout.setSpacing(space(self.ctx, 2.5))
        card.body.addLayout(layout)
        heading = QLabel(self.ctx.tr(title_key))
        heading.setProperty("qcsRole", "heading")
        layout.addWidget(heading)
        self.body.addWidget(card)
        return card, layout

    def _row(self, label_key: str, widget: QWidget, *, stretch: bool = False) -> QHBoxLayout:
        row = QHBoxLayout()
        label = QLabel(self.ctx.tr(label_key))
        label.setMinimumWidth(APPEARANCE_LABEL_MIN_WIDTH)
        row.addWidget(label)
        row.addWidget(widget, 1 if stretch else 0)
        if not stretch:
            row.addStretch(1)
        return row

    # ── 主題 ───────────────────────────────────────────
    def _build_theme_section(self) -> None:
        _card, layout = self._section("appearance.section.theme")
        self.theme_grid = QGridLayout()
        self.theme_grid.setSpacing(space(self.ctx, 2.5))
        layout.addLayout(self.theme_grid)
        self.theme_cards: dict[str, ThemeCard] = {}
        buttons = QHBoxLayout()
        self.import_button = QPushButton(self.ctx.tr("appearance.import_theme"))
        self.import_button.setObjectName("AppearanceImportTheme")
        self.import_button.clicked.connect(lambda _c=False: self.import_theme())
        self.open_themes_button = QPushButton(self.ctx.tr("appearance.open_themes"))
        self.open_themes_button.setObjectName("AppearanceOpenThemes")
        self.open_themes_button.clicked.connect(lambda _c=False: self.open_themes_folder())
        buttons.addWidget(self.import_button)
        buttons.addWidget(self.open_themes_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.rebuild_theme_cards()

    def rebuild_theme_cards(self) -> None:
        for card in self.theme_cards.values():
            self.theme_grid.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self.theme_cards = {}
        for i, (theme_id, spec) in enumerate(self.engine.themes().items()):
            card = ThemeCard(spec, self.engine.theme_title(spec), self._theme_description(spec))
            card.clicked.connect(lambda _c=False, tid=theme_id: self._pick_theme(tid))
            self.theme_cards[theme_id] = card
            self.theme_grid.addWidget(card, i // 3, i % 3)
        self.refresh_theme_cards()

    def _theme_description(self, spec: ThemeSpec) -> str:
        if spec.builtin:
            return self.ctx.tr(f"{spec.title_key}.desc")
        return self.ctx.tr("theme.user.desc", base=self.ctx.tr(f"theme.{spec.mode}"))

    def refresh_theme_cards(self) -> None:
        current = self.ctx.settings.get("appearance.theme")
        for theme_id, card in self.theme_cards.items():
            card.set_tokens(self.engine.preview_tokens(card.spec))
            card.setChecked(theme_id == current)

    def _pick_theme(self, theme_id: str) -> None:
        self.ctx.settings.set("appearance.theme", theme_id)
        # 點到「已經選取」的卡片時設定沒有變、不會發出訊號，但可勾選的按鈕自己會被取消勾選。
        # 所以一律依設定重新同步，畫面才不會和設定不一致
        self.sync()

    def import_theme(self, path: str | None = None) -> None:
        """匯入主題檔。path 為 None 時跳出選檔視窗（測試直接傳路徑）。"""
        if path is None:
            path, _filter = QFileDialog.getOpenFileName(
                self,
                self.ctx.tr("appearance.import.title"),
                "",
                self.ctx.tr("appearance.import.filter"),
            )
        if not path:
            return
        try:
            spec = self.engine.import_theme(Path(path))
        except ThemeError as exc:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle(self.ctx.tr("appearance.import.failed"))
            box.setText(self.ctx.tr("appearance.import.failed"))
            box.setInformativeText(str(exc))
            box.open()
            self.message.setText(
                lmsg(
                    "gui.dialogs.appearance_dialog.01",
                    v=self.ctx.tr("appearance.import.failed"),
                    exc=exc,
                )
            )
            return
        self.rebuild_theme_cards()
        self.ctx.settings.set("appearance.theme", spec.id)
        self.message.setText(self.ctx.tr("appearance.import.done", name=spec.title or spec.id))

    def open_themes_folder(self) -> None:
        folder = self.ctx.paths.themes_dir
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ── 顏色 ───────────────────────────────────────────
    def _build_color_section(self) -> None:
        _card, layout = self._section("appearance.section.color")
        swatches = QHBoxLayout()
        swatches.setSpacing(space(self.ctx, 2))
        self.accent_swatches: dict[str, ColorSwatch] = {}
        for color in ACCENT_SUGGESTIONS:
            swatch = ColorSwatch(color)
            swatch.setObjectName(f"AccentSwatch_{color[1:]}")
            swatch.clicked.connect(lambda _c=False, c=color: self._set_accent(c))
            self.accent_swatches[color] = swatch
            swatches.addWidget(swatch)
        swatches.addStretch(1)
        layout.addLayout(swatches)

        # 色相軌道：拖圓點繞一圈看遍所有色相（只換色相，飽和度與明度沿用目前的強調色）。
        # 拖動中只預覽，放開才寫入（換強調色會重新套用整個介面的樣式，不能每個像素做一次）
        orbit_row = QHBoxLayout()
        self.accent_orbit = HueOrbit(self.ctx.settings.get("appearance.accent"), self.ctx)
        self.accent_orbit.setObjectName("AppearanceHueOrbit")
        self.accent_orbit.setToolTip(self.ctx.tr("appearance.accent.orbit.tip"))
        self.accent_orbit.previewed.connect(self._orbit_preview)
        self.accent_orbit.committed.connect(self._set_accent)
        orbit_row.addWidget(self.accent_orbit)
        orbit_note = QLabel(self.ctx.tr("appearance.accent.orbit"))
        orbit_note.setProperty("qcsRole", "muted")
        orbit_note.setWordWrap(True)
        orbit_row.addWidget(orbit_note, 1)
        layout.addLayout(orbit_row)

        row = QHBoxLayout()
        self.accent_hex = QLineEdit()
        self.accent_hex.setObjectName("AppearanceAccentHex")
        self.accent_hex.setMaxLength(7)
        self.accent_hex.setValidator(_hex_validator())
        self.accent_hex.setFixedWidth(APPEARANCE_HEX_WIDTH)
        self.accent_hex.editingFinished.connect(self._accent_hex_edited)
        self.accent_pick = QPushButton(self.ctx.tr("appearance.accent.pick"))
        self.accent_pick.setObjectName("AppearanceAccentPick")
        self.accent_pick.clicked.connect(lambda _c=False: self._pick_accent_dialog())
        row.addWidget(QLabel(self.ctx.tr("appearance.accent.hex")))
        row.addWidget(self.accent_hex)
        row.addWidget(self.accent_pick)
        row.addStretch(1)
        layout.addLayout(row)
        self.accent_note = QLabel("")
        self.accent_note.setObjectName("AppearanceAccentNote")
        self.accent_note.setProperty("qcsRole", "muted")
        layout.addWidget(self.accent_note)

    def _orbit_preview(self, color: str) -> None:
        """拖動色相軌道中：只更新色碼欄，放開才真的套用。"""
        if not self.accent_hex.hasFocus():
            self.accent_hex.setText(color.lower())

    def _set_accent(self, color: str) -> None:
        self.ctx.settings.set("appearance.accent", color.lower())
        self.sync()  # 同上：點到已選取的色塊不會觸發設定變更，要自己同步勾選狀態

    def _accent_hex_edited(self) -> None:
        if self._syncing:
            return
        text = self.accent_hex.text().strip()
        text = text if text.startswith("#") else f"#{text}"
        if len(text) == 7:
            self.accent_note.setText("")
            self._set_accent(text)
        else:
            self.accent_note.setText(self.ctx.tr("appearance.accent.invalid"))

    def _pick_accent_dialog(self) -> None:
        chosen = QColorDialog.getColor(
            QColor(self.ctx.settings.get("appearance.accent")),
            self,
            self.ctx.tr("appearance.accent.pick"),
        )
        if chosen.isValid():
            self._set_accent(chosen.name())

    # ── 字型與大小 ─────────────────────────────────────
    def _build_type_section(self) -> None:
        _card, layout = self._section("appearance.section.type")
        families, fixed = self.installed_families()
        self.font_ui = self._font_combo("AppearanceFontUi", families, "appearance.font_ui")
        self.font_mono = self._font_combo("AppearanceFontMono", fixed, "appearance.font_mono")
        layout.addLayout(self._row("appearance.font.ui", self.font_ui, stretch=True))
        layout.addLayout(self._row("appearance.font.mono", self.font_mono, stretch=True))
        self.font_size = QSpinBox()
        self.font_size.setObjectName("AppearanceFontSize")
        self.font_size.setRange(11, 20)
        self.font_size.setSuffix(" px")
        self.font_size.valueChanged.connect(
            lambda v: None if self._syncing else self.ctx.settings.set("appearance.font_size", v)
        )
        layout.addLayout(self._row("appearance.font.size", self.font_size))

    def _font_combo(self, name: str, families: list[str], key: str) -> QComboBox:
        combo = QComboBox()
        combo.setObjectName(name)
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        combo.addItem(self.ctx.tr("appearance.font.auto"), "")
        for family in families:
            combo.addItem(family, family)
        combo.currentIndexChanged.connect(
            lambda _i, c=combo, k=key: None if self._syncing else self._set_font(k, c.currentData())
        )
        return combo

    def _set_font(self, key: str, family: str) -> None:
        if family:
            self.ctx.settings.set(key, family)
        else:
            self.ctx.settings.reset(key)

    # ── 形狀、密度、動態、縮放 ─────────────────────────
    def _build_shape_section(self) -> None:
        _card, layout = self._section("appearance.section.shape")
        self.radius = AppleSlider(self.ctx)
        self.radius.setObjectName("AppearanceRadius")
        self.radius.setRange(0, 24)
        self.radius_label = QLabel("")
        self.radius_label.setMinimumWidth(APPEARANCE_RADIUS_LABEL_MIN_WIDTH)
        self.radius.valueChanged.connect(self._radius_changed)
        radius_row = self._row("appearance.radius", self.radius, stretch=True)
        radius_row.addWidget(self.radius_label)
        layout.addLayout(radius_row)

        self.density = SegmentedControl(
            [
                (k, self.ctx.tr(f"appearance.density.{k}"))
                for k in ("compact", "standard", "comfortable")
            ]
        )
        self.density.setObjectName("AppearanceDensity")
        self.density.changed.connect(
            lambda v: None if self._syncing else self.ctx.settings.set("appearance.density", v)
        )
        layout.addLayout(self._row("appearance.density", self.density))

        self.motion = SegmentedControl(
            [(k, self.ctx.tr(f"appearance.motion.{k}")) for k in ("on", "reduced", "off")]
        )
        self.motion.setObjectName("AppearanceMotion")
        self.motion.changed.connect(
            lambda v: None if self._syncing else self.ctx.settings.set("appearance.motion", v)
        )
        layout.addLayout(self._row("appearance.motion", self.motion))

        self.phase_colors = SegmentedControl(
            [(k, self.ctx.tr(f"appearance.phase_colors.{k}")) for k in ("theme", "fixed")]
        )
        self.phase_colors.setObjectName("AppearancePhaseColors")
        self.phase_colors.setToolTip(self.ctx.tr("setting.appearance.phase_colors.desc"))
        self.phase_colors.changed.connect(
            lambda v: None if self._syncing else self.ctx.settings.set("appearance.phase_colors", v)
        )
        layout.addLayout(self._row("appearance.phase_colors", self.phase_colors))

        self.scale = QComboBox()
        self.scale.setObjectName("AppearanceScale")
        for value in SCALE_CHOICES:
            self.scale.addItem(f"{value}%", value)
        self.scale.currentIndexChanged.connect(self._scale_changed)
        self.scale_note = QLabel(self.ctx.tr("appearance.scale.restart"))
        self.scale_note.setObjectName("AppearanceScaleNote")
        self.scale_note.setProperty("qcsRole", "muted")
        scale_row = self._row("appearance.scale", self.scale)
        scale_row.addWidget(self.scale_note)
        layout.addLayout(scale_row)

    def _radius_changed(self, value: int) -> None:
        self.radius_label.setText(f"{value} px")
        if not self._syncing:
            self.ctx.settings.set("appearance.radius", value)

    def _scale_changed(self, _index: int) -> None:
        if self._syncing:
            return
        value = int(self.scale.currentData())
        self.ctx.settings.set("appearance.scale", value)

    # ── 閘的顏色 ───────────────────────────────────────
    def _build_gate_section(self) -> None:
        _card, layout = self._section("appearance.section.gates")
        self.gate_swatches: dict[str, ColorSwatch] = {}
        self.gate_resets: dict[str, QPushButton] = {}
        for category in GATE_HUES:
            row = QHBoxLayout()
            label = QLabel(self.ctx.tr(f"setting.appearance.gate.{category}"))
            label.setMinimumWidth(APPEARANCE_GATE_LABEL_MIN_WIDTH)
            swatch = ColorSwatch("#000000", 30)
            swatch.setObjectName(f"GateSwatch_{category}")
            swatch.setCheckable(False)
            swatch.clicked.connect(lambda _c=False, c=category: self._pick_gate_color(c))
            reset = QPushButton(self.ctx.tr("appearance.gate.auto"))
            reset.setObjectName(f"GateReset_{category}")
            reset.clicked.connect(lambda _c=False, c=category: self._reset_gate(c))
            row.addWidget(label)
            row.addWidget(swatch)
            row.addWidget(reset)
            row.addStretch(1)
            layout.addLayout(row)
            self.gate_swatches[category] = swatch
            self.gate_resets[category] = reset

    def _pick_gate_color(self, category: str) -> None:
        current = self.engine.tokens.get(f"gate.{category}", "#808080")
        chosen = QColorDialog.getColor(
            QColor(current),
            self,
            self.ctx.tr(
                "appearance.gate.pick", name=self.ctx.tr(f"setting.appearance.gate.{category}")
            ),
        )
        if chosen.isValid():
            self.set_gate_color(category, chosen.name())

    def set_gate_color(self, category: str, color: str) -> None:
        self.ctx.settings.set(f"appearance.gate.{category}", color.lower())

    def _reset_gate(self, category: str) -> None:
        self.ctx.settings.reset(f"appearance.gate.{category}")

    # ── 設定 ↔ 控制項 ──────────────────────────────────
    def _on_setting_changed(self, key: str) -> None:
        if key.startswith(APPEARANCE_PREFIX):
            self.sync()

    def sync(self) -> None:
        """把目前的設定畫到每個控制項上（不會回頭寫設定）。"""
        s = self.ctx.settings
        self._syncing = True
        try:
            self.refresh_theme_cards()
            accent = s.get("appearance.accent").lower()
            for color, swatch in self.accent_swatches.items():
                swatch.setChecked(color.lower() == accent)
            if not self.accent_hex.hasFocus():
                self.accent_hex.setText(accent)
            if not self.accent_orbit._dragging:
                self.accent_orbit.set_color(accent)
            self._select_font(self.font_ui, s.get("appearance.font_ui"))
            self._select_font(self.font_mono, s.get("appearance.font_mono"))
            self.font_size.setValue(s.get("appearance.font_size"))
            self.radius.setValue(s.get("appearance.radius"))
            self.radius_label.setText(f"{s.get('appearance.radius')} px")
            self.density.set_value(s.get("appearance.density"))
            self.motion.set_value(s.get("appearance.motion"))
            self.phase_colors.set_value(s.get("appearance.phase_colors"))
            self._select_scale(s.get("appearance.scale"))
            for category, swatch in self.gate_swatches.items():
                swatch.set_color(self.engine.tokens.get(f"gate.{category}", "#808080"))
                self.gate_resets[category].setEnabled(bool(s.get(f"appearance.gate.{category}")))
        finally:
            self._syncing = False

    def _select_font(self, combo: QComboBox, family: str) -> None:
        index = combo.findData(family)
        if index < 0:  # 設定檔裡的字型這台電腦沒有：顯示成自動，但不改設定
            index = 0
        combo.setCurrentIndex(index)

    def _select_scale(self, value: int) -> None:
        index = self.scale.findData(value)
        if index < 0:  # 設定檔裡手改的值（例如 110）：加進清單，不要被吞掉
            self.scale.addItem(f"{value}%", value)
            index = self.scale.count() - 1
        self.scale.setCurrentIndex(index)
        pending = value != self._scale_at_launch
        self.scale_note.setText(
            self.ctx.tr("appearance.scale.pending", value=value)
            if pending
            else self.ctx.tr("appearance.scale.restart")
        )

    # ── 恢復預設 ───────────────────────────────────────
    def reset_all(self, *, confirm: bool = True) -> None:
        if confirm:
            answer = QMessageBox.question(
                self,
                self.ctx.tr("appearance.reset_all"),
                self.ctx.tr("appearance.reset_all.confirm"),
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        for spec in list(self.ctx.settings.specs):
            if spec.id.startswith(APPEARANCE_PREFIX):
                self.ctx.settings.reset(spec.id)
