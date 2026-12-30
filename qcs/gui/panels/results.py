"""結果面板：機率直方圖、狀態向量、數值卡片。資料都從 ctx.results 讀，不直接碰計算執行緒。"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from qcs.app.angles import format_phase
from qcs.app.builtin import BLOCH_TOGGLES
from qcs.app.context import AppContext
from qcs.app.step_inspector import displayed_ideal
from qcs.app.style.tokens import build_tokens
from qcs.core import bitorder
from qcs.core.analysis import analytic_parity, bloch_info, bloch_vectors, total_variation_distance
from qcs.core.messages import lmsg
from qcs.core.sim import SimResult
from qcs.core.sim.service import MAX_FIDELITY_QUBITS
from qcs.core.viz import (
    BLOCH_DEFAULT_VIEW,
    BlochOptions,
    bloch_figure,
    bloch_relayout,
    histogram_bar_at,
    histogram_figure,
    histogram_title_at,
    phase_base,
    statevector_figure,
    update_bloch_figure,
)
from qcs.core.viz.figures import largest_amplitude_indices
from qcs.gui.metrics import RESULTS_FIGURE_MIN_HEIGHT, space
from qcs.gui.motion import MotionStackedLayout
from qcs.gui.widgets.bloch_tip import BlochTip, TipData
from qcs.gui.widgets.cards import Card, EmptyState
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.copy_feedback import flash_copied
from qcs.gui.widgets.data_table import NUMBER, TEXT, DataTable
from qcs.gui.widgets.elided_label import ElidedLabel
from qcs.gui.widgets.flow_layout import FlowRow
from qcs.gui.widgets.mpl_view import FigureView
from qcs.gui.widgets.odometer import OdometerLabel, apply_figure_features
from qcs.gui.widgets.phase_wheel import PhaseWheel
from qcs.gui.widgets.result_status import (
    ResultStatusBar,
    StaleBadge,
    set_stale_opacity,
)
from qcs.gui.widgets.ribbon_icons import glyph_icon
from qcs.gui.widgets.rounded_tip import hide_tip, show_tip
from qcs.gui.widgets.run_record_view import RunRecordView
from qcs.gui.widgets.step_banner import StepBanner
from qcs.gui.widgets.truncation_notice import TruncationNotice
from qcs.gui.widgets.view_glide import ViewGlide


def current_tokens(ctx: AppContext) -> dict:
    theme = ctx.services.get("theme")
    if theme is not None and theme.tokens:
        return theme.tokens
    return build_tokens("light")


def series_for(
    ctx: AppContext,
    result: SimResult,
    basis: str,
    show: tuple[bool, bool] = (True, True),
    mitigated: dict[str, float] | None = None,
    show_mitigated: bool = True,
) -> dict[str, dict[str, float]]:
    """直方圖的資料。show＝(顯示理想, 顯示含雜訊)；雜訊關閉時沒有含雜訊那一組。
    mitigated：讀取錯誤緩解後的「計數」（小數），有的話多一組。"""
    br = result.bases[basis]
    series: dict[str, dict[str, float]] = {}
    if show[0] or br.noisy_counts is None:
        series[ctx.tr("results.ideal")] = br.ideal_counts
    if br.noisy_counts is not None and show[1]:
        series[ctx.tr("results.noisy")] = br.noisy_counts
    if mitigated is not None and show_mitigated:
        series[ctx.tr("results.mitigated")] = mitigated
    return series


def default_histogram_mode(ctx: AppContext) -> str:
    return "prob" if ctx.settings.get("ui.mode") == "beginner" else "counts"


def histogram_for(
    ctx: AppContext,
    result: SimResult,
    basis: str,
    mode: str,
    tokens: dict,
    size=(6.0, 3.6),
    show: tuple[bool, bool] = (True, True),
    mitigated: dict[str, float] | None = None,
    show_mitigated: bool = True,
    compact: bool = False,
    summary: Sequence[str] = (),
):
    """面板與匯出都用並排長條圖。面板用 compact 把摘要接在標題後方，匯出保留軸名稱。"""
    tr = ctx.tr
    bits = result.measure_bits or result.num_qubits
    series = series_for(ctx, result, basis, show, mitigated, show_mitigated)
    # 顏色依系列身分固定（理想 0、含雜訊 1、緩解後 2），關掉某一組時其他組不換色
    identity = {
        ctx.tr("results.ideal"): 0,
        ctx.tr("results.noisy"): 1,
        ctx.tr("results.mitigated"): 2,
    }
    slots = [identity.get(name, k) for k, name in enumerate(series)]
    title = tr(f"results.title.{basis.lower()}")
    if compact:
        estimate = mode == "prob" and ctx.settings.get("ui.mode") == "beginner"
        sampled = (
            tr("results.sampled_prob")
            if estimate
            else tr("results.title.shots", shots=f"{result.shots:,}")
        )
        # 太窄時從前面的開始省略：基底旁邊的按鈕就看得到，古典位元的順序只寫在這裡
        order = tr("results.title.classical") if result.measure_bits else ""
        heading = [part for part in (title, sampled, *summary, order) if part]
        return histogram_figure(
            series, bits, tokens, title=heading, mode=mode, size=size, slots=slots, compact=True
        )
    xlabel = tr("results.axis.classical" if result.measure_bits else "results.axis.quantum")
    return histogram_figure(
        series,
        bits,
        tokens,
        xlabel=xlabel,
        title=title,
        slots=slots,
        mode=mode,
        size=size,
        ylabel_counts=tr("results.mode.counts"),
        ylabel_prob=tr("results.mode.prob"),
    )


def _state_bloch_vectors(state) -> list[tuple[float, float, float]]:
    """純態（一維）或整體態（二維密度矩陣，逐步檢視在測量之後）的每個位元的布洛赫向量。"""
    if state.ndim == 2:
        from qcs.core.inspector.metrics import bloch_vectors as density_bloch

        return density_bloch(state)
    return bloch_vectors(state)


def _unavailable_text(ctx: AppContext, default_key: str) -> str:
    """沒有狀態向量時的說明：電路有中途測量、重置或條件，就說明這個原因。"""
    reason = ctx.document.model.state_blocker()
    return ctx.tr(f"results.state_unavailable.{reason}") if reason else ctx.tr(default_key)


class _ResultPanel(QWidget):
    """共同行為：結果或主題改變就重畫；沒有結果時顯示空白狀態。"""

    def __init__(
        self,
        ctx: AppContext,
        name: str,
        *,
        status: bool = True,
        inline_status: bool = False,
        uses_statevector: bool = False,
    ) -> None:
        super().__init__()
        self.setObjectName(name)
        self.ctx = ctx
        self._uses_statevector = uses_statevector
        # 圖表上方的狀態列（有效／過期／執行中）；沒有放進版面的面板（布洛赫球）不建立，
        # 否則它會變成一個獨立的小視窗跳出來
        self.status_bar = (
            ResultStatusBar(ctx, inline=inline_status, state_provider=self._panel_result_state)
            if status
            else None
        )
        self._fade_target: QWidget | None = None  # 過期時要降透明度的圖表區
        data_changed = (
            ctx.results.statevector_changed
            if uses_statevector
            else ctx.results.sample_result_changed
        )
        self._stale = False  # 看不到的時候來了新資料：等切換出來再重畫
        data_changed.connect(lambda *_a: self.request_refresh())
        # 工作區切回逐步檢視時也會發出 results.changed。上面已通知需要新量子態
        # 的圖表，這裡只在取樣狀態或輸入改變時檢查，不讓每個分頁重算電路雜湊。
        for signal in (ctx.results.run_state_changed, ctx.document.changed):
            signal.connect(lambda *_a: self._apply_state())
        ctx.settings.changed.connect(
            lambda k: self._apply_state() if k.startswith("sim.") else None
        )
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(lambda _t: self.request_refresh())

    def request_refresh(self) -> None:
        """有新資料或換了主題。看得到就馬上重畫；看不到（被其他分頁蓋住、面板關著）就只記下來，
        等它被切換出來時（showEvent）再畫，使用者看到的一樣是最新的內容。

        實測：每次編輯後背景算完狀態向量，「狀態向量」分頁就算沒有顯示，也會在主執行緒重建
        圖表與表格（2 位元 28 ms、20 位元 204 ms），白白讓介面卡一下。"""
        if self.isVisible():
            self._stale = False
            self.refresh()
        else:
            self._stale = True

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._stale:
            self._stale = False
            self.refresh()

    def refresh(self) -> None:
        raise NotImplementedError

    def _uses_sampled_result(self) -> bool:
        """目前畫面是否依賴上次手動執行的取樣／含雜訊結果。"""
        return not self._uses_statevector

    def _panel_result_state(self) -> str:
        state = self.ctx.result_state()
        # 狀態向量／理想圖表會隨電路自動更新：新電路的態已算好時，不再顯示「上次執行結果」
        if (
            state == "stale"
            and not self._uses_sampled_result()
            and self.ctx.results.statevector_revision == self.ctx.document.revision
        ):
            return "valid"
        return state

    def _apply_state(self) -> None:
        if self.status_bar is not None:
            self.status_bar.update_state()
        state = self._panel_result_state()
        previous = getattr(self, "_prev_result_state", None)
        self._prev_result_state = state
        if self._fade_target is not None:
            badge = getattr(self, "_stale_badge", None)
            if badge is None and self.status_bar is not None:
                badge = self._stale_badge = StaleBadge(self._fade_target, self.ctx)
            if badge is not None:
                badge.set_stale(state == "stale")
            # 剛跑完（執行中 → 有效）：圖表從淡的浮上來；過期、恢復有效也是慢慢變（動態「開」）
            set_stale_opacity(
                self._fade_target,
                state == "stale",
                self.ctx,
                arrived=state == "valid" and previous == "running",
            )


class HistogramPanel(_ResultPanel):
    # 一排控制項（約 46 px）＋約 204 px 高的圖，留出標題、圖例和刻度的空間
    MIN_HEIGHT = 250
    PREFERRED_HEIGHT = 290  # 版面自己分配高度時，有空間就給這麼高

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx, "HistogramPanel", inline_status=True)
        self.setMinimumHeight(self.MIN_HEIGHT)
        self._basis = "Z"
        self._mode = default_histogram_mode(ctx)
        self._mode_choices: dict[str, str] = {}
        self._summary: list[str] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = self._card = Card(object_name="HistogramCard")
        outer.addWidget(card)

        # 控制項和執行狀態同一排：分成兩排要多占 30 px，全都從圖的高度扣
        controls = QHBoxLayout()
        controls.setSpacing(space(ctx, 1.5))
        self.basis_control = SegmentedControl([("Z", "Z"), ("X", "X")], "Z", squeeze=True)
        self.basis_control.changed.connect(self._set_basis)
        self.mode_control = SegmentedControl(
            [("counts", ctx.tr("results.mode.counts")), ("prob", ctx.tr("results.mode.prob"))],
            self._mode,
            squeeze=True,
        )
        self.mode_control.changed.connect(self._set_mode)
        ctx.settings.changed.connect(self._on_setting_changed)
        controls.addWidget(self.basis_control)
        controls.addWidget(self.mode_control)
        # 圖例開關：理想／含雜訊（雜訊關閉時沒有含雜訊那一組，兩個開關都不顯示）
        self.show_ideal = QCheckBox(ctx.tr("results.ideal"))
        self.show_noisy = QCheckBox(ctx.tr("results.noisy"))
        self.show_ideal.setProperty("qcsSeries", "ideal")  # 勾選時的顏色和圖表的系列色一致
        self.show_noisy.setProperty("qcsSeries", "noisy")
        self.show_mitigated = QCheckBox(ctx.tr("results.mitigated"))
        self.show_mitigated.setProperty("qcsSeries", "mitigated")
        self.show_mitigated.hide()  # 開了讀取錯誤緩解、而且算好了才出現
        for box in (self.show_ideal, self.show_noisy, self.show_mitigated):
            box.setChecked(True)
            box.toggled.connect(self._legend_toggled)
            controls.addWidget(box)
        # 入門工作區沒有數值分頁，執行紀錄收在這裡：勾選才在圖的下方展開
        self.record = RunRecordView(ctx, beginner_only=True)
        self.record.refreshed.connect(self._fit_height)
        controls.addWidget(self.record.toggle)
        controls.addWidget(self.status_bar, 1)
        self.zoom = QPushButton()
        self.zoom.setObjectName("HistogramZoom")
        self.zoom.setProperty("qcsRole", "icon")
        self.zoom.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.zoom.clicked.connect(lambda _c=False: ctx.run_command("view.toggle_results_max"))
        controls.addWidget(self.zoom)
        self.zoom_state: bool | None = False  # 按下去是還原（True）還是放大；None＝在這裡用不到
        # 拖分隔線時，先排好版面、後記下「不再是放大中」：這一輪事件都處理完再看
        self._zoom_check = QTimer(self)
        self._zoom_check.setSingleShot(True)
        self._zoom_check.timeout.connect(self._sync_zoom)
        # 總變差距離的完整文字。圖的標題已經寫了簡短的，這一行不占位置
        self.error_ratio = QLabel("")
        self.error_ratio.setObjectName("ErrorRatio")
        self.error_ratio.setProperty("qcsRole", "muted")
        self.error_ratio.setWordWrap(True)
        self.error_ratio.hide()
        self.mps_notice = TruncationNotice(ctx)
        card.body.addWidget(self.mps_notice)
        card.body.addLayout(controls)
        card.body.addWidget(self.error_ratio)

        host = QWidget()
        self.stack = MotionStackedLayout(host, ctx)
        self.empty = EmptyState(
            ctx.tr("results.empty.hist.title"), ctx.tr("results.empty.hist.body")
        )
        self.figure = FigureView()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.figure)
        card.body.addWidget(host, 1)
        card.body.addWidget(self.record)
        self._fade_target = host
        # 載入範本時，切到範本建議的基底（只是換顯示哪一頁，不動實驗設定）
        ctx.template_loaded.connect(self._on_template_loaded)
        self.refresh()

    def _fit_height(self) -> None:
        """有失真提示或展開執行紀錄時面板跟著長高，由外層捲動。圖的畫布沒有最小高度，不加高就會被擠扁。"""
        extra = sum(
            widget.heightForWidth(self.width()) + self._card.body.spacing()
            for widget in (self.mps_notice, self.record)
            if not widget.isHidden()
        )
        self.setMinimumHeight(self.MIN_HEIGHT + extra)

    def wanted_heights(self) -> tuple[int, int]:
        """版面分配高度時用（DockingHost.expand_results）：整張圖看得到的高度, 有空間時想要的高度。"""
        extra = self.minimumHeight() - self.MIN_HEIGHT  # 圖下面的執行紀錄可以捲過去看，不算在前者
        return self.MIN_HEIGHT, self.PREFERRED_HEIGHT + extra

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_height()  # 寬度變了，文字換行後的高度也會變
        self._zoom_check.start()

    def _sync_zoom(self) -> None:
        """放大鈕的圖示與說明。面板不在畫布下方時收起來：那裡的高度和「結果優先」無關。"""
        ask = self.ctx.services.get("results_zoomed")
        self.zoom_state = ask("results.histogram") if ask is not None else False
        tokens, tr = current_tokens(self.ctx), self.ctx.tr
        glyph, name = ("restore", "unzoom") if self.zoom_state else ("maximize", "zoom")
        self.zoom.setIcon(glyph_icon(glyph, tokens["color.text"], tokens["color.text-disabled"]))
        self.zoom.setToolTip(tr(f"results.{name}"))
        self.zoom.setAccessibleName(tr(f"results.{name}"))
        self.zoom.setVisible(self.zoom_state is not None)

    def _on_template_loaded(self, _template_id: str, basis: str) -> None:
        if basis in ("Z", "X") and basis != self._basis:
            self._basis = basis
            self.basis_control.set_value(basis)
            self.refresh()

    def _set_basis(self, basis: str) -> None:
        self._basis = basis
        self.refresh()

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        self._mode_choices[self.ctx.settings.get("ui.mode")] = mode
        self.refresh()

    def _on_setting_changed(self, key: str) -> None:
        if key == "ui.mode":
            # 這是顯示單位，不會改動 shots、模擬結果或專案檔。手動選擇在兩個模式各自保留。
            self._mode = self._mode_choices.get(
                self.ctx.settings.get(key), default_histogram_mode(self.ctx)
            )
            self.mode_control.set_value(self._mode)
            self.request_refresh()

    # ── 工作區：面板自己的狀態 ──
    def save_state(self) -> dict:
        return {"basis": self._basis, "mode": self._mode}

    def restore_state(self, state: dict) -> None:
        basis, mode = state.get("basis", "Z"), state.get("mode", default_histogram_mode(self.ctx))
        if basis in ("Z", "X") and mode in ("counts", "prob"):
            self._basis, self._mode = basis, mode
            self._mode_choices[self.ctx.settings.get("ui.mode")] = mode
            self.basis_control.set_value(basis)
            self.mode_control.set_value(mode)
            self.refresh()

    def refresh(self) -> None:
        self._sync_zoom()  # 換主題時圖示要換色
        self.mps_notice.refresh()
        self.record.refresh()  # 完成時會重算面板高度，所以提示要先更新
        result = self.ctx.results.result
        if result is None:
            self.stack.setCurrentWidget(self.empty)
            return
        available = set(result.bases)
        self.basis_control.set_options_enabled({b: b in available for b in ("Z", "X")})
        if self._basis not in available:
            self._basis = sorted(available)[0]
            self.basis_control.set_value(self._basis)
        noisy = result.bases[self._basis].noisy_counts
        for box in (self.show_ideal, self.show_noisy):
            box.setVisible(noisy is not None)
        mitigated = self._mitigated_counts()
        self.show_mitigated.setVisible(mitigated is not None)
        self._update_error_ratio(result, mitigated)
        show = (self.show_ideal.isChecked(), self.show_noisy.isChecked())
        self.figure.set_figure(
            histogram_for(
                self.ctx,
                result,
                self._basis,
                self._mode,
                current_tokens(self.ctx),
                show=show,
                mitigated=mitigated,
                show_mitigated=self.show_mitigated.isChecked(),
                compact=True,
                summary=self._summary,
            )
        )
        self.figure.set_tips(self.bar_tip, current_tokens(self.ctx))
        self.stack.setCurrentWidget(self.figure)
        self._apply_state()

    def bar_tip(self, event) -> tuple[str, str] | None:
        """滑鼠指著長條：那個結果的每一組數值（位元多時圖上標不下）；指著標題：總變差距離的說明。
        回傳（標題, 內文），兩個都不是就是 None。"""
        fig, result, tr = self.figure.figure, self.ctx.results.result, self.ctx.tr
        found = histogram_bar_at(fig, event.inaxes, event.xdata, event.ydata)
        if found is None:
            if self._summary and histogram_title_at(fig, event.x, event.y):
                return " · ".join(self._summary), tr("results.difference.tip")
            return None
        state, values = found
        shots = result.shots
        counts = [v * (shots if self._mode == "prob" else 1) for v in values.values()]
        lines = [
            tr("results.bar_tip", name=name, count=f"{round(c):,}", prob=f"{c / shots:.2%}")
            for name, c in zip(values, counts, strict=True)
        ]
        if len(counts) == 2:
            change = round(counts[1]) - round(counts[0])
            sign = "+" if change > 0 else "−" if change < 0 else "±"
            lines.append(tr("results.bar_tip.change", count=f"{sign}{abs(change):,}"))
        return state, "\n".join(lines)

    def _mitigated_counts(self) -> dict[str, float] | None:
        """緩解後的計數（設定開著、算好了、而且是這個結果的才有）。"""
        if not self.ctx.settings.get("sim.mitigate_readout"):
            return None
        outcome = self.ctx.results.current_mitigation()
        basis = outcome.bases.get(self._basis) if outcome is not None else None
        return basis.counts if basis is not None else None

    def _legend_toggled(self, _checked: bool) -> None:
        if not (
            self.show_ideal.isChecked()
            or self.show_noisy.isChecked()
            or (not self.show_mitigated.isHidden() and self.show_mitigated.isChecked())
        ):  # 「緩解後」開關沒出現（沒開緩解）時不算
            self.show_ideal.setChecked(True)  # 至少留一組，不然圖是空的
            return
        self.refresh()

    def _update_error_ratio(self, result, mitigated: dict[str, float] | None = None) -> None:
        """含雜訊與理想分布的差異（總變差距離）。不預設哪個結果才算「錯」，任何電路都適用。
        有讀取錯誤緩解時，另外列出緩解後離理想有多遠。"""
        br = result.bases[self._basis]
        self._summary = []
        if br.noisy_counts is None:
            self.error_ratio.setText("")
            self.error_ratio.hide()
            return
        distance = total_variation_distance(br.ideal_counts, br.noisy_counts)
        text = self.ctx.tr("results.difference", value=f"{distance:.1%}")
        # 圖的標題裡寫的是短版
        self._summary = [self.ctx.tr("results.difference.short", value=f"{distance:.1%}")]
        if mitigated is not None:
            after = total_variation_distance(br.ideal_counts, mitigated)
            tail = self.ctx.tr("results.difference.mitigated", value=f"{after:.1%}")
            text += lmsg("gui.dialogs.template_dialog.01") + tail
            self._summary.append(tail)
        self.error_ratio.setText(text)
        self.error_ratio.hide()


ZERO_AMPLITUDE = (
    1e-9  # 振幅小於這個值就當作 0（浮點誤差大約在 1e-16；相位欄也用它決定要不要顯示「—」）
)


def format_amplitude(a: complex) -> str:
    """複數振幅，寫法和課本一樣：0.4674 - 0.3197i。四捨五入後是 0 的不帶負號。"""
    real, imag = round(a.real, 4) + 0.0, round(a.imag, 4) + 0.0
    return f"{real:.4f} {'-' if imag < 0 else '+'} {abs(imag):.4f}i"


def state_rows(
    vector: np.ndarray, *, only_nonzero: bool, by_probability: bool, limit: int
) -> tuple[np.ndarray, int]:
    """狀態向量表格要列出哪些基底態：回傳（索引陣列, 符合條件的總數）。

    2ⁿ 筆振幅不可能全部列出來（n = 20 就是一百萬筆），所以只列 limit 筆：
    - only_nonzero：先濾掉振幅是 0 的（疊加態常常只有少數幾項非零）。
    - by_probability：依機率由大到小；否則依介面上的位元字串（最左邊是 q0）。
    大型向量只排序入選的 limit 筆。和圖表使用相同門檻，機率相同時保持介面順序。
    回傳的是 Qiskit 狀態向量的索引。
    """
    index = bitorder.order(bitorder.num_qubits_of_length(len(vector)))  # 介面順序
    if not only_nonzero and not by_probability:
        return index[:limit], len(index)
    magnitudes = np.abs(vector)
    if only_nonzero:
        index = index[magnitudes[index] > ZERO_AMPLITUDE]
    total = len(index)
    if by_probability:
        if total > limit:
            index = index[largest_amplitude_indices(magnitudes[index], limit)]
        index = index[np.argsort(-magnitudes[index], kind="stable")]
    return index[:limit], total


def statevector_for(ctx: AppContext, vector: np.ndarray, tokens: dict, **kwargs):
    """面板與匯出沿用同一組圖表單位、標題和相位格式。"""
    beginner = ctx.settings.get("ui.mode") == "beginner"
    unit = ctx.settings.get("edit.angle_unit")
    return statevector_figure(
        vector,
        tokens,
        title=ctx.tr("results.sv.prob_title" if beginner else "results.sv.title"),
        ylabel=ctx.tr("results.mode.prob" if beginner else "results.sv.ylabel"),
        legend_title=ctx.tr("results.sv.legend"),
        angle_text=lambda phase: format_phase(phase, unit),
        probabilities=beginner,
        **kwargs,
    )


class StatevectorPanel(_ResultPanel):
    MAX_ROWS = 64
    VISIBLE_ROWS = 4  # 表格預設露出幾列（其餘要捲動）；資料列少於這個數就全部露出
    MIN_ROWS = 2  # 表格最少保證露出幾列（使用者可以自己拖分隔線把圖或表格放大）

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx, "StatevectorPanel", uses_statevector=True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="StatevectorCard")
        outer.addWidget(card)
        card.body.addWidget(self.status_bar)
        card.body.addWidget(StepBanner(ctx, source=lambda: "ideal"))  # 永遠是理想態
        # 一行短說明：這是「理想」的態。完整的物理說明（為什麼雜訊後不能用單一向量）放在提示文字裡，
        # 不要永遠印在畫面上
        self.note = QLabel(ctx.tr("results.sv.note"))
        self.note.setObjectName("StatevectorNote")
        self.note.setProperty("qcsRole", "muted")
        self.note.setToolTip(ctx.tr("results.sv.note.tip"))
        self.note.setWordWrap(True)
        self.amplitudes = QCheckBox(ctx.tr("results.sv.show_amplitudes"))
        self.amplitudes.setObjectName("StatevectorAmplitudes")
        self.amplitudes.clicked.connect(lambda: ctx.run_command("view.toggle_amplitudes"))
        note_row = QHBoxLayout()
        note_row.addWidget(self.note, 1)
        note_row.addWidget(self.amplitudes)
        card.body.addLayout(note_row)
        host = QWidget()
        self.stack = MotionStackedLayout(host, ctx)
        self.empty = EmptyState(ctx.tr("results.empty.sv.title"), ctx.tr("results.empty.sv.body"))
        content = QSplitter(Qt.Orientation.Vertical)
        self.figure = FigureView()  # 相位色環是圖裡的圖例（statevector_figure），不是另外一個元件
        self.figure.setToolTip(ctx.tr("results.sv.note.tip"))

        # 表格上方的控制列：只顯示非零、排序、目前顯示幾筆
        self.only_nonzero = QCheckBox(ctx.tr("results.sv.only_nonzero"))
        self.only_nonzero.setObjectName("StatevectorNonzero")
        self.sort_control = SegmentedControl(
            [("state", ctx.tr("results.sv.sort.state")), ("prob", ctx.tr("results.sv.sort.prob"))],
            "state",
        )
        self.sort_control.setObjectName("StatevectorSort")
        self.count = ElidedLabel()  # 狀態很多時會說明怎麼找到其他狀態，完整的字在提示裡
        self.count.setObjectName("StatevectorCount")
        self.count.setProperty("qcsRole", "muted")
        self.only_nonzero.toggled.connect(lambda _c: self.refresh())
        self.sort_control.changed.connect(lambda _k: self.refresh())
        controls = FlowRow()  # 放不下就換行：整列的寬度不能撐開面板，圖和表格的右邊會被切掉
        controls.addWidget(self.only_nonzero)
        controls.addWidget(self.sort_control)
        controls.addWidget(self.count)
        self._controls = controls

        self.table = DataTable(
            ctx,
            "StatevectorTable",
            [
                (ctx.tr("results.sv.col.state"), TEXT),
                (ctx.tr("results.sv.col.amp"), NUMBER),
                (ctx.tr("results.sv.col.prob"), NUMBER),
                (ctx.tr("results.sv.col.phase"), NUMBER),
            ],
        )
        # 一列一列捲動：預設是逐像素，停在半列時第一列會被表頭切掉一半（捲軸又是隱藏的，看不出來）
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        bottom = QWidget()
        bottom_box = QVBoxLayout(bottom)
        bottom_box.setContentsMargins(0, 0, 0, 0)
        bottom_box.setSpacing(space(self.ctx, 1))
        bottom_box.addWidget(controls)
        bottom_box.addWidget(self.table, 1)
        self._bottom = bottom
        self._last_rows = -1
        self._wanted_bottom = 0
        self._split_pending = False
        content.addWidget(self.figure)
        content.addWidget(bottom)
        content.setCollapsible(0, False)
        content.setCollapsible(1, False)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(content)
        self._content = content
        card.body.addWidget(host, 1)
        self._fade_target = host
        ctx.settings.changed.connect(self._on_setting_changed)
        self.refresh()

    def _on_setting_changed(self, key: str) -> None:
        if key in ("ui.mode", "edit.angle_unit"):
            self.request_refresh()
        elif key == "ui.beginner_amplitudes":
            self._update_columns()

    def _update_columns(self) -> None:
        beginner = self.ctx.settings.get("ui.mode") == "beginner"
        details = self.ctx.settings.get("ui.beginner_amplitudes")
        self.amplitudes.setChecked(details)
        self.amplitudes.setVisible(beginner and not self.note.isHidden())
        self.table.setColumnHidden(1, beginner and not details)
        self.table.fit()

    # ── 工作區：面板自己的狀態 ──
    def save_state(self) -> dict:
        return {"only_nonzero": self.only_nonzero.isChecked(), "sort": self.sort_control.value}

    def restore_state(self, state: dict) -> None:
        if isinstance(state.get("only_nonzero"), bool):
            self.only_nonzero.setChecked(state["only_nonzero"])
        if state.get("sort") in ("state", "prob"):
            self.sort_control.set_value(state["sort"])
        self.refresh()

    def _table_height(self, rows: int) -> int:
        """表頭加上 min(列數, VISIBLE_ROWS) 列的高度：資料不多就整個露出來，不會被切掉。"""
        return self.table.height_for(min(rows, self.VISIBLE_ROWS))

    def refresh(self) -> None:
        vec = displayed_ideal(self.ctx)
        if vec is not None and vec.ndim == 2:  # 測量／重置之後的整體態：沒有單一的狀態向量
            self.empty.body_label.setText(self.ctx.tr("inspect.mixed_state"))
            self.stack.setCurrentWidget(self.empty)
            self.note.hide()
            self.amplitudes.hide()
            return
        if vec is None:
            self.empty.body_label.setText(_unavailable_text(self.ctx, "results.empty.sv.body"))
            self.stack.setCurrentWidget(self.empty)
            self.note.hide()
            self.amplitudes.hide()
            return
        tr = self.ctx.tr
        tokens = current_tokens(self.ctx)
        beginner = self.ctx.settings.get("ui.mode") == "beginner"
        self.note.setText(tr("results.sv.prob_note" if beginner else "results.sv.note"))
        self.note.show()
        self._update_columns()
        self.figure.set_figure(statevector_for(self.ctx, vec, tokens))
        if self.figure.canvas is not None:
            self.figure.canvas.mpl_connect("motion_notify_event", self._on_bar_hover)
            self.figure.canvas.mpl_connect("figure_leave_event", lambda _e: hide_tip())
        n = int(round(np.log2(len(vec))))
        by_prob = self.sort_control.value == "prob"
        index, total = state_rows(
            vec,
            only_nonzero=self.only_nonzero.isChecked(),
            by_probability=by_prob,
            limit=self.MAX_ROWS,
        )
        rows = len(index)
        with self.table.filling():
            self.table.setRowCount(rows)
            for r, i in enumerate(index):
                a = complex(vec[i])
                angle = f"{np.degrees(np.angle(a)):.1f}" if abs(a) > ZERO_AMPLITUDE else "—"
                self.table.put(r, 0, bitorder.label(int(i), n))
                self.table.put(r, 1, format_amplitude(a))
                self.table.put(r, 2, f"{abs(a) ** 2:.4f}")
                self.table.put(r, 3, angle)
        brief = tr("results.sv.count", shown=rows, total=f"{total:,}")
        if total > rows:
            key = (
                "results.sv.count.truncated.prob" if by_prob else "results.sv.count.truncated.state"
            )
            self.count.setText(tr(key, shown=rows, total=f"{total:,}"))
        else:
            self.count.setText(brief)
        # 至少要看得到筆數，連這樣都放不下就換到下一行
        self.count.setMinimumWidth(self.count.fontMetrics().horizontalAdvance(brief))
        want = self._table_height(rows)
        # 表格保證露出這麼多列（不被圖擠掉）；圖拿剩下的，但至少留一點高度
        controls = max(self._controls.sizeHint().height(), self._controls.minimumHeight())
        extra = controls + 4
        self._bottom.setMinimumHeight(self._table_height(min(rows, self.MIN_ROWS)) + extra)
        self.figure.setMinimumHeight(RESULTS_FIGURE_MIN_HEIGHT)
        if rows != self._last_rows:
            # 預設的分隔位置：表格露出 VISIBLE_ROWS 列，圖拿剩下的。只在列數改變時重設，
            # 否則每改一次電路，使用者自己拖好的分隔線就被蓋掉
            self._last_rows = rows
            self._wanted_bottom = want + extra
            self._split_pending = True
        self.stack.setCurrentWidget(self._content)
        self._apply_default_split()
        self._apply_state()

    def bar_tip(self, event) -> str | None:
        """滑鼠指著的長條的提示：基底態、振幅、機率、相位（沿用角度單位的設定）。
        零振幅的相位是 N/A；位元順序和圖的橫軸一樣（最左邊是 q0；圖裡存的已是介面順序）。"""
        fig = self.figure.figure
        data = getattr(fig, "_qcs_amplitudes", None)
        if data is None or event.inaxes is not fig.axes[0] or event.xdata is None:
            return None
        indices, amps, n = data
        pos = round(event.xdata)
        if not 0 <= pos < len(indices) or event.ydata is None:
            return None
        a = complex(amps[pos])
        scale = fig.axes[0].get_ylim()[1]
        top = max(fig.axes[0].patches[pos].get_height(), 0.03 * scale)  # 很矮的長條也要指得到
        if not -0.02 * scale <= event.ydata <= top:
            return None
        tr = self.ctx.tr
        phase = float(np.angle(a)) if abs(a) > ZERO_AMPLITUDE else None
        return tr(
            "results.sv.prob_tip" if self.table.isColumnHidden(1) else "results.sv.bar_tip",
            state=f"|{format(int(indices[pos]), f'0{n}b')}⟩",
            amp=format_amplitude(a),
            prob=f"{abs(a) ** 2:.4f}",
            phase=format_phase(phase, self.ctx.settings.get("edit.angle_unit")),
        )

    def _on_bar_hover(self, event) -> None:
        text = self.bar_tip(event)
        if text is None:
            hide_tip()
        else:
            title, _, body = text.partition("\n")  # 第一行是基底態，當標題
            show_tip(body, QCursor.pos(), current_tokens(self.ctx), title=title)

    def _apply_default_split(self) -> None:
        """套用預設的分隔位置。要等版面排好、知道真正的高度才算得準：在視窗還沒排版時設定，
        會被等比例縮小，表格就露不出 VISIBLE_ROWS 列。"""
        height = self._content.height()
        if not self._split_pending or not self._content.isVisible() or height < 150:
            return
        bottom = min(self._wanted_bottom, max(height - 140, 0))
        self._content.setSizes([height - bottom, bottom])
        self._split_pending = False

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_default_split()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_default_split)  # 顯示之後版面才有真正的大小


BLOCH_VIEW_PRESETS: dict[str, tuple[float, float]] = {
    "standard": BLOCH_DEFAULT_VIEW,
    "x": (0.0, 0.0),  # 相機在 +x 軸上，沿著 x 軸看過去
    "y": (0.0, 90.0),
    "z": (90.0, -90.0),  # 從 +z 軸往下看，x 向右、y 向上
}
_VIEW_TOLERANCE = 1.0  # 度：視角和某個預設差在這個範圍內，就算是那個預設
BLOCH_TIP_DELAY_MS = 400  # 滑鼠在球上停住這麼久，才跳出資訊卡（在球上來回移動不會跳）


class BlochPanel(_ResultPanel):
    """布洛赫球：每個量子位元一顆，由測量前的狀態向量算出，電路一改就更新。

    每顆球分三部分（上方名稱與 |r|、中間球、下方 θ φ 純度）。完整數字把滑鼠移到球上才顯示；
    視角有「標準／沿 X／沿 Y／沿 Z」四個預設，經緯線、座標軸、標籤、數值都可以個別開關。
    電路修改後視角保持不變，比較前後的向量方向才方便。
    """

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx, "BlochPanel", status=False, uses_statevector=True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="BlochCard")
        outer.addWidget(card)
        card.body.addWidget(StepBanner(ctx, source=lambda: "ideal"))
        host = QWidget()
        self.stack = MotionStackedLayout(host, ctx)
        self.empty = EmptyState(
            ctx.tr("results.empty.bloch.title"), ctx.tr("results.empty.bloch.body")
        )
        self.figure = FigureView()
        self.figure.setMinimumHeight(RESULTS_FIGURE_MIN_HEIGHT)
        self._glide = ViewGlide(ctx, self.figure, self)  # ↺ 與預設視角：球平順轉過去
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.figure)
        self.vectors: list[tuple[float, float, float]] = []
        self._view: tuple[float, float] = BLOCH_VIEW_PRESETS["standard"]
        self._roll = 0.0  # 翻滾角：拖曳旋轉後可能不是 0，重畫時要保留
        self.tip = BlochTip(self, lambda: current_tokens(ctx))  # 滑鼠移到球上才出現的資訊卡
        # 「懸停」才顯示：滑鼠每動一下就重新計時，停住滿 BLOCH_TIP_DELAY_MS 才出現
        self._tip_index: int | None = None  # 滑鼠正停在哪一顆球上；None＝不在任何球上
        self._tip_timer = QTimer(self)
        self._tip_timer.setSingleShot(True)
        self._tip_timer.setInterval(BLOCH_TIP_DELAY_MS)
        self._tip_timer.timeout.connect(self._show_tip)
        self._syncing = False
        card.body.addWidget(host, 1)
        # 底部：左邊色環（相位），右邊視角、顯示、重設
        bottom = QHBoxLayout()
        self.wheel = PhaseWheel()
        self.wheel.setObjectName("PhaseWheel")
        self.wheel.unit = lambda: ctx.settings.get("edit.angle_unit")
        self.wheel.tokens = lambda: current_tokens(ctx)
        self.view_combo = QComboBox()
        self.view_combo.setObjectName("BlochViewCombo")
        self.view_combo.setToolTip(ctx.tr("results.bloch.view"))
        for key in BLOCH_VIEW_PRESETS:
            self.view_combo.addItem(ctx.tr(f"results.bloch.view.{key}"), key)
        self.view_combo.addItem(ctx.tr("results.bloch.view.custom"), "custom")
        self.view_combo.currentIndexChanged.connect(self._view_combo_changed)
        # 用 QPushButton 而不是 QToolButton：和旁邊的「↺」同一種按鈕，高度、膠囊圓角、內距自動一致；
        # 下拉箭頭用和視角下拉選單同一個 ▾（QSS 的 QPushButton::menu-indicator）
        self.display_button = QPushButton(ctx.tr("results.bloch.display"))
        self.display_button.setObjectName("BlochDisplay")
        self.display_button.setProperty("qcsHasMenu", True)  # QSS 右邊多留位置給 ▾
        menu = QMenu(self.display_button)
        self.display_actions: dict[str, QAction] = {}
        for name in BLOCH_TOGGLES:
            action = QAction(ctx.tr(f"results.bloch.show_{name}"), menu)
            action.setCheckable(True)
            action.setObjectName(f"BlochShow_{name}")
            # 走命令，才會出現在命令面板、也才能自訂快捷鍵；狀態由設定決定
            action.triggered.connect(lambda _c=False, n=name: ctx.run_command(f"bloch.toggle_{n}"))
            menu.addAction(action)
            self.display_actions[name] = action
        self.display_button.setMenu(menu)
        self.reset_button = QPushButton("↺")
        self.reset_button.setObjectName("BlochReset")
        self.reset_button.setToolTip(ctx.tr("results.bloch.reset"))
        self.reset_button.clicked.connect(self.reset_view)
        bottom.addWidget(self.wheel)
        bottom.addStretch(1)
        bottom.addWidget(self.view_combo, 0, Qt.AlignmentFlag.AlignBottom)
        bottom.addWidget(self.display_button, 0, Qt.AlignmentFlag.AlignBottom)
        bottom.addWidget(self.reset_button, 0, Qt.AlignmentFlag.AlignBottom)
        card.body.addLayout(bottom)
        ctx.settings.changed.connect(self._on_setting_changed)
        self._sync_display_actions()
        self.refresh()

    # ── 設定與選項 ─────────────────────────────────────
    def options(self) -> BlochOptions:
        s = self.ctx.settings
        return BlochOptions(**{name: s.get(f"bloch.show_{name}") for name in BLOCH_TOGGLES})

    def _on_setting_changed(self, key: str) -> None:
        if key.startswith("bloch."):
            self._sync_display_actions()
            self.refresh()

    def _sync_display_actions(self) -> None:
        for name, action in self.display_actions.items():
            action.setChecked(self.ctx.settings.get(f"bloch.show_{name}"))

    # ── 視角 ───────────────────────────────────────────
    def set_view_preset(self, name: str, *, zoom: float | None = None) -> None:
        """轉到某個預設視角（所有球一起）。動態「開」時球平順地轉過去（方位角走最短的方向），
        其他直接換。zoom：同時把縮放拉回這個值（↺ 用）。"""
        self._view = BLOCH_VIEW_PRESETS[name]
        self._roll = 0.0
        self._glide.to(self._view[0], self._view[1], 0.0, zoom)
        # 轉動途中球的視角還不是預設值：下拉選單直接顯示要去的那個預設，不要先閃成「自訂」
        self._syncing = True
        try:
            self.view_combo.setCurrentIndex(self.view_combo.findData(name))
        finally:
            self._syncing = False

    def reset_view(self) -> None:
        """↺：視角和縮放一起回到預設（只換預設視角不動縮放）。"""
        self.set_view_preset("standard", zoom=1.0)

    def _view_combo_changed(self, _index: int) -> None:
        key = self.view_combo.currentData()
        if self._syncing or key in (None, "custom"):
            return
        self.ctx.run_command(f"bloch.view.{key}")  # 走命令：命令面板與這裡是同一條路

    def _sync_view_combo(self) -> None:
        """下拉選單顯示目前視角是哪個預設；拖曳旋轉之後不是任何預設就顯示「自訂」。"""
        view = self.figure.current_view() or self._view
        roll = self.figure.current_roll() if self.figure.current_view() else self._roll
        key = next(
            (
                k
                for k, (elev, azim) in BLOCH_VIEW_PRESETS.items()
                if abs(view[0] - elev) <= _VIEW_TOLERANCE
                and abs(((view[1] - azim + 180) % 360) - 180) <= _VIEW_TOLERANCE
                and abs(((roll + 180) % 360) - 180) <= _VIEW_TOLERANCE  # 翻滾過就不是預設視角
            ),
            "custom",
        )
        self._syncing = True
        try:
            self.view_combo.setCurrentIndex(self.view_combo.findData(key))
        finally:
            self._syncing = False

    def _on_released(self, _event) -> None:
        view = self.figure.current_view()
        if view is not None:
            self._view = view  # 使用者自己轉的視角也要記住，電路更新時才不會被重設
            self._roll = self.figure.current_roll()
        self._sync_view_combo()

    # ── 滑鼠懸停：資訊卡 ───────────────────────────────
    def hover_card(self, index: int) -> TipData:
        """第 index 顆球的資訊卡內容。

        平常已經看得到的不重複：|r| 在球上方、θ φ 在球下方都已經顯示；卡片只補「看不到的」：
        完整的 X Y Z 座標與純度。但如果那些東西被收起來了（顯示選項關掉、或面板太小自動收起），
        卡片就把它們補回來，資訊才不會憑空消失。
        """
        info = bloch_info(self.vectors[index])
        tr = self.ctx.tr
        none = tr("results.bloch.undefined")
        kind = "max_mixed" if info.radius < 1e-6 else "pure" if info.radius > 1 - 1e-6 else "mixed"
        sphere = self.figure.figure._qcs_bloch[index] if self.figure.figure is not None else None
        rows = [(tr("results.bloch.tip.purity"), f"{info.purity:.3f}")]
        if sphere is None or not sphere.radius.get_visible():
            rows.insert(0, (tr("results.bloch.tip.radius"), f"{info.radius:.3f}"))
        if sphere is None or not sphere.theta.get_visible():
            theta = none if info.theta_deg is None else f"{info.theta_deg:.1f}°"
            phi = none if info.phi_deg is None else f"{info.phi_deg:.1f}°"
            rows.append((tr("results.bloch.tip.angles"), f"{theta} / {phi}"))
        return TipData(
            title=tr("results.bloch.qubit", k=index),
            kind=kind,
            kind_text=tr(f"results.bloch.kind.{kind}"),
            cells=(("X", f"{info.x:+.3f}"), ("Y", f"{info.y:+.3f}"), ("Z", f"{info.z:+.3f}")),
            rows=tuple(rows),
        )

    def column_rect(self, index: int) -> QRect:
        """第 index 顆球所在的那一欄，螢幕座標。資訊卡只放在這一欄裡，才不會蓋住旁邊的球。"""
        canvas = self.figure.canvas
        position = self.figure.figure._qcs_bloch[index].ax.get_position()
        left = canvas.mapToGlobal(QPoint(round(position.x0 * canvas.width()), 0))
        width = round(position.width * canvas.width())
        return QRect(left.x(), left.y(), width, canvas.height())

    def hide_tip(self) -> None:
        """收起卡片，並取消還沒到時間的顯示（離開球、開始拖曳、按下滑鼠、滾輪都會走這裡）。"""
        self._tip_timer.stop()
        self._tip_index = None
        self.tip.hide()

    def _on_hover(self, event) -> None:
        if event.button is not None:  # 正在拖曳旋轉：不要跳卡片
            self.hide_tip()
            return
        spheres = getattr(self.figure.figure, "_qcs_bloch", [])
        index = next((i for i, s in enumerate(spheres) if s.ax is event.inaxes), None)
        if index is None or index >= len(self.vectors):
            self.hide_tip()
            return
        if index == self._tip_index and self.tip.isVisible():
            return  # 卡片已經在這顆球上：在球內移動不用重排、不會閃
        self.tip.hide()
        self._tip_index = index
        self._tip_timer.start()  # 每動一下就重新計時：要停住滿 BLOCH_TIP_DELAY_MS 才會出現

    def _show_tip(self) -> None:
        index = self._tip_index
        if index is None or index >= len(self.vectors) or self.figure.canvas is None:
            return
        screen = self.figure.canvas.screen()
        bounds = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        self.tip.show_at(self.hover_card(index), self.column_rect(index), QCursor.pos(), bounds)

    def hideEvent(self, event) -> None:
        self.hide_tip()  # 面板被切走或關掉時，卡片不能留在畫面上
        super().hideEvent(event)

    # ── 重畫 ───────────────────────────────────────────
    def refresh(self) -> None:
        vec = displayed_ideal(self.ctx)
        if vec is None:
            self.vectors = []
            self.empty.body_label.setText(_unavailable_text(self.ctx, "results.empty.bloch.body"))
            self.stack.setCurrentWidget(self.empty)
            return
        self.hide_tip()  # 圖要整個換掉了：舊的卡片內容與計時都作廢
        current = self.figure.current_view()
        if current is not None:
            self._view = current  # 重畫之前先記住視角：改電路、改顯示選項都不會讓球轉回預設
            self._roll = self.figure.current_roll()
        self.vectors = _state_bloch_vectors(vec)
        tr = self.ctx.tr
        labels = {
            key: tr(f"results.bloch.{key}")
            for key in ("qubit", "radius", "theta", "phi", "undefined")
        }
        tokens = current_tokens(self.ctx)
        fig = self.figure.figure
        if (
            fig is not None
            and self.stack.currentWidget() is self.figure
            and update_bloch_figure(
                fig, self.vectors, tokens, labels=labels, options=self.options()
            )
        ):
            # 結構沒變（位元數、顯示選項、主題都一樣）：只換箭頭與數字，不重建球面與新的畫布
            self.figure.canvas.draw_idle()
            self._sync_view_combo()
            return
        self.figure.set_figure(
            bloch_figure(
                self.vectors,
                current_tokens(self.ctx),
                labels=labels,
                options=self.options(),
                view=self._view,
                roll=self._roll,
            ),
            relayout=bloch_relayout,
        )
        self.figure.enable_rotation()
        self.wheel.set_accent(phase_base(current_tokens(self.ctx)))
        canvas = self.figure.canvas
        canvas.mpl_connect("motion_notify_event", self._on_hover)
        canvas.mpl_connect("figure_leave_event", lambda _e: self.hide_tip())
        for name in ("button_press_event", "scroll_event"):  # 按下去準備拖曳、滾輪縮放：不要跳卡片
            canvas.mpl_connect(name, lambda _e: self.hide_tip())
        canvas.mpl_connect("button_release_event", self._on_released)
        self._sync_view_combo()
        self.stack.setCurrentWidget(self.figure)


def _fixed4(value: float) -> str:
    """小數 4 位、四捨五入（ROUND_HALF_UP）。

    先取到小數 9 位去掉浮點雜訊：0.95775 剛好在中點，直接用 :.4f 會因平台印成 0.9577。"""
    return str(Decimal(format(value, ".9f")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


class NumbersPanel(_ResultPanel):
    """數值：四張統計卡（保真度、⟨ZZ⟩、⟨XX⟩、奇同位機率），每張卡有名稱、大數字、一行說明。

    沒有數值時顯示「—」，而且那一行說明會換成原因（雜訊關閉、沒量這個基底…），不讓使用者猜。
    """

    KEYS = ("fidelity", "zz", "xx", "odd")

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx, "NumbersPanel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="NumbersCard")
        outer.addWidget(card)
        card.body.addWidget(self.status_bar)
        self.mps_notice = TruncationNotice(ctx)
        card.body.addWidget(self.mps_notice)
        host = QWidget()
        self.stack = MotionStackedLayout(host, ctx)
        self.empty = EmptyState(ctx.tr("results.empty.num.title"), ctx.tr("results.empty.num.body"))
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(space(self.ctx, 2.5))
        grid = QGridLayout()
        grid.setHorizontalSpacing(space(self.ctx, 2.5))
        grid.setVerticalSpacing(space(self.ctx, 2.5))
        self.values: dict[str, QLabel] = {}
        self.subtitles: dict[str, QLabel] = {}
        self.stat_cards: dict[str, QFrame] = {}
        for i, key in enumerate(self.KEYS):
            stat = QFrame()
            stat.setObjectName(f"Stat_{key}")
            stat.setProperty("qcsRole", "stat-card")
            stat.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            box = QVBoxLayout(stat)
            box.setContentsMargins(
                space(self.ctx, 3.5), space(self.ctx, 2), space(self.ctx, 3.5), space(self.ctx, 2)
            )
            box.setSpacing(0)
            caption = QLabel(ctx.tr(f"numbers.{key}"))
            caption.setProperty("qcsRole", "muted")
            value = OdometerLabel(ctx.tr("numbers.none"), ctx)  # 數字改變時，變的那幾位滾過去
            value.setObjectName(f"Number_{key}")
            value.setProperty("qcsRole", "stat-value")
            sub = QLabel("")
            sub.setObjectName(f"NumberSub_{key}")
            sub.setProperty("qcsRole", "muted")
            sub.setWordWrap(True)
            for widget in (stat, caption, value, sub):
                widget.setToolTip(ctx.tr(f"numbers.{key}.tip"))
            box.addWidget(caption)
            box.addWidget(value)
            box.addWidget(sub)
            box.addStretch(1)
            grid.addWidget(stat, i // 2, i % 2)
            grid.setColumnStretch(i % 2, 1)
            self.values[key] = value
            self.subtitles[key] = sub
            self.stat_cards[key] = stat
        v.addLayout(grid)
        v.addStretch(1)
        footer = QHBoxLayout()
        self.meta = QLabel("")
        self.meta.setObjectName("NumbersMeta")
        apply_figure_features(self.meta)
        self.meta.setProperty("qcsRole", "muted")
        copy = QPushButton(ctx.tr("numbers.copy"))
        copy.setObjectName("NumbersCopy")
        copy.clicked.connect(lambda: (ctx.run_command("numbers.copy"), flash_copied(copy, ctx)))
        export = QPushButton(ctx.tr("numbers.export_csv"))
        export.setObjectName("NumbersExport")
        export.clicked.connect(lambda: ctx.run_command("export.csv"))
        footer.addWidget(self.meta, 1)
        footer.addWidget(copy)
        footer.addWidget(export)
        v.addLayout(footer)
        # 放在按鈕列下面：1280×720 時面板不夠高，紀錄往下捲才看得到，原本的按鈕不會被推出去
        self.record = RunRecordView(ctx)
        v.addWidget(self.record.toggle)
        v.addWidget(self.record)
        self.stack.addWidget(self.empty)
        self.stack.addWidget(content)
        self._content = content
        card.body.addWidget(host, 1)
        self._fade_target = host
        self.refresh()

    def _reason(self, r: SimResult, key: str) -> str:
        """這個數值為什麼沒有（「—」）。"""
        tr = self.ctx.tr
        if key == "fidelity":
            if not r.noise_enabled:
                return tr("numbers.reason.no_noise")
            if r.statevector is None and r.state_unavailable in ("measure", "reset", "condition"):
                return tr("numbers.reason.no_state")
            return tr("numbers.reason.size", n=MAX_FIDELITY_QUBITS)
        if not r.noise_enabled:
            return tr("numbers.reason.no_noise")
        return tr("numbers.reason.no_basis", basis="X" if key == "xx" else "Z")

    def _ideal_numbers(self, r: SimResult, shown: dict) -> dict[str, tuple[str, str]]:
        """雜訊關閉時的理想值：{鍵: (大數字, 說明)}。

        有理想純態（statevector）：大數字是解析值，說明裡附上取樣值；沒有（中途測量等）：
        大數字是取樣值，說明標明「取樣」。
        """
        tr = self.ctx.tr
        out: dict[str, tuple[str, str]] = {}
        exact_parity: dict[str, float] = {}
        if r.statevector is not None:
            exact_parity = {
                basis: analytic_parity(r.statevector, basis)
                for basis in ("Z", "X")
                if basis in r.bases
            }
        for key, basis in (("zz", "Z"), ("xx", "X"), ("odd", "Z")):
            br = r.bases.get(basis)
            if br is None:
                continue
            sampled = br.ideal_parity if key != "odd" else (1 - br.ideal_parity) / 2
            fmt = (lambda v: f"{v:.2%}") if key == "odd" else (lambda v: f"{v:+.3f}")
            if r.statevector is not None:
                exact = exact_parity[basis]
                exact = exact if key != "odd" else (1 - exact) / 2
                out[key] = (
                    fmt(exact),
                    tr("numbers.ideal.exact", sampled=fmt(sampled), shots=r.shots),
                )
            else:
                out[key] = (fmt(sampled), tr("numbers.ideal.sampled", shots=r.shots))
        return out

    def _mitigated_numbers(self) -> dict[str, str]:
        """讀取錯誤緩解後的 ⟨ZZ⟩、⟨XX⟩、奇同位機率（沒開、沒算好就是空的）。"""
        if not self.ctx.settings.get("sim.mitigate_readout"):
            return {}
        outcome = self.ctx.results.current_mitigation()
        if outcome is None:
            return {}
        out: dict[str, str] = {}
        if "Z" in outcome.bases:
            out["zz"] = f"{outcome.bases['Z'].parity:+.3f}"
            out["odd"] = f"{outcome.bases['Z'].odd_probability:.2%}"
        if "X" in outcome.bases:
            out["xx"] = f"{outcome.bases['X'].parity:+.3f}"
        return out

    def refresh(self) -> None:
        self.mps_notice.refresh()
        self.record.refresh()
        r = self.ctx.results.result
        if r is None:
            self.stack.setCurrentWidget(self.empty)
            return
        none = self.ctx.tr("numbers.none")
        z, x = r.bases.get("Z"), r.bases.get("X")
        shown = {
            "fidelity": _fixed4(r.fidelity) if r.fidelity is not None else None,
            "zz": f"{z.noisy_parity:+.3f}" if z and z.noisy_parity is not None else None,
            "xx": f"{x.noisy_parity:+.3f}" if x and x.noisy_parity is not None else None,
            "odd": (
                f"{z.noisy_odd_probability:.2%}"
                if z and z.noisy_odd_probability is not None
                else None
            ),
        }
        # 雜訊關閉時，改顯示理想值：有理想純態就用解析值（大數字），取樣值放在說明裡對照
        ideal_notes = self._ideal_numbers(r, shown) if not r.noise_enabled else {}
        for key, (text, _note) in ideal_notes.items():
            shown[key] = text
        mitigated = self._mitigated_numbers()
        for key, text in shown.items():
            self.values[key].setText(text if text is not None else none)
            sub = self.ctx.tr(f"numbers.{key}.sub") if text is not None else self._reason(r, key)
            if key in ideal_notes:
                sub = ideal_notes[key][1]
            if text is not None and key in mitigated:
                sub += "\n" + self.ctx.tr("numbers.mitigated", value=mitigated[key])
            self.subtitles[key].setText(sub)
        self.meta.setText(
            self.ctx.tr("numbers.meta", shots=r.shots, seed=r.seed, elapsed=f"{r.elapsed:.2f}")
        )
        self.stack.setCurrentWidget(self._content)
        self._apply_state()
