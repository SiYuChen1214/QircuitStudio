"""外觀設定：主題、強調色、字型、圓角、密度、動態效果、介面縮放、閘的顏色。

所有控制項和匯入的主題都先保留在本視窗。按「確認」後統一套用；
Esc、標題列關閉鈕放棄本次所有修改。介面縮放則要到下次啟動才生效。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QRectF,
    QRegularExpression,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFontDatabase,
    QPainter,
    QPalette,
    QPen,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qcs.app.builtin import DEFAULT_ACCENT
from qcs.app.context import AppContext
from qcs.app.style.themes import (
    DEFAULT_THEME,
    ThemeError,
    ThemeSpec,
    resolve_accent,
)
from qcs.app.style.tokens import GATE_HUES
from qcs.core.messages import lmsg
from qcs.gui.dialogs.appearance_draft import AppearanceDraft
from qcs.gui.dialogs.theme_gallery import ThemeCard, ThemeGallery
from qcs.gui.metrics import (
    APPEARANCE_DIALOG_SIZE,
    APPEARANCE_GATE_LABEL_MIN_WIDTH,
    APPEARANCE_LABEL_MIN_WIDTH,
    APPEARANCE_RADIUS_LABEL_MIN_WIDTH,
    control_height,
    space,
)
from qcs.gui.motion import MotionDialog
from qcs.gui.theme.engine import follows_theme_radius, tokens_from_settings
from qcs.gui.widgets.apple_slider import DISABLED_OPACITY, AppleSlider
from qcs.gui.widgets.cards import Card
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.elided_label import ElidedLabel
from qcs.gui.widgets.flow_layout import FlowLayout
from qcs.gui.widgets.hue_orbit import HueOrbit
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.strict_spin import StrictSpinBox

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


class ColorSwatch(QAbstractButton):
    """一個色塊按鈕。選取時外面套一圈強調色。"""

    def __init__(self, color: str, size: int = 28) -> None:
        super().__init__()
        self.color = color
        self.setCheckable(True)
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(color)
        self.setAccessibleName(color)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def set_color(self, color: str) -> None:
        self.color = color
        self.setToolTip(color)
        self.setAccessibleName(color)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(DISABLED_OPACITY)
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
        self.draft = AppearanceDraft(ctx)
        self._applying = False
        self._gallery_dirty = True
        self.setObjectName("AppearanceDialog")
        self.setWindowTitle(ctx.tr("appearance.title"))
        # 讓確認鈕在小螢幕也留在可用範圍內，並保留標題列與進場動畫的空間。
        screen = self.screen().availableGeometry()
        reserve = 2 * control_height(ctx, "lg")
        width, height = APPEARANCE_DIALOG_SIZE
        self.resize(min(width, screen.width() - reserve), min(height, screen.height() - reserve))
        self._syncing = False
        self._scale_at_launch = int(ctx.services.get("ui_scale_at_launch", 100))
        self._sections: dict[str, Card] = {}
        outer = QVBoxLayout(self)
        pad = space(ctx, 3.5)
        outer.setContentsMargins(pad, pad, pad, pad)
        outer.setSpacing(space(ctx, 1.5))

        top = QHBoxLayout()
        self.pages = SegmentedControl(
            [
                ("theme", ctx.tr("appearance.section.theme")),
                ("colors", ctx.tr("appearance.page.colors")),
                ("type", ctx.tr("appearance.page.type")),
            ],
            "theme",
        )
        self.pages.setObjectName("AppearancePages")
        self.pages.setAccessibleName(self.windowTitle())
        self.pages.changed.connect(self._show_page)
        top.addWidget(self.pages)
        top.addStretch(1)
        self.theme_filter = QComboBox()
        self.theme_filter.setObjectName("AppearanceThemeFilter")
        self.theme_filter.setAccessibleName(ctx.tr("appearance.filter"))
        self.theme_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        for mode in ("all", "light", "dark"):
            self.theme_filter.addItem("", mode)
        self.theme_filter.currentIndexChanged.connect(self._filter_themes)
        top.addWidget(self.theme_filter)
        self.theme_menu = QToolButton()
        self.theme_menu.setObjectName("AppearanceThemeMenu")
        self.theme_menu.setText("⋯")
        self.theme_menu.setAccessibleName(ctx.tr("appearance.manage"))
        self.theme_menu.setToolTip(ctx.tr("appearance.manage"))
        self.theme_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.theme_menu.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        size = control_height(ctx, "lg") + space(ctx, 1.5)
        self.theme_menu.setFixedSize(size, size)
        menu = QMenu(self.theme_menu)
        self.import_action = menu.addAction(ctx.tr("appearance.import_theme"))
        self.import_action.triggered.connect(lambda _c=False: self.import_theme())
        self.open_themes_action = menu.addAction(ctx.tr("appearance.open_themes"))
        self.open_themes_action.triggered.connect(lambda _c=False: self.open_themes_folder())
        self.theme_menu.setMenu(menu)
        top.addWidget(self.theme_menu)
        outer.addLayout(top)

        self.theme_header = QWidget()
        outer.addWidget(self.theme_header)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("AppearanceScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 0, space(ctx, 2))
        self.body.setSpacing(space(ctx, 3))
        self.scroll.setWidget(body)
        self.fade = ScrollFade(self.scroll, ctx)
        outer.addWidget(self.scroll, 1)

        self.message = ElidedLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setObjectName("AppearanceMessage")
        self.message.setProperty("qcsRole", "muted")
        self.message.hide()
        self._build_theme_section()
        self._build_color_section()
        self._build_gate_section()
        self._build_type_section()
        self._build_shape_section()
        self.body.addStretch(1)
        self._show_page("theme")

        separator = QFrame()
        separator.setObjectName("AppearanceDivider")
        separator.setFixedHeight(1)
        outer.addWidget(separator)

        bottom = QHBoxLayout()
        bottom.setSpacing(space(ctx, 2.5))
        notes = QVBoxLayout()
        notes.setSpacing(space(ctx, 1))
        notes.addWidget(self.message)
        self.hint = QLabel(ctx.tr("appearance.hint"))
        self.hint.setWordWrap(True)
        self.hint.setProperty("qcsRole", "muted")
        notes.addWidget(self.hint)
        self.reset_all_button = QPushButton(ctx.tr("appearance.reset_all"))
        self.reset_all_button.setObjectName("AppearanceResetAll")
        self.reset_all_button.clicked.connect(lambda _c=False: self.reset_all())
        self.confirm_button = QPushButton(ctx.tr("appearance.confirm"))
        self.confirm_button.setObjectName("AppearanceConfirm")
        self.confirm_button.setProperty("qcsVariant", "primary")
        self.confirm_button.setMinimumWidth(3 * control_height(ctx, "lg"))
        self.confirm_button.setDefault(True)
        self.confirm_button.clicked.connect(self.accept)
        bottom.addLayout(notes, 1)
        bottom.addWidget(self.reset_all_button)
        bottom.addWidget(self.confirm_button)
        outer.addLayout(bottom)

        self._disconnect = ctx.settings.committed.connect(self._on_setting_changed)
        self.engine.system_scheme_changed.connect(self._on_scheme_changed)
        self.destroyed.connect(self._disconnect)
        self.finished.connect(self._on_finished)
        self.sync()

    def done(self, result: int) -> None:
        if self._applying or getattr(self, "_closing", False):
            return
        if result == self.DialogCode.Accepted:
            if self.accent_hex.hasFocus() and self.accent_hex.isModified():
                self._accent_hex_edited()
            if self.accent_note.text():
                self.pages.set_value("colors")
                self._show_page("colors")
                self.accent_hex.setFocus()
                self.scroll.ensureWidgetVisible(self.accent_hex)
                return
            self._applying = True
            try:
                self.draft.commit()
            except (OSError, ValueError, ThemeError) as exc:
                self._show_failure(exc, saving=True)
                return
            finally:
                self._applying = False
        super().done(result)

    def _on_finished(self, _result: int) -> None:
        imported = bool(self.draft.imports)
        self.draft.clear()
        # 每次命令會新建視窗，已關閉的視窗不應繼續重算所有卡片。
        if self.ctx.services.get("appearance_dialog") is self:
            self._disconnect()
            self.ctx.services.pop("appearance_dialog")
            self.deleteLater()
        else:
            self.accent_note.clear()
            self._gallery_dirty = True
            if imported:
                self.rebuild_theme_cards()
            self.sync()

    def keyPressEvent(self, event) -> None:
        # 編輯欄位的 Enter 是確認輸入，不要再傳給對話框的預設按鈕。
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.focusWidget() in (
            self.accent_hex,
            self.font_size,
        ):
            event.accept()
            return
        super().keyPressEvent(event)

    def _show_page(self, page: str) -> None:
        groups = {"theme": ("theme",), "colors": ("color", "gates"), "type": ("type", "shape")}
        self.theme_filter.setVisible(page == "theme")
        self.theme_header.setVisible(page == "theme")
        self.theme_menu.setVisible(page == "theme")
        if page == "theme" and self._gallery_dirty:
            self.refresh_theme_cards()
        else:
            self._sync_theme_selection()
        for name, section in self._sections.items():
            section.setVisible(name in groups[page])
        self.scroll.verticalScrollBar().setValue(0)

    @staticmethod
    def installed_families() -> tuple[list[str], list[str]]:
        """（全部字型，等寬字型）。獨立成一個函式，測試才能在沒有字型的離屏環境換成假清單。"""
        families = QFontDatabase.families()
        return families, [f for f in families if QFontDatabase.isFixedPitch(f)]

    # ── 版面小工具 ─────────────────────────────────────
    def _section(self, title_key: str) -> tuple[Card, QVBoxLayout]:
        name = title_key.rsplit(".", 1)[-1]
        card = Card(object_name=f"AppearanceSection_{name}")
        self._sections[name] = card
        layout = QVBoxLayout()
        layout.setContentsMargins(0, space(self.ctx, 1), 0, 0)
        layout.setSpacing(space(self.ctx, 2.5))
        card.body.addLayout(layout)
        if name != "theme":
            heading = QLabel(self.ctx.tr(title_key))
            heading.setProperty("qcsRole", "heading")
            layout.addWidget(heading)
        self.body.addWidget(card)
        return card, layout

    def _row(self, label_key: str, widget: QWidget, *, stretch: bool = False) -> QHBoxLayout:
        row = QHBoxLayout()
        label = QLabel(self.ctx.tr(label_key))
        label.setMinimumWidth(APPEARANCE_LABEL_MIN_WIDTH)
        label.setBuddy(widget)
        row.addWidget(label)
        row.addWidget(widget, 1 if stretch else 0)
        if not stretch:
            row.addStretch(1)
        return row

    # ── 主題 ───────────────────────────────────────────
    def _build_theme_section(self) -> None:
        _card, layout = self._section("appearance.section.theme")
        layout.setContentsMargins(0, 0, 0, 0)
        self.theme_cards: dict[str, ThemeCard] = {}
        header = QVBoxLayout(self.theme_header)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(space(self.ctx, 1))
        self.current_theme = ElidedLabel()
        self.current_theme.setTextFormat(Qt.TextFormat.PlainText)
        self.current_theme.setObjectName("AppearanceCurrentTheme")
        self.current_theme.setProperty("qcsRole", "title")
        header.addWidget(self.current_theme)
        self.theme_description = QLabel()
        self.theme_description.setObjectName("AppearanceThemeDescription")
        self.theme_description.setTextFormat(Qt.TextFormat.PlainText)
        self.theme_description.setWordWrap(True)
        self.theme_description.setProperty("qcsRole", "muted")
        header.addWidget(self.theme_description)
        self.gallery = ThemeGallery(self.ctx, self.scroll)
        self.gallery.picked.connect(self._pick_theme)
        layout.addWidget(self.gallery)
        self.rebuild_theme_cards()

    def rebuild_theme_cards(self) -> None:
        themes = self.engine.themes()
        themes.update({key: spec for key, (_temp, spec) in self.draft.imports.items()})
        self.theme_cards = {}
        for key, spec in themes.items():
            title = self.engine.theme_title(spec)
            if key in ("light", "dark"):
                title = self.ctx.tr(
                    "appearance.classic", name=self.ctx.tr("theme.family.glass"), mode=title
                )
            self.theme_cards[key] = ThemeCard(spec, title, self._theme_description(spec))
        self.gallery.rebuild(self.theme_cards)
        for index in range(self.theme_filter.count()):
            mode = self.theme_filter.itemData(index)
            count = sum(
                mode == "all" or any(c.spec.mode == mode for c in t.variants)
                for t in self.gallery.tiles
            )
            self.theme_filter.setItemText(
                index, self.ctx.tr(f"appearance.filter.{mode}", count=count)
            )
        self._gallery_dirty = True
        self._filter_themes()

    def _filter_themes(self) -> None:
        self.gallery.display(self.theme_filter.currentData())
        if self._gallery_dirty:
            self.refresh_theme_cards()
        else:
            self._sync_theme_selection()
        self.scroll.verticalScrollBar().setValue(0)

    def _theme_description(self, spec: ThemeSpec) -> str:
        if spec.builtin:
            return self.ctx.tr(f"{spec.title_key}.desc")
        return self.ctx.tr("theme.user.desc", base=self.ctx.tr(f"theme.{spec.mode}"))

    def refresh_theme_cards(self) -> None:
        for card in self.theme_cards.values():
            card.set_tokens(tokens_from_settings(self.draft.preview, card.spec), self.engine.tokens)
        self._gallery_dirty = False
        self._sync_theme_selection()

    def _sync_theme_selection(self) -> None:
        selected_id, follow = self.draft.selected()
        selected = self.theme_cards.get(selected_id)
        for tid, card in self.theme_cards.items():
            card.setChecked(tid == selected_id and not (follow and card.tile.segmented))
        for tile in self.gallery.tiles:
            if tile.system:
                tile.system.setChecked(follow and tile.segmented and selected in tile.variants)
            tile.update_system()
        self.gallery.sync_selection()
        title = selected.title if selected else self.ctx.tr(f"theme.{self.engine.tokens['mode']}")
        if follow:
            title += " · " + self.ctx.tr("setting.appearance.follow_system")
        pending = bool(
            self.draft.choice
            or "appearance.theme" in self.draft.resets
            or selected_id in self.draft.imports
        )
        key = "appearance.pending" if pending else "appearance.current"
        self.current_theme.setText(self.ctx.tr(key, name=title))
        self.theme_description.setText(selected.description if selected else "")
        self.theme_description.setVisible(bool(selected))
        self._show_message(
            self.current_theme.text() if pending and self.theme_header.isHidden() else ""
        )

    def _show_message(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def _pick_theme(self, theme_id: str, follow: bool = False) -> None:
        self.draft.pick(theme_id, follow)
        self.sync()

    def _show_failure(self, exc: Exception, *, saving: bool = False) -> None:
        # 匯入前的格式錯誤與整批存檔失敗是兩件事。後者保留整份草稿，讓人可以重試。
        title = self.ctx.tr("appearance.save.failed" if saving else "appearance.import.failed")
        detail = str(exc)
        if saving:
            detail = self.ctx.tr("appearance.save.retry") + "\n\n" + detail
        box = QMessageBox(self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(title)
        box.setText(title)
        box.setInformativeText(detail)
        box.open()
        self._show_message(
            title if saving else lmsg("gui.dialogs.appearance_dialog.01", v=title, exc=exc)
        )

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
            spec = self.draft.import_file(Path(path))
        except (ThemeError, OSError, ValueError, TypeError) as exc:
            self._show_failure(exc)
            return
        self.theme_filter.setCurrentIndex(0)
        self.rebuild_theme_cards()
        self.sync()
        self._show_message(self.ctx.tr("appearance.import.done", name=spec.title or spec.id))
        QTimer.singleShot(0, self, self._reveal_selection)

    def _reveal_selection(self) -> None:
        card = self.theme_cards.get(self.draft.selected()[0])
        if card is not None and card.isVisible():
            # 新卡片剛加入分組時，垂直捲動範圍可能仍是舊的高度。
            body = self.scroll.widget()
            height = body.minimumSizeHint().height()
            if body.height() < height:
                body.resize(body.width(), height)
            card.setFocus(Qt.FocusReason.OtherFocusReason)
            self.scroll.ensureWidgetVisible(card.tile)

    def open_themes_folder(self) -> None:
        folder = self.ctx.paths.themes_dir
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ── 顏色 ───────────────────────────────────────────
    def _build_color_section(self) -> None:
        _card, layout = self._section("appearance.section.color")
        swatches = FlowLayout(spacing=space(self.ctx, 2))
        self.accent_swatches: dict[str, ColorSwatch] = {}
        for color in ACCENT_SUGGESTIONS:
            swatch = ColorSwatch(color)
            swatch.setObjectName(f"AccentSwatch_{color[1:]}")
            swatch.clicked.connect(lambda _c=False, c=color: self._set_accent(c))
            self.accent_swatches[color] = swatch
            swatches.addWidget(swatch)
        layout.addLayout(swatches)

        # 色相軌道：拖圓點繞一圈看遍所有色相（只換色相，飽和度與明度沿用目前的強調色）。
        # 拖曳中只改色碼欄，放開後才記到草稿，避免每個像素都重算色票。
        orbit_row = QHBoxLayout()
        self.accent_orbit = HueOrbit(self.ctx.settings.get("appearance.accent"), self.ctx)
        self.accent_orbit.setObjectName("AppearanceHueOrbit")
        self.accent_orbit.setToolTip(self.ctx.tr("appearance.accent.orbit.tip"))
        self.accent_orbit.previewed.connect(self._orbit_preview)
        self.accent_orbit.committed.connect(self._set_accent)
        orbit_row.addWidget(self.accent_orbit)
        options = QVBoxLayout()
        options.addStretch()
        self.accent_follow_theme = QCheckBox(self.ctx.tr("appearance.accent.follow"))
        self.accent_follow_theme.setObjectName("AppearanceAccentFollowTheme")
        self.accent_follow_theme.toggled.connect(self._accent_follow_changed)
        options.addWidget(self.accent_follow_theme, 0, Qt.AlignmentFlag.AlignLeft)
        self.orbit_note = QLabel()
        self.orbit_note.setProperty("qcsRole", "muted")
        self.orbit_note.setWordWrap(True)
        options.addWidget(self.orbit_note)
        options.addStretch()
        orbit_row.addLayout(options, 1)
        layout.addLayout(orbit_row)

        row = QHBoxLayout()
        self.accent_hex = QLineEdit()
        self.accent_hex.setObjectName("AppearanceAccentHex")
        self.accent_hex.setMaxLength(7)
        self.accent_hex.setValidator(_hex_validator())
        # 寬度依字型算：寫死的話，字級 17 以上會切掉最後一兩個字
        self.accent_hex.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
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
        """拖動色相軌道中：只更新色碼欄，放開才記入草稿。"""
        if not self.accent_hex.hasFocus():
            self.accent_hex.setText(color.lower())

    def _accent_follow_changed(self, follow: bool) -> None:
        if not self._syncing:
            self._stage("appearance.accent_mode", "theme" if follow else "manual")

    def _set_accent(self, color: str) -> None:
        if self._syncing or self._applying or self.accent_follow_theme.isChecked():
            return
        self.accent_note.clear()
        self.draft.set("appearance.accent_mode", "manual")
        self._stage("appearance.accent", color.lower())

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
            QColor(self.draft.get("appearance.accent")),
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
        self.font_size = StrictSpinBox()
        self.font_size.setObjectName("AppearanceFontSize")
        self.font_size.setRange(11, 20)
        self.font_size.setSuffix(" px")
        self.font_size.valueChanged.connect(
            lambda v: None if self._syncing else self._stage("appearance.font_size", v)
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
            self._stage(key, family)
        else:
            self._stage(key, None)

    # ── 形狀、密度、動態、縮放 ─────────────────────────
    def _build_shape_section(self) -> None:
        _card, layout = self._section("appearance.section.shape")
        self.radius = AppleSlider(self.ctx)
        self.radius.setObjectName("AppearanceRadius")
        self.radius.setAccessibleName(self.ctx.tr("appearance.radius"))
        self.radius.setRange(0, 24)
        self.radius_label = QLabel("")
        self.radius_label.setMinimumWidth(APPEARANCE_RADIUS_LABEL_MIN_WIDTH)
        self.radius.valueChanged.connect(self._radius_changed)
        radius_row = self._row("appearance.radius", self.radius, stretch=True)
        radius_row.addWidget(self.radius_label)
        self.radius_follow_theme = QCheckBox(self.ctx.tr("appearance.radius.follow"))
        self.radius_follow_theme.setObjectName("AppearanceRadiusFollowTheme")
        self.radius_follow_theme.setToolTip(self.ctx.tr("appearance.radius.follow.tip"))
        self.radius_follow_theme.toggled.connect(self._radius_follow_changed)
        radius_row.addWidget(self.radius_follow_theme)
        layout.addLayout(radius_row)

        self.density = SegmentedControl(
            [
                (k, self.ctx.tr(f"appearance.density.{k}"))
                for k in ("compact", "standard", "comfortable")
            ]
        )
        self.density.setObjectName("AppearanceDensity")
        self.density.changed.connect(
            lambda v: None if self._syncing else self._stage("appearance.density", v)
        )
        layout.addLayout(self._row("appearance.density", self.density))

        self.motion = SegmentedControl(
            [(k, self.ctx.tr(f"appearance.motion.{k}")) for k in ("on", "reduced", "off")]
        )
        self.motion.setObjectName("AppearanceMotion")
        self.motion.changed.connect(
            lambda v: None if self._syncing else self._stage("appearance.motion", v)
        )
        layout.addLayout(self._row("appearance.motion", self.motion))

        self.phase_colors = SegmentedControl(
            [(k, self.ctx.tr(f"appearance.phase_colors.{k}")) for k in ("theme", "fixed")]
        )
        self.phase_colors.setObjectName("AppearancePhaseColors")
        self.phase_colors.setToolTip(self.ctx.tr("setting.appearance.phase_colors.desc"))
        self.phase_colors.changed.connect(
            lambda v: None if self._syncing else self._stage("appearance.phase_colors", v)
        )
        layout.addLayout(self._row("appearance.phase_colors", self.phase_colors))

        self.scale = QComboBox()
        self.scale.setObjectName("AppearanceScale")
        for value in SCALE_CHOICES:
            self.scale.addItem(f"{value}%", value)
        self.scale.currentIndexChanged.connect(self._scale_changed)
        self.scale_note = QLabel(self.ctx.tr("appearance.scale.restart"))
        self.scale_note.setObjectName("AppearanceScaleNote")
        self.scale_note.setWordWrap(True)
        self.scale_note.setProperty("qcsRole", "muted")
        scale_row = self._row("appearance.scale", self.scale)
        scale_row.addWidget(self.scale_note)
        layout.addLayout(scale_row)

    def _radius_changed(self, value: int) -> None:
        if not self._syncing and self.radius.isEnabled():
            self._stage("appearance.radius", value)

    def _radius_follow_changed(self, follow: bool) -> None:
        if not self._syncing:
            self._stage("appearance.radius_mode", "theme" if follow else "manual")

    def _scale_changed(self, _index: int) -> None:
        if self._syncing:
            return
        value = int(self.scale.currentData())
        self._stage("appearance.scale", value)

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
        current = self.gate_swatches[category].color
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
        self._stage(f"appearance.gate.{category}", color.lower())

    def _reset_gate(self, category: str) -> None:
        self._stage(f"appearance.gate.{category}", None)

    # ── 設定 ↔ 控制項 ──────────────────────────────────
    def _stage(self, key: str, value: Any) -> None:
        if self._syncing or self._applying:
            return
        if value is None:
            self.draft.reset(key)
        else:
            self.draft.set(key, value)
        self._gallery_dirty = True
        if key == "appearance.radius":
            self.radius_label.setText(f"{value} px")
        else:
            self.sync()

    def _on_setting_changed(self, keys: tuple[str, ...]) -> None:
        if not self._applying and any(key.startswith(APPEARANCE_PREFIX) for key in keys):
            self._on_scheme_changed()

    def _on_scheme_changed(self) -> None:
        if not self._applying:
            self._gallery_dirty = True
            self.sync()

    def sync(self) -> None:
        """只同步本視窗的控制項與小樣，不改 QApplication 的字體、樣式或調色盤。"""
        s = self.draft
        self._syncing = True
        try:
            if self._gallery_dirty and not self.theme_header.isHidden():
                self.refresh_theme_cards()
            else:
                self._sync_theme_selection()
            selected = self.theme_cards.get(s.selected()[0], self.theme_cards[DEFAULT_THEME])
            local = (
                tokens_from_settings(s.preview, selected.spec)
                if self._gallery_dirty
                else selected.tokens
            )
            follow = s.get("appearance.accent_mode") == "theme"
            self.accent_follow_theme.setChecked(follow)
            if follow:
                self.accent_note.clear()
            _, _, custom_accent = resolve_accent(
                selected.spec, s.get("appearance.accent"), s.get("appearance.accent_mode")
            )
            accent = (
                s.get("appearance.accent") if custom_accent else local["color.accent"]
            ).lower()
            self.orbit_note.setText(
                self.ctx.tr("appearance.accent.follow.tip" if follow else "appearance.accent.orbit")
            )
            self.accent_orbit.setEnabled(not follow)
            self.accent_hex.setEnabled(not follow)
            self.accent_pick.setEnabled(not follow)
            for color, swatch in self.accent_swatches.items():
                swatch.setEnabled(not follow)
                swatch.setChecked(color.lower() == accent)
            if follow or (not self.accent_hex.hasFocus() and not self.accent_note.text()):
                self.accent_hex.setText(accent)
            if not self.accent_orbit._dragging:
                self.accent_orbit.set_color(accent)
            for combo, key, token in (
                (self.font_ui, "appearance.font_ui", "font.sans"),
                (self.font_mono, "appearance.font_mono", "font.mono"),
            ):
                self._select_font(combo, s.get(key))
                # 手選字型時，不把目前的選擇誤標成「自動」會選到的字型。
                combo.setItemText(
                    0,
                    self.ctx.tr("appearance.font.auto_resolved", family=local[token])
                    if combo.currentIndex() == 0
                    else self.ctx.tr("appearance.font.auto"),
                )
            self.font_size.setValue(s.get("appearance.font_size"))
            follow_radius = follows_theme_radius(s.preview, selected.spec)
            radius = int(local["radius.lg"]) if follow_radius else s.get("appearance.radius")
            self.radius_follow_theme.setChecked(follow_radius)
            self.radius.setEnabled(not follow_radius)
            self.radius.setMaximum(max(24, radius) if follow_radius else 24)
            self.radius.setValue(radius)
            self.radius_label.setText(f"{radius} px")
            self.density.set_value(s.get("appearance.density"))
            self.motion.set_value(s.get("appearance.motion"))
            self.phase_colors.set_value(s.get("appearance.phase_colors"))
            self._select_scale(s.get("appearance.scale"))
            for category, swatch in self.gate_swatches.items():
                swatch.set_color(local.get(f"gate.{category}", "#808080"))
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
        imported = bool(self.draft.imports)
        self.draft.reset_all()
        self.accent_note.clear()
        self.theme_filter.setCurrentIndex(0)
        self._gallery_dirty = True
        if imported:
            self.rebuild_theme_cards()
        self.sync()
