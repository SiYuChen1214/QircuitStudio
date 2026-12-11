"""結果面板上方的「狀態列」：這張圖現在看的是哪個狀態。

一排小標籤：步驟（最後結果／逐步檢視第 k／N 步）、態的來源（理想／含雜訊）、測量基底（Z／X），
有哪幾個依面板而定。逐步檢視正在同步（StepInspector.override() 不是 None）時，步驟標籤換成醒目的
底色，旁邊多一個「回到最後結果」按鈕（走命令 inspect.release，才能自訂快捷鍵）。

為什麼永遠顯示、不是只有同步時才出現：實測有人跑完電路後打開狀態向量，看到的還是逐步檢視第 1 步的態，
沒注意到頂端的提示，以為結果是錯的。標籤一直在，要看什麼一眼就知道。
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from qcs.app.context import AppContext
from qcs.app.step_inspector import inspector_of
from qcs.gui.metrics import space

SourceFn = Callable[[], str | None]  # "ideal"／"noisy"／None（這個面板沒有這個概念）
BasisFn = Callable[[], str | None]  # "Z"／"X"／None


def make_chip(object_name: str) -> QLabel:
    chip = QLabel()
    chip.setObjectName(object_name)
    chip.setProperty("qcsRole", "chip")
    return chip


class StepBanner(QWidget):
    def __init__(
        self,
        ctx: AppContext,
        *,
        source: SourceFn | None = None,
        basis: BasisFn | None = None,
        sampled: bool = False,
    ) -> None:
        """source／basis：回傳目前選的值的函式（面板的選項會變，所以每次畫都重新問）。
        sampled：這個面板顯示的是「取樣結果」（直方圖），沒有「第幾步」的概念。"""
        super().__init__()
        self.setObjectName("StepBanner")
        self.ctx = ctx
        self._source, self._basis, self._sampled = source, basis, sampled
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(space(self.ctx, 1.5))
        self.step_chip = make_chip("StateChipStep")
        self.source_chip = make_chip("StateChipSource")
        self.basis_chip = make_chip("StateChipBasis")
        for chip in (self.step_chip, self.source_chip, self.basis_chip):
            layout.addWidget(chip)
        layout.addStretch(1)
        self.button = QPushButton(ctx.tr("inspect.banner.back"))
        self.button.setObjectName("StepBannerBack")
        self.button.clicked.connect(lambda _c=False: ctx.run_command("inspect.release"))
        layout.addWidget(self.button)
        self.inspector = inspector_of(ctx)
        # 面板比事件來源（app 層）早被銷毀時要取消連接
        disconnect = self.inspector.changed.connect(self.update_state)
        self.destroyed.connect(lambda *_a, d=disconnect: d())
        self.update_state()

    def update_state(self) -> None:
        tr = self.ctx.tr
        override = self.inspector.override()
        stepping = override is not None and not self._sampled
        if self._sampled:
            step_text = tr("state.step.sampled")
        elif override is not None:
            step_text = tr("state.step.at", step=override.step, total=override.total)
        else:
            step_text = tr("state.step.final")
        self.step_chip.setText(step_text)
        self._set_kind(self.step_chip, "step" if stepping else "")
        try:  # 面板還在建構中、選項控制項還沒建好：先當作沒有
            source = self._source() if self._source is not None else None
            basis = self._basis() if self._basis is not None else None
        except AttributeError:
            source = basis = None
        self.source_chip.setVisible(source is not None)
        if source is not None:
            self.source_chip.setText(tr(f"state.source.{source}"))
            self._set_kind(self.source_chip, "noisy" if source == "noisy" else "")
        self.basis_chip.setVisible(basis is not None)
        if basis is not None:
            self.basis_chip.setText(tr("state.basis", basis=basis))
        self.button.setVisible(stepping)

    @staticmethod
    def _set_kind(chip: QLabel, kind: str) -> None:
        """標籤的種類決定顏色（QSS 的 [qcsKind]）；屬性改了要重新套用樣式。"""
        if chip.property("qcsKind") != kind:
            chip.setProperty("qcsKind", kind)
            chip.style().unpolish(chip)
            chip.style().polish(chip)
