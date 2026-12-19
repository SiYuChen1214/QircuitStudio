"""第一次啟動的介面選擇。關閉或按 Esc 保留完整模式。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QWidget

from qcs.app.context import AppContext
from qcs.gui.metrics import space
from qcs.gui.motion import MotionDialog


class FirstRunDialog(MotionDialog):
    def __init__(self, ctx: AppContext, parent: QWidget) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("FirstRunDialog")
        self.setWindowTitle(ctx.tr("app.name"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(self.fontMetrics().horizontalAdvance("M") * 38)

        grid = QGridLayout(self)
        margin = space(ctx, 5)
        grid.setContentsMargins(margin, margin, margin, margin)
        grid.setSpacing(space(ctx, 4))
        title = QLabel(ctx.tr("first_run.title"))
        title.setProperty("qcsRole", "heading")
        grid.addWidget(title, 0, 0, 1, 2)
        for row, mode in enumerate(("beginner", "research"), start=1):
            button = QPushButton(ctx.tr(f"ui.mode.{mode}"))
            button.setObjectName(f"FirstRun_{mode}")
            label = QLabel(ctx.tr(f"first_run.{mode}"))
            label.setWordWrap(True)
            button.setAccessibleDescription(label.text())
            if mode == "beginner":
                button.setProperty("qcsVariant", "primary")
                button.setDefault(True)
            button.clicked.connect(lambda _checked=False, key=mode: self._choose(key))
            grid.addWidget(button, row, 0)
            grid.addWidget(label, row, 1)
        hint = QLabel(ctx.tr("first_run.hint"))
        hint.setProperty("qcsRole", "muted")
        hint.setWordWrap(True)
        grid.addWidget(hint, 3, 0, 1, 2)
        grid.setColumnStretch(1, 1)

    def _choose(self, mode: str) -> None:
        if self.ctx.run_command(f"ui.mode.{mode}"):
            self.accept()
