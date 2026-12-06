"""指定量子位元：選一個閘後，用下拉選單決定每個位置接到哪一條線。

和右鍵選單用同一份邏輯（app/qubit_slots）；這個對話框一次可以改好幾個位置，
按「套用」只產生一次編輯（一次 Undo 就全部回來）。
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.edits import AssignQubits
from qcs.app.qubit_slots import available_qubits, qubit_slots
from qcs.gui.motion import MotionDialog


class AssignQubitsDialog(MotionDialog):
    def __init__(self, ctx: AppContext, op_id: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self.op_id = ctx, op_id
        self.setObjectName("AssignQubitsDialog")
        self.setWindowTitle(ctx.tr("assign.dialog.title"))
        model = ctx.document.model
        op = model.operations[model.index_of(op_id)]
        layout = QVBoxLayout(self)
        intro = QLabel(ctx.tr("assign.dialog.intro"))
        intro.setWordWrap(True)
        intro.setProperty("qcsRole", "muted")
        layout.addWidget(intro)
        form = QFormLayout()
        self.boxes: dict[int, QComboBox] = {}
        for slot in qubit_slots(model, op):
            box = QComboBox()
            box.setObjectName(f"AssignSlot{slot.index}")
            for qubit, selectable in available_qubits(model, op, slot):
                box.addItem(model.qubit_label(qubit), qubit)
                if not selectable:  # 這條線已被這個閘的其他位置使用：灰掉
                    item = box.model().item(box.count() - 1)
                    item.setEnabled(False)
                    item.setToolTip(ctx.tr("assign.taken"))
            box.setCurrentIndex(box.findData(slot.qubit))
            self.boxes[slot.index] = box
            form.addRow(ctx.tr(slot.title_key, n=slot.number), box)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ctx.tr("assign.dialog.apply"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            ctx.tr("template.dialog.close")
        )
        buttons.accepted.connect(self.apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply(self) -> None:
        model = self.ctx.document.model
        op = model.operations[model.index_of(self.op_id)]
        changes = {
            index: int(box.currentData())
            for index, box in self.boxes.items()
            if int(box.currentData()) != op.qubits[index]
        }
        if changes:
            try:
                self.ctx.document.execute(AssignQubits(self.op_id, changes))
            except ValueError as exc:
                self.ctx.report_error("gate.assign_qubits", exc)
                return
        self.accept()
