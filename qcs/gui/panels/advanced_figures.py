"""進階圖表面板：用下拉選單切換階段 4 的六種圖（狀態向量的 LaTeX、Q-sphere、密度矩陣的城市圖、
Hinton 圖、Pauli 向量圖、么正矩陣）。

資料來源：
- 理想的純態：`ctx.results.statevector`（改電路就自動更新，D4）。
- 含雜訊的密度矩陣：`ctx.results.result.density_matrix`（按「執行」才有；城市圖、Hinton、Pauli 向量可以切換）。
- 么正矩陣：電路本身（≤ 5 位元，用 `qiskit.quantum_info.Operator`，不經過 Aer）。
圖太大（位元太多）或算不出來的時候，不畫圖，用白話說明為什麼、怎麼辦。
"""

from __future__ import annotations

from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.step_inspector import displayed_ideal, displayed_noisy
from qcs.core.analysis.info import AnalysisError
from qcs.core.messages import lmsg
from qcs.core.sim.channel import circuit_operator
from qcs.core.viz import quantum_plots as plots
from qcs.gui.metrics import RESULTS_FIGURE_MIN_HEIGHT
from qcs.gui.motion import MotionStackedLayout
from qcs.gui.panels.results import _ResultPanel, _unavailable_text, current_tokens
from qcs.gui.widgets.cards import Card, EmptyState
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.mpl_view import FigureView
from qcs.gui.widgets.result_status import status_row
from qcs.gui.widgets.rounded_tip import hide_tip, show_tip
from qcs.gui.widgets.step_banner import StepBanner

KINDS = ("ket", "qsphere", "city", "hinton", "paulivec", "unitary")
DENSITY_KINDS = ("city", "hinton", "paulivec")  # 可以切換「理想／含雜訊」的圖
LATEX_KINDS = ("ket", "unitary")  # 有 LaTeX 原始碼可以複製的圖


class AdvancedFiguresPanel(_ResultPanel):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx, "AdvancedFiguresPanel", uses_statevector=True)
        ctx.results.sample_result_changed.connect(
            lambda *_a: self.request_refresh()
        )  # 含雜訊的 ρ 在這裡來
        tr = ctx.tr
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="AdvancedFiguresCard")
        outer.addWidget(card)
        # 么正矩陣和「哪個態」無關（只看電路），其他圖看理想或含雜訊的態
        self.state_bar = StepBanner(ctx, source=self._state_source)
        card.body.addLayout(status_row(self.status_bar, self.state_bar))

        controls = QHBoxLayout()
        self.kind_box = QComboBox()
        self.kind_box.setObjectName("AdvancedKindBox")
        for kind in KINDS:
            self.kind_box.addItem(tr(f"results.adv.kind.{kind}"), kind)
        self.kind_box.currentIndexChanged.connect(lambda _i: self.refresh())
        controls.addWidget(self.kind_box)
        self.source = SegmentedControl(
            [("ideal", tr("results.adv.source.ideal")), ("noisy", tr("results.adv.source.noisy"))],
            "ideal",
        )
        self.source.setObjectName("AdvancedSource")
        self.source.changed.connect(lambda _k: self.refresh())
        controls.addWidget(self.source)
        self.style = SegmentedControl(
            [("rect", tr("results.adv.style.rect")), ("polar", tr("results.adv.style.polar"))],
            "rect",
        )
        self.style.setObjectName("AdvancedStyle")
        self.style.changed.connect(lambda _k: self.refresh())
        controls.addWidget(self.style)
        self.copy_button = QPushButton(tr("results.adv.copy_latex"))
        self.copy_button.setObjectName("AdvancedCopyLatex")
        self.copy_button.clicked.connect(self.copy_latex)
        controls.addWidget(self.copy_button)
        controls.addStretch(1)
        card.body.addLayout(controls)
        self.note = QLabel("")
        self.note.setObjectName("AdvancedNote")
        self.note.setProperty("qcsRole", "muted")
        self.note.setWordWrap(True)
        card.body.addWidget(self.note)

        host = QWidget()
        self.stack = MotionStackedLayout(host, ctx)
        self.empty = EmptyState(tr("results.empty.adv.title"), tr("results.empty.adv.body"))
        self.figure = FigureView()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.figure)
        card.body.addWidget(host, 1)
        self._fade_target = host
        self._latex = ""
        self.refresh()

    # ── 目前選的是哪一種 ───────────────────────────────
    @property
    def kind(self) -> str:
        return self.kind_box.currentData()

    def set_kind(self, kind: str) -> None:
        self.kind_box.setCurrentIndex(self.kind_box.findData(kind))

    # ── 重畫 ───────────────────────────────────────────
    def _density_source(self):
        """（要畫的態, 說明）。選「含雜訊」就用模擬結果裡的 ρ；沒有就退回理想態並說明為什麼。"""
        ctx = self.ctx
        noisy = displayed_noisy(ctx)
        self.source.set_options_enabled({"noisy": noisy is not None})
        if self.source.value == "noisy":
            if noisy is not None:
                return noisy, ""
            self.source.set_value("ideal")
            return displayed_ideal(ctx), ctx.tr("results.adv.noisy_missing")
        return displayed_ideal(ctx), ""

    def _show_message(self, text: str, title_key: str = "results.empty.adv.title") -> None:
        self.empty.title_label.setText(self.ctx.tr(title_key))
        self.empty.body_label.setText(text)
        self.stack.setCurrentWidget(self.empty)
        self._latex = ""
        self.copy_button.setEnabled(False)

    def _uses_sampled_result(self) -> bool:
        box = getattr(self, "kind_box", None)
        source = getattr(self, "source", None)
        if box is None or source is None:
            return False
        return box.currentData() in DENSITY_KINDS and source.value == "noisy"

    def _panel_result_state(self) -> str:
        box = getattr(self, "kind_box", None)
        if (
            box is not None
            and box.currentData() == "unitary"
            and self.ctx.result_state() == "stale"
        ):
            return "valid"
        return super()._panel_result_state()

    def _state_source(self) -> str | None:
        kind = self.kind_box.currentData()
        if kind == "unitary":
            return None
        if kind not in DENSITY_KINDS:
            return "ideal"
        return self.source.value

    def refresh(self) -> None:
        self.state_bar.update_state()
        ctx, kind = self.ctx, self.kind
        self.source.setVisible(kind in DENSITY_KINDS)
        self.style.setVisible(kind == "unitary")
        self.copy_button.setVisible(kind in LATEX_KINDS)
        self.note.setText(ctx.tr(f"results.adv.note.{kind}"))
        tokens = current_tokens(ctx)
        title = ctx.tr(f"results.adv.title.{kind}")
        try:
            if kind == "unitary":
                plots.require_qubits(
                    ctx.document.model.num_qubits,
                    plots.UNITARY_MAX_QUBITS,
                    lmsg("core.viz.quantum_plots.14"),
                )
                matrix = circuit_operator(ctx.document.model).data
                fig = plots.unitary_figure(matrix, tokens, title=title, style=self.style.value)
                self._latex = plots.matrix_latex(matrix) if _small(matrix) else ""
            else:
                state, extra = (
                    self._density_source() if kind in DENSITY_KINDS else (displayed_ideal(ctx), "")
                )
                if state is None:
                    self._show_message(_unavailable_text(ctx, "results.empty.adv.body"))
                    return
                if extra:
                    self.note.setText(f"{self.note.text()}  {extra}")
                fig = self._build(kind, state, tokens, title)
        except AnalysisError as exc:
            self._show_message(str(exc), "results.adv.cannot_draw")
            return
        self.figure.setMinimumHeight(0 if kind == "ket" else RESULTS_FIGURE_MIN_HEIGHT)
        self.figure.set_figure(fig)
        if kind == "unitary" and self.figure.canvas is not None:
            self.figure.canvas.mpl_connect("motion_notify_event", self._on_matrix_hover)
            self.figure.canvas.mpl_connect("figure_leave_event", lambda _e: hide_tip())
        self.stack.setCurrentWidget(self.figure)
        self.copy_button.setEnabled(bool(self._latex))
        self._apply_state()

    def _build(self, kind: str, state, tokens: dict, title: str):
        if kind == "ket":
            self._latex = plots.ket_latex(state)
            return plots.ket_figure(state, tokens, preview=True)
        self._latex = ""
        if kind == "qsphere":
            return plots.qsphere_figure(state, tokens, title=title)
        if kind == "city":
            return plots.density_city_figure(state, tokens, title=title)
        if kind == "hinton":
            return plots.hinton_figure(state, tokens, title=title)
        return plots.paulivec_figure(state, tokens, title=title)

    def matrix_tip(self, event) -> tuple[str, str] | None:
        """欄是輸入、列是輸出。直接讀圖中的矩陣，避免重算或重複反轉位元順序。"""
        if self.kind != "unitary" or self.stack.currentWidget() is not self.figure:
            return None
        fig = self.figure.figure
        data = getattr(fig, "_qcs_unitary", None)
        if data is None or event.inaxes is not fig.axes[0]:
            return None
        x, y = event.xdata, event.ydata
        dim = len(data)
        if x is None or y is None or not (-0.5 <= x < dim - 0.5 and -0.5 <= y < dim - 0.5):
            return None
        row, col = int(y + 0.5), int(x + 0.5)
        n = dim.bit_length() - 1
        title = f"⟨{row:0{n}b}|U|{col:0{n}b}⟩"
        return title, plots.format_complex(complex(data[row, col]), self.style.value)

    def _on_matrix_hover(self, event) -> None:
        if (tip := self.matrix_tip(event)) is None:
            hide_tip()
            return
        title, value = tip
        show_tip(value, QCursor.pos(), current_tokens(self.ctx), title=title)

    def copy_latex(self) -> None:
        """把目前這張圖的 LaTeX 原始碼放進剪貼簿（貼到論文或報告裡用）。"""
        if self._latex:
            QApplication.clipboard().setText(self._latex)
            self.ctx.services.get("notify_status", lambda *_a: None)("results.adv.copied")


def _small(matrix) -> bool:
    return matrix.shape[0] <= 2**plots.UNITARY_TEXT_MAX_QUBITS
