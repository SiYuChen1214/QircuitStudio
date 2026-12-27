"""程式碼面板：OpenQASM 3／2（可以直接編輯，電路圖跟著更新）與即時產生的 Qiskit 程式碼（唯讀）。

QASM 編輯的做法（D3：QASM 雙向、Qiskit 程式碼單向）：
- 打字時不馬上套用（打到一半一定讀不懂），停手約 0.5 秒才解析；
- 解析成功 → 用「套用 OpenQASM」編輯取代電路（可以 Ctrl+Z 復原）；
- 讀不懂 → 只顯示原因，電路維持原樣，你的文字也不會被覆蓋；
- 電路從別的地方改變（拖閘、復原）時，才用電路重新產生文字。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QTimer
from PySide6.QtGui import QColor, QKeySequence, QTextCursor, QTextFormat
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.project import import_qasm_text
from qcs.app.run_record import script_text
from qcs.core.io.codegen import generate_qiskit_circuit_code
from qcs.core.io.codegen import operation_lines as qiskit_operation_lines
from qcs.core.io.qasm import QasmError, operation_lines, to_qasm2, to_qasm3
from qcs.core.messages import lmsg
from qcs.core.model import CircuitModel
from qcs.gui.motion import motion_tabs
from qcs.gui.widgets.copy_feedback import flash_copied
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.styling import repolish
from qcs.gui.widgets.syntax import CodeHighlighter

APPLY_DELAY_MS = 500  # 停止打字多久之後才解析


def qiskit_code(ctx: AppContext) -> str:
    return script_text(ctx)


def qiskit_circuit_code(ctx: AppContext) -> str:
    return generate_qiskit_circuit_code(ctx.document.model)


def qasm_code(ctx: AppContext) -> str:
    return to_qasm3(ctx.document.model)


def qasm2_code(ctx: AppContext) -> str:
    return to_qasm2(ctx.document.model)


EDITOR_MIN_HEIGHT = 56  # 程式碼框最矮的高度：約三行字


class _CodeEdit(QPlainTextEdit):
    def event(self, event: QEvent) -> bool:
        """Ctrl+A 選取的是文字，選了文字時 Ctrl+C 複製的也是文字。唯讀的編輯器 Qt 不會先留住這兩個
        按鍵，會給電路的「全選」和「複製閘」接走。沒有選取文字時，Ctrl+C 照舊複製閘。"""
        if event.type() == QEvent.Type.ShortcutOverride and (
            event.matches(QKeySequence.StandardKey.SelectAll)
            or (event.matches(QKeySequence.StandardKey.Copy) and self.textCursor().hasSelection())
        ):
            event.accept()
            return True
        return super().event(event)

    def resizeEvent(self, event) -> None:
        """底下出現訊息時框會變矮，原本看得到的游標那一行不能跟著被切掉。
        使用者自己捲去看別行時不動，免得畫面突然跳走。"""
        in_view = QRect(QPoint(0, 0), event.oldSize()).contains(self.cursorRect())
        super().resizeEvent(event)
        if in_view:
            self.ensureCursorVisible()


class CodePanel(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("CodePanel")
        self.ctx = ctx
        ctx.services["code_panel"] = self
        self._programmatic = False  # 程式自己改文字時，不要當成使用者打字
        self._applying = False  # 這次電路變更是我們自己套用 QASM 造成的
        # 每個編輯器「和電路一致的文字」：程式放進去的，或使用者寫的、已經套用的。換主題時語法上色會
        # 重畫格式、編輯器照樣發出 textChanged，但文字沒變：拿這份比對，才不會當成使用者改了 QASM
        self._shown: dict[int, str] = {}
        # 寫出這份 OpenQASM 3 文字的電路。使用者改完套用後，文字不會重新產生：h、t 寫成 h_0、t_1，
        # 剪下 h 那一行後 t 還是 t_1，照剪完的電路對照卻是 t_0。所以名稱都照這個電路換回來
        self._written_from = ctx.document.model.snapshot()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        motion_tabs(self.tabs, ctx)
        self.qasm_edit = self._editor(editable=True)  # OpenQASM 3
        self.qasm2_edit = self._editor(editable=True)
        self.qiskit_circuit_edit = self._editor(editable=False)  # 只有電路（簡短）
        self.qiskit_edit = self._editor(editable=False)  # 完整可執行腳本
        # 語法上色（顏色取自設計權杖，換主題時跟著換）
        tokens = self._tokens()
        self._highlighters = [
            CodeHighlighter(self.qasm_edit.document(), "qasm", tokens),
            CodeHighlighter(self.qasm2_edit.document(), "qasm", tokens),
            CodeHighlighter(self.qiskit_circuit_edit.document(), "python", tokens),
            CodeHighlighter(self.qiskit_edit.document(), "python", tokens),
        ]
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(lambda _t: self._retheme())
        self.tabs.addTab(self.qasm_edit, ctx.tr("code.tab.qasm3"))
        self.tabs.addTab(self.qasm2_edit, ctx.tr("code.tab.qasm2"))
        self.tabs.addTab(self.qiskit_circuit_edit, ctx.tr("code.tab.qiskit_circuit"))
        self.tabs.addTab(self.qiskit_edit, ctx.tr("code.tab.qiskit"))
        # 三種語言用下拉選單切換；分頁列藏起來（面板窄的時候，分頁文字會被截斷）
        self.tabs.tabBar().hide()
        self.language = QComboBox()
        self.language.setObjectName("CodeLanguage")
        for i in range(self.tabs.count()):
            self.language.addItem(self.tabs.tabText(i))
        self.language.currentIndexChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.language.setCurrentIndex)
        layout.addWidget(self.language)
        # 程式碼框可以縮得很矮（框裡自己會捲動），面板的最小高度才不會被它撐大：
        # 1280×720 的視窗裡，右欄上半只有約 190 px，原本「展開」「複製」被推到可見範圍外
        self.tabs.setMinimumHeight(EDITOR_MIN_HEIGHT)
        layout.addWidget(self.tabs, 1)

        self.message = QLabel(ctx.tr("code.qasm.hint"))
        self.message.setObjectName("QasmMessage")
        self.message.setProperty("qcsRole", "muted")
        self.message.setWordWrap(True)
        self.message.hide()
        layout.addWidget(self.message)

        row = QHBoxLayout()
        self.copy_button = QPushButton(ctx.tr("code.copy"))
        self.copy_button.clicked.connect(self.copy_current)
        self.tabs.currentChanged.connect(self._sync_buttons)
        self.save_button = QPushButton(ctx.tr("code.save"))
        self.save_button.setObjectName("CodeSave")
        self.save_button.setToolTip(ctx.tr("code.save.tip"))
        self.save_button.clicked.connect(lambda: ctx.run_command("file.export_script"))
        self.expand_button = QPushButton(ctx.tr("code.expand"))
        self.expand_button.setObjectName("CodeExpand")
        self.expand_button.setToolTip(ctx.tr("code.expand.tip"))
        self.expand_button.clicked.connect(lambda: ctx.run_command("view.toggle_code_max"))
        row.addStretch(1)
        row.addWidget(self.expand_button)
        row.addWidget(self.save_button)
        row.addWidget(self.copy_button)
        layout.addLayout(row)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(APPLY_DELAY_MS)
        self._timer.timeout.connect(self.apply_pending)
        self._source: QPlainTextEdit | None = None  # 使用者改過、還沒套用成功的編輯器
        for edit in (self.qasm_edit, self.qasm2_edit):
            edit.textChanged.connect(lambda e=edit: self._on_user_text(e))

        # 選取的閘 ↔ 程式碼對應的那一行
        self._syncing = False
        ctx.selection.changed.connect(self.highlight_selection)
        for edit in (self.qasm_edit, self.qasm2_edit, self.qiskit_circuit_edit, self.qiskit_edit):
            edit.cursorPositionChanged.connect(lambda e=edit: self._select_from_cursor(e))
        self._document_revision = ctx.document.revision
        ctx.document.changed.connect(self._on_document_changed)
        ctx.settings.changed.connect(
            lambda k: self._refresh_script() if k.startswith("sim.") else None
        )
        ctx.qiskit_ready_changed.connect(self.refresh)
        # 開著隨機種子時，每次執行的種子都不同：腳本要換成畫面上這筆結果真正用的那一個
        ctx.results.sample_result_changed.connect(self._refresh_script)
        self.refresh()

    def heightForWidth(self, width: int) -> int:
        """外層的捲動區照這個決定面板多高。有訊息時，Qt 預設照程式碼框的建議高度算，
        訊息和按鈕就在畫面外；程式碼框自己會捲動，答最少要多高就好。"""
        return self.layout().minimumHeightForWidth(width)

    def _tokens(self) -> dict:
        from qcs.app.style.tokens import build_tokens

        theme = self.ctx.services.get("theme")
        return theme.tokens if theme is not None and theme.tokens else build_tokens("dark")

    def _retheme(self) -> None:
        tokens = self._tokens()
        for highlighter in self._highlighters:
            highlighter.set_tokens(tokens)
        self.highlight_selection()

    def _editor(self, *, editable: bool) -> QPlainTextEdit:
        edit = _CodeEdit()
        edit.setReadOnly(not editable)
        edit.setProperty("qcsRole", "code")
        edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        # 程式碼比框長的時候，底緣淡出提示還可以往下捲（框有自己的玻璃底色，要取樣實際顏色）
        edit.fade = ScrollFade(edit, self.ctx, match_background=True)
        return edit

    # ── 電路 → 文字 ────────────────────────────────────
    def _set_text(self, edit: QPlainTextEdit, text: str) -> None:
        self._shown[id(edit)] = text
        if edit.toPlainText() == text:
            return
        self._programmatic = True
        try:
            edit.setPlainText(text)
            self._apply_line_height(edit)  # 改格式也會觸發 textChanged，要在「程式自己改」的範圍內
        finally:
            self._programmatic = False

    @staticmethod
    def _apply_line_height(edit: QPlainTextEdit) -> None:
        """行高＝字級的 1.5 倍（程式碼讀起來比較不擠）。"""
        from PySide6.QtGui import QTextBlockFormat

        cursor = QTextCursor(edit.document())
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(150, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor.mergeBlockFormat(fmt)

    def _on_document_changed(self, revision: int) -> None:
        if revision == self._document_revision:
            # 電路沒有變（存檔、改斷點）：QASM 文字留著。停用外掛也走到這裡，完整腳本列的閘名會變
            self._refresh_script()
            return
        self._document_revision = revision
        self._timer.stop()  # 電路已經變了，等著套用的舊文字作廢
        self.refresh()

    def refresh(self) -> None:
        self._set_text(self.qiskit_circuit_edit, qiskit_circuit_code(self.ctx))
        ready = self.ctx.qiskit_ready
        self._sync_buttons()
        for edit in (self.qasm_edit, self.qasm2_edit):
            edit.setReadOnly(not ready)  # Qiskit 還沒載入完，沒辦法解析，先不給編輯
        if not ready:
            # 完整腳本會向 Aer 查詢支援的閘；只有電路的版本不需要等。
            for edit in (self.qasm_edit, self.qasm2_edit, self.qiskit_edit):
                self._set_text(edit, self.ctx.tr("code.loading"))
            return
        self._set_text(self.qiskit_edit, qiskit_code(self.ctx))
        skip = self._source if self._applying else None  # 剛套用的那份文字保持使用者寫的樣子
        if skip is not self.qasm_edit:
            self._written_from = self.ctx.document.model.snapshot()
        for edit, make in ((self.qasm_edit, qasm_code), (self.qasm2_edit, qasm2_code)):
            if edit is skip:
                continue
            try:
                self._set_text(edit, make(self.ctx))
            except QasmError as exc:  # 例如電路含有該版本 QASM 寫不出來的閘
                self._set_text(edit, f"// {exc}")
        if not self._applying:
            self._show_message(self.ctx.tr("code.qasm.hint"), error=False)
        self.highlight_selection()

    def _refresh_script(self) -> None:
        """電路沒有變，只更新完整腳本：種子、模擬設定、閘名都寫在裡面。使用者可能正在另一格打
        QASM，其他編輯器一律不碰。"""
        if not self.ctx.qiskit_ready:
            return
        edit = self.qiskit_edit
        bars = (edit.verticalScrollBar(), edit.horizontalScrollBar())
        positions = [bar.value() for bar in bars]
        self._set_text(edit, qiskit_code(self.ctx))
        self._highlight((edit,))
        for bar, position in zip(bars, positions, strict=True):
            bar.setValue(position)  # 只差幾行，正在看的地方不要跳回開頭

    # ── 選取的閘 ↔ 程式碼的那一行 ───────────────────────
    def _line_map(self, edit: QPlainTextEdit) -> dict[int, tuple[int, ...]] | None:
        """每個閘對應這份文字的哪幾行。QASM 一個閘一行；Qiskit 程式碼有條件的閘是兩行。"""
        model, text = self.ctx.document.model, edit.toPlainText()
        if edit is self.qiskit_edit or edit is self.qiskit_circuit_edit:
            return qiskit_operation_lines(model, text) or None
        mapping = operation_lines(model, text)
        return None if mapping is None else {op_id: (line,) for op_id, line in mapping.items()}

    def highlight_selection(self) -> None:
        """選中的閘，在每一份程式碼裡把對應那一行標起來並捲到看得到的位置。"""
        self._highlight(
            (self.qasm_edit, self.qasm2_edit, self.qiskit_circuit_edit, self.qiskit_edit)
        )

    def _highlight(self, edits: tuple[QPlainTextEdit, ...]) -> None:
        theme = self.ctx.services.get("theme")
        color = (
            QColor(theme.tokens["color.accent-container"])
            if theme and theme.tokens
            else QColor("#443366")
        )
        selected = self.ctx.selection.ids
        for edit in edits:
            extras = []
            mapping = self._line_map(edit) if selected else None
            first = None
            if mapping:
                block = edit.document()
                for op_id in sorted(selected):
                    for line in mapping.get(op_id, ()):
                        cursor = QTextCursor(block.findBlockByNumber(line))
                        sel = QTextEdit.ExtraSelection()
                        sel.cursor = cursor
                        sel.format.setBackground(color)
                        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
                        extras.append(sel)
                        first = first if first is not None else cursor
            edit.setExtraSelections(extras)
            if first is not None and not self._keeps_cursor(edit, extras):
                self._syncing = True
                try:
                    edit.setTextCursor(first)
                    edit.ensureCursorVisible()
                finally:
                    self._syncing = False

    def _keeps_cursor(self, edit: QPlainTextEdit, marked: list[QTextEdit.ExtraSelection]) -> bool:
        """正在用的編輯器，游標本來就在那個閘的行上時不移動，不然接下來打的字會插到行首。"""
        focus = QApplication.focusWidget()
        if focus is None or isinstance(focus.window(), QDialog):
            # 暫時切到別的程式，或開著命令面板、設定：回來時焦點會在這個視窗原本的地方，接著打
            focus = edit.window().focusWidget()
        if focus is not edit:
            return False
        if self._applying and edit is self._source:
            return True  # 剛套用的就是他打的字：貼上好幾行或刪掉一行之後，選取的閘可能在別的行
        line = edit.textCursor().blockNumber()
        return any(sel.cursor.blockNumber() == line for sel in marked)

    def _select_from_cursor(self, edit: QPlainTextEdit) -> None:
        """在程式碼裡點到某一行，電路上對應的閘跟著被選取。"""
        if self._syncing or self._programmatic or not edit.hasFocus():
            return
        mapping = self._line_map(edit)
        if not mapping:
            return
        cursor = edit.textCursor()
        line = cursor.blockNumber()
        ids = {op_id for op_id, lines in mapping.items() if line in lines}
        if cursor.anchor() == 0 and cursor.atEnd():
            ids = set()  # 全選文字時游標只是停在最後一行，不是點到那一行的閘
        self._syncing = True
        try:
            self.ctx.selection.set(ids)
        finally:
            self._syncing = False

    # ── 文字 → 電路 ────────────────────────────────────
    def _on_user_text(self, edit: QPlainTextEdit) -> None:
        if self._programmatic or edit.isReadOnly():
            return
        if edit.toPlainText() == self._shown.get(id(edit)):
            # 只有格式變了（例如換主題重新上色），或使用者把打的字又刪掉了：沒有東西要套用
            if edit is self._source:
                self._source = None
                self._timer.stop()
                self._show_message(self.ctx.tr("code.qasm.hint"), error=False)
            return
        self._source = edit
        self._timer.start()

    def flush_pending(self) -> bool:
        """有尚未套用的 QASM 編輯時立刻同步套用（存檔、執行、關閉視窗前呼叫）。

        回傳 True 表示沒有待套用內容或已套用成功；語法錯誤時保留使用者文字並回傳 False。
        """
        if not self._timer.isActive():
            return True
        self._timer.stop()
        return self.apply_pending()

    def apply_pending(self) -> bool:
        """把使用者編輯的 QASM 套用到電路。測試可以直接呼叫，不必等計時器。"""
        edit = self._source
        if edit is None or edit.isReadOnly():
            return True
        text = edit.toPlainText()
        written_from = CircuitModel.from_snapshot(self._written_from)
        self._applying = True
        try:
            warnings = import_qasm_text(self.ctx, text, written_from)
        except QasmError as exc:
            self._show_message(self.ctx.tr("code.qasm.error", message=str(exc)), error=True)
            return False
        finally:
            self._applying = False
        self._source = None
        self._shown[id(edit)] = text  # 之後刪回原本產生的文字，也是一次編輯
        if warnings:
            self._show_message(
                self.ctx.tr(
                    "code.qasm.warning", warnings=lmsg("gui.file_actions.01").join(warnings)
                ),
                error=False,
            )
        else:
            self._show_message(self.ctx.tr("code.qasm.applied"), error=False)
        return True

    def _show_message(self, text: str, *, error: bool) -> None:
        self.message.setText(text)
        self.message.setVisible(
            text != self.ctx.tr("code.qasm.hint")
        )  # 平常的說明文字不顯示，只顯示錯誤與套用結果
        self.message.setProperty("qcsRole", "warning" if error else "muted")
        repolish(self.message)

    # ── 複製 ───────────────────────────────────────────
    def current_text(self) -> str:
        return self.tabs.currentWidget().toPlainText()  # type: ignore[union-attr]

    def _sync_buttons(self, *_index: int) -> None:
        current = self.tabs.currentWidget()
        self.copy_button.setEnabled(self.ctx.qiskit_ready or current is self.qiskit_circuit_edit)
        # 存的一定是完整腳本：看著 QASM 時擺出這顆按鈕，會以為存的是眼前那一份
        self.save_button.setVisible(current is self.qiskit_edit)
        self.save_button.setEnabled(self.ctx.qiskit_ready)

    def copy_current(self) -> None:
        if not self.copy_button.isEnabled():
            return
        QApplication.clipboard().setText(self.current_text())
        flash_copied(self.copy_button, self.ctx)
