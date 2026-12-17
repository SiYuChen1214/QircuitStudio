"""新增矩陣閘：輸入名稱與么正矩陣，邊輸入邊檢查。"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.edits import CreateMatrixGate
from qcs.core import bitorder
from qcs.core.gates.custom import matrix_to_definition, parse_matrix, validate_name
from qcs.core.messages import lmsg
from qcs.gui.motion import MotionDialog


def _preview(matrix) -> str:
    """解析後的數值（確認 LaTeX 讀成你要的樣子）；太大就不顯示。"""
    if matrix.shape[0] > 4:
        return ""
    rows = [
        "  ".join(
            f"{z.real:.4g}{z.imag:+.4g}i" if abs(z.imag) > 1e-12 else f"{z.real:.4g}" for z in row
        )
        for row in matrix
    ]
    return "\n" + "\n".join(rows)


class MatrixGateDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("MatrixGateDialog")
        self.setWindowTitle(ctx.tr("matrix.title"))
        self.resize(520, 420)
        layout = QVBoxLayout(self)
        intro = QLabel(ctx.tr("matrix.intro"))
        intro.setWordWrap(True)
        intro.setProperty("qcsRole", "muted")
        layout.addWidget(intro)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setObjectName("MatrixName")
        self.name.setPlaceholderText("my_gate")
        form.addRow(ctx.tr("matrix.name"), self.name)
        layout.addLayout(form)
        self.text = QPlainTextEdit()
        self.text.setObjectName("MatrixText")
        self.text.setPlaceholderText(
            "\\begin{pmatrix} \\frac{1}{\\sqrt{2}} & \\frac{1}{\\sqrt{2}} \\\\ \\frac{1}{\\sqrt{2}} & -\\frac{1}{\\sqrt{2}} \\end{pmatrix}"
        )
        layout.addWidget(self.text, 1)
        self.status = QLabel("")
        self.status.setObjectName("MatrixStatus")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ctx.tr("matrix.create"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            ctx.tr("template.dialog.close")
        )
        self.buttons.accepted.connect(self.create)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.text.textChanged.connect(self.check)
        self.name.textChanged.connect(self.check)
        self.check()

    def check(self) -> bool:
        """回傳目前輸入是否可以建立；原因顯示在下方。"""
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        try:
            validate_name(self.name.text().strip())
            if self.name.text().strip() in self.ctx.document.model.definitions:
                raise ValueError(
                    lmsg("gui.dialogs.matrix_gate_dialog.01", strip=self.name.text().strip())
                )
            matrix = parse_matrix(self.text.toPlainText())
            definition = matrix_to_definition(matrix)
        except ValueError as exc:
            self.status.setText(str(exc))
            ok.setEnabled(False)
            return False
        self.status.setText(self.ctx.tr("matrix.ok", n=definition["num_qubits"]) + _preview(matrix))
        ok.setEnabled(True)
        return True

    def create(self) -> bool:
        if not self.check():
            return False
        self.ctx.document.execute(
            # 使用者依介面順序（最左邊是 q0）寫矩陣；存起來的是 Qiskit 慣例
            CreateMatrixGate(
                self.name.text(), bitorder.matrix(parse_matrix(self.text.toPlainText()))
            )
        )
        self.accept()
        return True
