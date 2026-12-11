"""設定視窗：由設定的 schema（SettingSpec）自動產生，可以搜尋，進階設定預設收起來。

內建與外掛的設定用同一套 SettingSpec，所以外掛註冊的設定也會自動出現在這裡（標示來源外掛）。
搜尋規則在 app/settings_search.py（不需要 Qt、有單獨的測試）。
改了就立即生效並存檔（和外觀設定一致），不需要「確定」按鈕。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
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
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.settings import SettingSpec, validate_value
from qcs.app.settings_search import SettingsPage, choice_label, search, sections
from qcs.gui.metrics import SETTINGS_COLOR_FIELD_MAX_WIDTH, SETTINGS_SWATCH_SIZE, space
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets.field_state import set_field_state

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


class SettingRow(QFrame):
    """一項設定：標題、說明、編輯器、還原預設。編輯器依型別產生。"""

    def __init__(self, ctx: AppContext, spec: SettingSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self.spec = ctx, spec
        self.setObjectName("SettingRow")
        self.setProperty("settingId", spec.id)
        self.editor: QWidget | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, space(self.ctx, 1.5), 0, space(self.ctx, 1.5))
        outer.setSpacing(space(self.ctx, 1))

        head = QHBoxLayout()
        title = QLabel(ctx.tr(spec.title_key))
        title.setObjectName("SettingTitle")
        title.setProperty("qcsRole", "title")
        head.addWidget(title)
        if spec.requires_restart:
            badge = QLabel(ctx.tr("settings.restart"))
            badge.setProperty("qcsRole", "muted")
            head.addWidget(badge)
        if spec.owner != "builtin":
            badge = QLabel(ctx.tr("settings.owner", owner=spec.owner))
            badge.setProperty("qcsRole", "muted")
            head.addWidget(badge)
        head.addStretch(1)
        self.reset_button = QPushButton(ctx.tr("settings.reset"))
        self.reset_button.setObjectName("SettingReset")
        self.reset_button.setFlat(True)
        self.reset_button.clicked.connect(self._reset)
        head.addWidget(self.reset_button)
        outer.addLayout(head)

        if spec.description_key:
            desc = QLabel(ctx.tr(spec.description_key))
            desc.setWordWrap(True)
            desc.setProperty("qcsRole", "muted")
            outer.addWidget(desc)

        self.error = QLabel("")
        self.error.setObjectName("SettingError")
        self.error.setProperty("qcsRole", "error")  # 和打錯那一格的紅框同色
        self.error.setWordWrap(True)
        self.error.hide()

        self._build_editor(outer)
        outer.addWidget(self.error)
        self.sync()

    # ── 編輯器 ─────────────────────────────────────────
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
            spin = QSpinBox()
            spin.setRange(
                INT_MIN if spec.minimum is None else int(spec.minimum),
                INT_MAX if spec.maximum is None else int(spec.maximum),
            )
            spin.setKeyboardTracking(False)  # 打「4096」不要每打一個數字就生效一次
            spin.valueChanged.connect(self._commit)
            self.editor = spin
        elif spec.type == "float":
            dspin = QDoubleSpinBox()
            dspin.setDecimals(6)
            dspin.setRange(
                -1e12 if spec.minimum is None else float(spec.minimum),
                1e12 if spec.maximum is None else float(spec.maximum),
            )
            dspin.setSingleStep(0.001)
            dspin.setKeyboardTracking(False)
            dspin.valueChanged.connect(self._commit)
            self.editor = dspin
        elif spec.type == "enum":
            combo = QComboBox()
            for choice in spec.choices or ():
                combo.addItem(choice_label(ctx, spec, choice), choice)
            combo.currentIndexChanged.connect(self._commit)
            self.editor = combo
        elif spec.type == "color":
            self.swatch = QLabel()
            self.swatch.setFixedSize(SETTINGS_SWATCH_SIZE, SETTINGS_SWATCH_SIZE)
            row.addWidget(self.swatch)
            line = QLineEdit()
            line.setPlaceholderText(ctx.tr("settings.color.auto"))
            line.setMaximumWidth(SETTINGS_COLOR_FIELD_MAX_WIDTH)
            line.textChanged.connect(self._check_typing)
            line.editingFinished.connect(self._commit)
            self.editor = line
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
        row.addWidget(self.editor, 1 if isinstance(self.editor, QLineEdit) else 0)
        row.addStretch(1 if not isinstance(self.editor, QLineEdit) else 0)
        layout.addLayout(row)

    # ── 值 ↔ 編輯器 ────────────────────────────────────
    def sync(self) -> None:
        """依目前的設定值更新編輯器（不觸發寫回）。"""
        value = self.ctx.settings.get(self.spec.id)
        self.reset_button.setEnabled(value != self.spec.default)
        editor = self.editor
        if editor is None or self.spec.page:
            return
        editor.blockSignals(True)
        try:
            if isinstance(editor, QCheckBox):
                editor.setChecked(bool(value))
            elif isinstance(editor, QSpinBox | QDoubleSpinBox):
                editor.setValue(value)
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
        pix = QPixmap(22, 22)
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
        value = self._current()
        spec = self.spec
        if spec.type == "color" and value == "":
            self._reset()  # 清空色碼＝回到自動
            return
        try:
            self.ctx.settings.set(spec.id, value)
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
        self.ctx.settings.reset(self.spec.id)
        self.error.hide()
        self.sync()

    def _pick_color(self) -> None:
        current = self.ctx.settings.get(self.spec.id)
        color = QColorDialog.getColor(QColor(current) if current else QColor("#0066cc"), self)
        if color.isValid():
            assert isinstance(self.editor, QLineEdit)
            self.editor.setText(color.name())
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
        row = self.rows.get(key)
        if row is not None:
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
        label.setProperty("qcsRole", "heading")
        return label
