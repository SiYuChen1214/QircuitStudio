"""設定視窗：由設定的 schema（SettingSpec）自動產生，可以搜尋，進階設定預設收起來。

內建與外掛的設定用同一套 SettingSpec，所以外掛註冊的設定也會自動出現在這裡（標示來源外掛）。
搜尋規則在 app/settings_search.py（不需要 Qt、有單獨的測試）。
改了就立即生效並存檔（和外觀設定一致），不需要「確定」按鈕。
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPixmap, QValidator
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyleOptionComboBox,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.settings import SettingSpec, validate_value
from qcs.app.settings_search import SettingsPage, choice_label, search, sections
from qcs.gui.metrics import (
    SETTINGS_CHOICE_MAX,
    SETTINGS_EDITOR_MAX,
    SETTINGS_SWATCH_SIZE,
    SETTINGS_WIDE_ROW,
    space,
)
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets.anim import tokens_of
from qcs.gui.widgets.field_state import set_field_state
from qcs.gui.widgets.styling import widget_style

INT_MIN, INT_MAX = -2_147_483_648, 2_147_483_647


def constraint_text(ctx: AppContext, spec: SettingSpec) -> str:
    """不合法時告訴使用者合法的範圍（白話）。"""
    if spec.type in ("int", "float") and (spec.minimum is not None or spec.maximum is not None):
        low = "" if spec.minimum is None else f"{spec.minimum:g}"
        high = "" if spec.maximum is None else f"{spec.maximum:g}"
        return ctx.tr("settings.invalid.range", low=low, high=high)
    if spec.type == "color":
        return ctx.tr("settings.invalid.color")
    return ctx.tr("settings.invalid.generic")


# 這些設定另外記著「跟隨主題還是自己指定」。在這裡填值就是自己指定，還原時兩個一起還原。
MODE_KEYS = {"appearance.accent": "appearance.accent_mode"}


class _SettingChoice(QComboBox):
    """依套完樣式後的實際文字區計算寬度；Qt 的預設提示可能少算箭頭或中文標點。"""

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.rect = QRect(0, 0, hint.width(), hint.height())
        style = widget_style(self)
        text_area = style.subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, self
        )
        metrics = self.fontMetrics()
        text_width = max(
            (metrics.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=0
        )
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, option, self)
        hint.setWidth(hint.width() + max(0, text_width + 2 * margin - text_area.width()))
        return hint


class _RangeSpinBox(QSpinBox):
    """允許使用者輸入超範圍整數並標示為 Intermediate，才能即時顯示合法範圍提示。"""

    out_of_range = Signal()

    def validate(self, text: str, pos: int):
        stripped = text.strip()
        if stripped in ("", "-", "+"):
            return QValidator.State.Intermediate, text, pos
        try:
            value = int(stripped)
        except ValueError:
            return QValidator.State.Invalid, text, pos
        if self.minimum() <= value <= self.maximum():
            return QValidator.State.Acceptable, text, pos
        return QValidator.State.Intermediate, text, pos

    def fixup(self, text: str) -> str:
        self.out_of_range.emit()
        return str(self.value())


class _RangeDoubleSpinBox(QDoubleSpinBox):
    """允許使用者輸入超範圍浮點數並標示為 Intermediate，才能即時顯示合法範圍提示。"""

    out_of_range = Signal()

    def validate(self, text: str, pos: int):
        stripped = text.strip()
        if stripped in ("", "-", "+", ".", "-.", "+."):
            return QValidator.State.Intermediate, text, pos
        try:
            value = float(stripped)
        except ValueError:
            return QValidator.State.Invalid, text, pos
        if self.minimum() <= value <= self.maximum():
            return QValidator.State.Acceptable, text, pos
        return QValidator.State.Intermediate, text, pos

    def fixup(self, text: str) -> str:
        self.out_of_range.emit()
        return self.textFromValue(self.value())


class _ColorField(QLineEdit):
    """色碼欄：至少放得下「自動」的提示，字級或語言換了也一樣。"""

    def __init__(self, hint: str) -> None:
        super().__init__()
        self.setPlaceholderText(hint)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        hint, metrics = super().sizeHint(), self.fontMetrics()
        padding = self.minimumSizeHint().width() - metrics.maxWidth()
        needed = metrics.horizontalAdvance(self.placeholderText()) + padding
        return QSize(max(hint.width(), needed), hint.height())


class SettingRow(QFrame):
    """一項設定：標題、說明、編輯器、還原預設。編輯器依型別產生。"""

    def __init__(self, ctx: AppContext, spec: SettingSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self.spec = ctx, spec
        self.mode_key = MODE_KEYS.get(spec.id)
        self.setObjectName("SettingRow")
        self.setProperty("settingId", spec.id)
        self.editor: QWidget | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, space(self.ctx, 1.5), 0, space(self.ctx, 1.5))
        outer.setSpacing(space(self.ctx, 1))

        self._row = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._row.setSpacing(space(ctx, 2))
        outer.addLayout(self._row)
        self._labels = QWidget(self)
        labels = QVBoxLayout(self._labels)
        labels.setContentsMargins(0, 0, 0, 0)
        labels.setSpacing(space(ctx, 1))
        head = QHBoxLayout()
        title = QLabel(ctx.tr(spec.title_key))
        title.setObjectName("SettingTitle")
        title.setProperty("qcsRole", "title")
        title.setWordWrap(True)
        head.addWidget(title, 1)
        if spec.requires_restart:
            badge = QLabel(ctx.tr("settings.restart"))
            badge.setProperty("qcsRole", "muted")
            head.addWidget(badge)
        if spec.owner != "builtin":
            badge = QLabel(ctx.tr("settings.owner", owner=spec.owner))
            badge.setProperty("qcsRole", "muted")
            badge.setWordWrap(True)
            head.addWidget(badge)
        labels.addLayout(head)
        if spec.description_key:
            desc = QLabel(ctx.tr(spec.description_key))
            desc.setWordWrap(True)
            desc.setProperty("qcsRole", "muted")
            labels.addWidget(desc)
        self._row.addWidget(self._labels, 1)

        self._actions = QWidget(self)
        editor_layout = QVBoxLayout(self._actions)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.setSpacing(space(ctx, 1))
        self._build_editor(editor_layout)
        title.setBuddy(self.editor)
        self.reset_button = QPushButton(ctx.tr("settings.reset"), self)
        self.reset_button.setObjectName("SettingReset")
        self.reset_button.setFlat(True)
        self.reset_button.setProperty("qcsRole", "secondary-action")
        self.reset_button.clicked.connect(self._reset)
        if not spec.page:
            editor_layout.addWidget(self.reset_button, 0, Qt.AlignmentFlag.AlignRight)
        else:
            self.reset_button.hide()
        self._row.addWidget(
            self._actions, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )

        self.error = QLabel("")
        self.error.setObjectName("SettingError")
        self.error.setProperty("qcsRole", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        outer.addWidget(self.error)
        self.sync()

    # ── 編輯器 ─────────────────────────────────────────
    def minimumSizeHint(self) -> QSize:
        # 讓可捲動區的寬度能縮到改排上下兩列，不要被橫排時的最小寬度撐住。
        hint = super().minimumSizeHint()
        hint.setWidth(self._actions.minimumSizeHint().width())
        return hint

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        width = event.size().width()
        threshold = max(
            SETTINGS_WIDE_ROW,
            self._labels.minimumSizeHint().width()
            + self._actions.sizeHint().width()
            + space(self.ctx, 4),
        )
        direction = (
            QBoxLayout.Direction.LeftToRight
            if width >= threshold
            else QBoxLayout.Direction.TopToBottom
        )
        if self._row.direction() != direction:
            self._row.setDirection(direction)
            align = (
                Qt.AlignmentFlag.AlignRight
                if direction == QBoxLayout.Direction.LeftToRight
                else Qt.AlignmentFlag.AlignLeft
            )
            self._row.setAlignment(self._actions, align | Qt.AlignmentFlag.AlignTop)
            self._row.setSpacing(
                space(self.ctx, 4 if direction == QBoxLayout.Direction.LeftToRight else 2)
            )

    def _build_editor(self, layout: QVBoxLayout) -> None:
        spec, ctx = self.spec, self.ctx
        if spec.page:
            cmd = ctx.commands.get(spec.page)
            label = ctx.command_title(cmd) if cmd is not None else spec.page
            button = QPushButton(ctx.tr("settings.page_button", page=label))
            button.setObjectName("SettingPageButton")
            button.clicked.connect(lambda: ctx.run_command(spec.page))
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
            self.editor = button
            return
        row = QHBoxLayout()
        row.setSpacing(space(self.ctx, 2))
        if spec.type == "bool":
            box = QCheckBox(ctx.tr("settings.on"))
            box.toggled.connect(self._commit)
            self.editor = box
        elif spec.type == "int":
            spin = _RangeSpinBox()
            spin.setRange(
                INT_MIN if spec.minimum is None else int(spec.minimum),
                INT_MAX if spec.maximum is None else int(spec.maximum),
            )
            spin.setKeyboardTracking(False)  # 打「4096」不要每打一個數字就生效一次
            spin.lineEdit().textChanged.connect(self._check_numeric_typing)
            spin.out_of_range.connect(self._show_range_reverted)
            spin.valueChanged.connect(self._commit)
            self.editor = spin
        elif spec.type == "float":
            dspin = _RangeDoubleSpinBox()
            dspin.setDecimals(6)
            dspin.setRange(
                -1e12 if spec.minimum is None else float(spec.minimum),
                1e12 if spec.maximum is None else float(spec.maximum),
            )
            dspin.setSingleStep(0.001)
            dspin.setKeyboardTracking(False)
            dspin.lineEdit().textChanged.connect(self._check_numeric_typing)
            dspin.out_of_range.connect(self._show_range_reverted)
            dspin.valueChanged.connect(self._commit)
            self.editor = dspin
        elif spec.type == "enum":
            combo = _SettingChoice()
            for choice in spec.choices or ():
                combo.addItem(choice_label(ctx, spec, choice), choice)
            combo.currentIndexChanged.connect(self._commit)
            self.editor = combo
        elif spec.type == "color":
            self.swatch = QLabel()
            self.swatch.setFixedSize(SETTINGS_SWATCH_SIZE, SETTINGS_SWATCH_SIZE)
            row.addWidget(self.swatch)
            line = _ColorField(ctx.tr("settings.color.auto"))
            line.textChanged.connect(self._check_typing)
            line.editingFinished.connect(self._commit)
            self.editor = line
            line.setObjectName("SettingEditor")
            pick = QPushButton(ctx.tr("settings.color.pick"))
            pick.clicked.connect(self._pick_color)
            row.addWidget(line)
            row.addWidget(pick)
            row.addStretch(1)
            layout.addLayout(row)
            return
        else:  # str（字型名稱、外掛的文字設定…）；其他型別（list）不編輯，只顯示
            line = QLineEdit()
            if spec.type != "str":
                line.setReadOnly(True)  # 樣式表會在右邊畫一個鎖頭：看得到、可以複製，不能改
            else:
                line.textChanged.connect(self._check_typing)
                line.editingFinished.connect(self._commit)
            self.editor = line
        self.editor.setObjectName("SettingEditor")
        self.editor.setMaximumWidth(
            SETTINGS_CHOICE_MAX if spec.type == "enum" else SETTINGS_EDITOR_MAX
        )
        if spec.id in ("appearance.font_ui", "appearance.font_mono"):
            # 留空才是自動，不能把實際字型寫進欄位，否則會在按 Enter 後變成手選。
            self._refresh_font_hint()
            if theme := ctx.services.get("theme"):
                theme.changed.connect(self._refresh_font_hint)
        row.addWidget(self.editor)
        layout.addLayout(row)

    def _refresh_font_hint(self, *_args) -> None:
        key = "font.sans" if self.spec.id == "appearance.font_ui" else "font.mono"
        family = tokens_of(self.ctx)[key]
        self.editor.setPlaceholderText(family)
        width = self.editor.fontMetrics().horizontalAdvance(family) + space(self.ctx, 8)
        self.editor.setMinimumWidth(min(width, SETTINGS_EDITOR_MAX))

    # ── 值 ↔ 編輯器 ────────────────────────────────────
    def sync(self) -> None:
        """依目前的設定值更新編輯器（不觸發寫回）。"""
        value = self.ctx.settings.get(self.spec.id)
        # 自己指定的值剛好等於預設值時，也要能還原（跟隨主題、使用匯出預設組的 DPI）。
        manual = self.mode_key is not None and self.ctx.settings.get(self.mode_key) == "manual"
        customized = self.ctx.settings.is_customized(self.spec.id)
        self.reset_button.setEnabled(manual or customized)
        editor = self.editor
        if editor is None or self.spec.page:
            return
        editor.blockSignals(True)
        try:
            if isinstance(editor, QCheckBox):
                editor.setChecked(bool(value))
            elif isinstance(editor, QSpinBox | QDoubleSpinBox):
                editor.setValue(value)
                set_field_state(editor, None)
            elif isinstance(editor, QComboBox):
                editor.setCurrentIndex(max(0, editor.findData(value)))
            elif isinstance(editor, QLineEdit):
                editor.setText(value if isinstance(value, str) else str(value))
                set_field_state(editor, None)  # 框裡現在是真正的（合法的）值，不能還是紅的
                if self.spec.type == "color":
                    self._paint_swatch(value)
        finally:
            editor.blockSignals(False)

    def _paint_swatch(self, value: str) -> None:
        pix = QPixmap(SETTINGS_SWATCH_SIZE, SETTINGS_SWATCH_SIZE)
        pix.fill(QColor(value) if value else Qt.GlobalColor.transparent)
        self.swatch.setPixmap(pix)
        self.swatch.setProperty("auto", not value)

    def _current(self):
        editor = self.editor
        if isinstance(editor, QCheckBox):
            return editor.isChecked()
        if isinstance(editor, QSpinBox | QDoubleSpinBox):
            return editor.value()
        if isinstance(editor, QComboBox):
            return editor.currentData()
        if isinstance(editor, QLineEdit):
            return editor.text().strip()
        return None

    def _check_numeric_typing(self, text: str) -> None:
        """數字欄打字時檢查是否超出合法範圍，即時提示範圍。"""
        spec, editor = self.spec, self.editor
        stripped = text.strip()
        if not stripped or stripped in ("-", "+", ".", "-.", "+."):
            return
        try:
            num = int(stripped) if spec.type == "int" else float(stripped)
        except ValueError:
            return
        if validate_value(spec, num):
            set_field_state(editor, None)
            self.error.hide()
            return
        reason = self.ctx.tr("settings.invalid.typing", reason=constraint_text(self.ctx, spec))
        set_field_state(editor, "invalid", reason)
        self.error.setText(reason)
        self.error.show()

    def _show_range_reverted(self) -> None:
        reason = self.ctx.tr("settings.invalid", reason=constraint_text(self.ctx, self.spec))
        set_field_state(self.editor, None)
        self.error.setText(reason)
        self.error.show()

    def _check_typing(self, text: str) -> None:
        """打字當下就檢查：不能用的值馬上標紅框、在下面說明原因（還沒寫入，按 Enter 才寫）。
        色碼留空＝自動，是合法的。"""
        spec, editor = self.spec, self.editor
        value = text.strip()
        if (spec.type == "color" and value == "") or validate_value(spec, value):
            set_field_state(editor, None)
            self.error.hide()
            return
        reason = self.ctx.tr("settings.invalid.typing", reason=constraint_text(self.ctx, spec))
        set_field_state(editor, "invalid", reason)
        self.error.setText(reason)
        self.error.show()

    def _commit(self, *_args) -> None:
        if self.mode_key is not None and not self.editor.isModified():
            return  # 只是經過這個欄位，沒有改字，不能因此改成自己指定
        value = self._current()
        spec = self.spec
        if spec.type == "color" and value == "":
            self._reset()  # 清空色碼＝回到自動
            return
        edits = {spec.id: value}
        if self.mode_key is not None:
            edits[self.mode_key] = "manual"
        try:
            self.ctx.settings.set_many(edits)
        except ValueError:
            self.error.setText(
                self.ctx.tr("settings.invalid", reason=constraint_text(self.ctx, spec))
            )
            self.error.show()
            self.sync()  # 編輯器退回目前真正的值
            return
        self.error.hide()
        self.sync()

    def _reset(self) -> None:
        keys = (self.spec.id,) if self.mode_key is None else (self.spec.id, self.mode_key)
        self.ctx.settings.set_many({}, keys)
        self.error.hide()
        self.sync()

    def _pick_color(self) -> None:
        current = self.ctx.settings.get(self.spec.id)
        color = QColorDialog.getColor(QColor(current) if current else QColor("#0066cc"), self)
        if color.isValid():
            assert isinstance(self.editor, QLineEdit)
            self.editor.setText(color.name())
            self.editor.setModified(True)  # setText 會清掉這個標記，但這是使用者選的
            self._commit()


class PageRow(QFrame):
    """「其他設定頁面」的一列：標題＋開啟按鈕。"""

    def __init__(self, ctx: AppContext, page: SettingsPage, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsPageRow")
        self.setProperty("commandId", page.command.id)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, space(ctx, 1), 0, space(ctx, 1))
        row.addWidget(QLabel(page.title))
        row.addStretch(1)
        button = QPushButton(ctx.tr("settings.open"))
        button.setObjectName("SettingsPageOpen")
        button.clicked.connect(lambda: ctx.run_command(page.command.id))
        row.addWidget(button)
        self.button = button


class SettingsDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("SettingsDialog")
        self.setWindowTitle(ctx.tr("settings.title"))
        self.resize(760, 680)
        self.rows: dict[str, SettingRow] = {}
        self.page_rows: list[PageRow] = []
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setObjectName("SettingsSearch")
        self.search.setPlaceholderText(ctx.tr("settings.search"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.rebuild)
        top.addWidget(self.search, 1)
        self.advanced = QCheckBox(ctx.tr("settings.advanced"))
        self.advanced.setObjectName("SettingsAdvanced")
        self.advanced.toggled.connect(self.rebuild)
        top.addWidget(self.advanced)
        layout.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        layout.addWidget(self.scroll, 1)
        self.body: QWidget | None = None

        self._disconnect = ctx.settings.changed.connect(self._on_setting_changed)
        # 外掛啟用或停用時，它的設定跟著出現或消失
        self._disconnect_specs = ctx.setting_specs.changed.connect(self.rebuild)
        self.finished.connect(lambda _r: (self._disconnect(), self._disconnect_specs()))
        self.rebuild()

    def _on_setting_changed(self, key: str) -> None:
        for row in self.rows.values():
            if key in (row.spec.id, row.mode_key):
                row.sync()

    def rebuild(self, *_args) -> None:
        ctx = self.ctx
        query = self.search.text().strip()
        result = search(ctx, query, show_advanced=self.advanced.isChecked())
        body = QWidget()
        col = QVBoxLayout(body)
        col.setContentsMargins(
            space(self.ctx, 1), space(self.ctx, 1), space(self.ctx, 3), space(self.ctx, 1)
        )
        self.rows, self.page_rows = {}, []

        if result.pages:
            col.addWidget(self._heading(ctx.tr("settings.pages")))
            for page in result.pages:
                row = PageRow(ctx, page)
                self.page_rows.append(row)
                col.addWidget(row)
        for title, specs in sections(ctx, result.specs):
            col.addWidget(self._heading(title))
            for spec in specs:
                row = SettingRow(ctx, spec)
                self.rows[spec.id] = row
                col.addWidget(row)
        if not result.pages and not result.specs:
            self.empty = QLabel(ctx.tr("settings.none", query=query))
            self.empty.setObjectName("SettingsEmpty")
            self.empty.setWordWrap(True)
            col.addWidget(self.empty)
            hint = QLabel(ctx.tr("settings.none.hint"))
            hint.setProperty("qcsRole", "muted")
            hint.setWordWrap(True)
            col.addWidget(hint)
        if result.hidden_advanced:
            note = QLabel(ctx.tr("settings.advanced_hidden", n=result.hidden_advanced))
            note.setObjectName("SettingsAdvancedNote")
            note.setProperty("qcsRole", "muted")
            note.setWordWrap(True)
            col.addWidget(note)
        col.addStretch(1)
        self.scroll.setWidget(body)  # 換上新的，舊的由 QScrollArea 回收
        self.body = body

    @staticmethod
    def _heading(text: str) -> QLabel:
        label = QLabel(text)
        label.setProperty("qcsRole", "muted")
        return label
