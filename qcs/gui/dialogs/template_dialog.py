"""範本庫對話框：左邊挑範本，右邊看原理說明、設定參數（位元數、目標…），按「載入」。

載入是一個編輯命令（LoadTemplate），可以用 Ctrl+Z 復原。使用者自己存的範本也在這裡，可以刪除。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.core.messages import lmsg
from qcs.core.templates import TEMPLATES, Template
from qcs.core.templates.user import USER_OWNER, delete_user_template
from qcs.gui.metrics import TEMPLATE_LIST_MAX_WIDTH, TEMPLATE_LIST_MIN_WIDTH
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets import hold_confirm
from qcs.gui.widgets.strict_spin import StrictSpinBox

GROUPS = ("basic", "algorithm", "user")


def template_title(ctx: AppContext, template: Template) -> str:
    if template.title_literal:
        return template.title_literal
    for key in (f"template.{template.id}.title", f"cmd.template.load.{template.id}"):
        if ctx.catalog.has(key):
            return ctx.tr(key)
    return template.id


class TemplateDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("TemplateDialog")
        self.setWindowTitle(ctx.tr("template.dialog.title"))
        self.resize(760, 460)
        self.widgets: dict[str, QSpinBox | QComboBox] = {}

        root = QHBoxLayout(self)
        self.list = QListWidget()
        self.list.setObjectName("TemplateList")
        self.list.setMinimumWidth(TEMPLATE_LIST_MIN_WIDTH)
        self.list.currentItemChanged.connect(lambda *_: self._show_current())
        root.addWidget(self.list)

        right = QVBoxLayout()
        root.addLayout(right, 1)
        self.title = QLabel("")
        self.title.setProperty("qcsRole", "title")
        self.desc = QLabel("")
        self.desc.setObjectName("TemplateDesc")
        self.desc.setWordWrap(True)
        self.desc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.message = QLabel("")
        self.message.setObjectName("TemplateMessage")
        self.message.setWordWrap(True)
        self.message.setProperty("qcsRole", "muted")
        right.addWidget(self.title)
        right.addWidget(self.desc, 1)
        right.addWidget(self.form_host)
        # 載入範本不會改實驗設定：把這件事和目前的設定、建議的基底寫在這裡
        self.note = QLabel("")
        self.note.setObjectName("TemplateNote")
        self.note.setWordWrap(True)
        self.note.setProperty("qcsRole", "muted")
        right.addWidget(self.note)
        right.addWidget(self.message)
        row = QHBoxLayout()
        self.delete_button = QPushButton(ctx.tr("template.dialog.delete"))
        self.delete_button.setObjectName("TemplateDelete")
        self.delete_button.clicked.connect(self.delete_current)
        self.load_button = QPushButton(ctx.tr("template.dialog.load"))
        self.load_button.setObjectName("TemplateLoad")
        self.load_button.setProperty("qcsVariant", "primary")
        self.load_button.clicked.connect(self.load_current)
        close = QPushButton(ctx.tr("template.dialog.close"))
        close.clicked.connect(self.close)
        row.addWidget(self.delete_button)
        row.addStretch(1)
        row.addWidget(close)
        row.addWidget(self.load_button)
        right.addLayout(row)

        self.fill_list()

    # ── 清單 ───────────────────────────────────────
    def fill_list(self, select: str | None = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        first: QListWidgetItem | None = None
        chosen: QListWidgetItem | None = None
        for group in GROUPS:
            members = [t for t in TEMPLATES if t.group == group]
            if not members:
                continue
            header = QListWidgetItem(self.ctx.tr(f"template.group.{group}"))
            header.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(header)
            for t in members:
                item = QListWidgetItem(
                    lmsg("gui.dialogs.template_dialog.01") + template_title(self.ctx, t)
                )
                item.setData(Qt.ItemDataRole.UserRole, t.id)
                self.list.addItem(item)
                first = first or item
                if t.id == select:
                    chosen = item
        self.list.blockSignals(False)
        # 放得下最長的名稱：名稱比清單寬時，選取框右邊的圓角會被切掉
        self.list.ensurePolished()
        needed = self.list.sizeHintForColumn(0) + 2 * self.list.frameWidth()
        self.list.setMinimumWidth(
            max(TEMPLATE_LIST_MIN_WIDTH, min(needed, TEMPLATE_LIST_MAX_WIDTH))
        )
        self.list.setCurrentItem(chosen or first)
        self._show_current()

    def current_template(self) -> Template | None:
        item = self.list.currentItem()
        if item is None:
            return None
        return TEMPLATES.get(item.data(Qt.ItemDataRole.UserRole) or "")

    def _show_current(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        self.widgets.clear()
        self.message.setText("")
        template = self.current_template()
        self.load_button.setEnabled(template is not None)
        self.delete_button.setVisible(template is not None and template.owner == USER_OWNER)
        if template is None:
            self.title.setText("")
            self.desc.setText(self.ctx.tr("template.dialog.empty"))
            self.note.setText("")
            return
        self.note.setText(self._note_for(template))
        self.title.setText(template_title(self.ctx, template))
        key = f"template.{template.id}.desc"
        if self.ctx.catalog.has(key):
            self.desc.setText(self.ctx.tr(key))
        elif template.owner == USER_OWNER:
            self.desc.setText(self.ctx.tr("template.user.desc", qubits=template.num_qubits))
        else:
            self.desc.setText("")
        for p in template.params:
            label = self.ctx.tr(f"template.param.{p.id}")
            if p.choices:
                box = QComboBox()
                box.setObjectName(f"TemplateParam_{p.id}")
                for value in p.choices:
                    box.addItem(self.ctx.tr(f"template.param.{p.id}.{value}"), value)
                box.setCurrentIndex(p.choices.index(p.default))
                self.widgets[p.id] = box
                self.form.addRow(label, box)
            else:
                spin = StrictSpinBox()
                spin.setObjectName(f"TemplateParam_{p.id}")
                spin.setRange(p.minimum, p.maximum)
                spin.setValue(p.default)
                self.widgets[p.id] = spin
                self.form.addRow(label, spin)

    def _note_for(self, template: Template) -> str:
        tr, s = self.ctx.tr, self.ctx.settings
        noise = tr(
            "template.dialog.note.noise_on"
            if s.get("sim.noise_enabled")
            else "template.dialog.note.noise_off"
        )
        basis = tr("template.dialog.note.basis", basis=template.basis) if template.basis else ""
        return tr(
            "template.dialog.note", noise=noise, shots=s.get("sim.shots"), basis=basis
        ).strip()

    def values(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for key, widget in self.widgets.items():
            out[key] = (
                int(widget.currentData()) if isinstance(widget, QComboBox) else widget.value()
            )
        return out

    # ── 動作 ───────────────────────────────────────
    def load_current(self) -> bool:
        template = self.current_template()
        if template is None:
            return False
        try:
            template.build(self.values())  # 先檢查（例如目標超出範圍），錯了就留在對話框說明
        except ValueError as exc:
            self.message.setText(str(exc))
            return False
        self.ctx.load_template(template.id, self.values())
        self.accept()
        return True

    def delete_current(self) -> None:
        template = self.current_template()
        if template is None or template.owner != USER_OWNER:
            return
        if not hold_confirm.confirm_hold(
            self.ctx,
            self,
            self.ctx.tr("template.dialog.delete"),
            self.ctx.tr("template.dialog.confirm_delete", name=template_title(self.ctx, template)),
            self.ctx.tr("hold.action.delete"),
        ):
            return
        try:
            delete_user_template(self.ctx.paths.templates_dir, template.id)
        except (OSError, ValueError) as exc:
            self.message.setText(str(exc))
            return
        self.fill_list()
