"""「逐步檢視」面板（電路檢視器）：選一個步驟，看執行到那裡的量子態。

- 上方是時間軸：重置、上一步、播放／暫停、下一步、跳到結尾、速度、滑桿。
  所有動作都走命令（才能自訂快捷鍵、出現在命令面板）。
- 左邊是雙布洛赫球：「前／後」模式是這個操作作用前與作用後；「理想／雜訊」模式是同一步的理想態與
  雜訊態。兩顆球在同一張圖裡，視角、縮放永遠同步。球的向量長度由（約化）密度矩陣決定。
- 右邊四頁：指標（布洛赫向量、純度、保真度、TVD…）、機率（解析機率並排）、相位（相對相位與相位差）、
  糾纏（整條電路每一步的子系統熵或對數負性曲線，階段 5f；曲線在背景算，見 jobs/inspector_job.py）。
- 「固定基準」模式（階段 5f）：左邊是按圖釘固定的基準步驟，右邊是游標那一步（任意兩步比較）；
  步驟條上的基準畫一個空心圈。
- 所有數字都是快照的值；動畫只改箭頭與相位指針怎麼畫（motion 設定為 reduced／off 就不動）。
- 時間軸在背景算（jobs/inspector_job.py）；算好以前面板顯示「計算中」，不阻塞介面。
"""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

import numpy as np
from PySide6.QtCore import (
    QEvent,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QAction, QBrush, QColor, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from qcs.app.angles import format_phase
from qcs.app.builtin import BLOCH_TOGGLES
from qcs.app.context import AppContext
from qcs.app.spring import OMEGA, AngleSpring, ArrowSpring
from qcs.app.step_inspector import (
    EMPTY,
    ERROR,
    LOADING,
    MODE_BEFORE_AFTER,
    MODE_IDEAL_NOISY,
    MODE_PINNED,
    READY,
    SPEEDS,
    TOOLARGE,
    PairView,
    StepInspector,
    inspector_of,
)
from qcs.app.style.contrast import HIGH_TEXT_MIN, TEXT_MIN, ensure_contrast
from qcs.app.style.oklch import hex_to_oklch, rgb_to_hex
from qcs.app.style.tokens import solid_color
from qcs.core import bitorder
from qcs.core.inspector import IDEAL, NOISY, StateSnapshot
from qcs.core.inspector.entanglement import ENTROPY, NEGATIVITY, default_partition
from qcs.core.inspector.metrics import bloch_azimuth, wrap_pi
from qcs.core.viz import (
    BLOCH_NAME_SEPARATOR,
    BlochOptions,
    bloch_figure,
    bloch_moving_artists,
    bloch_relayout,
    histogram_bar_at,
    histogram_figure,
    name_bloch_spheres,
    phase_base,
    phase_color,
    set_bloch_arrow,
    set_bloch_sphere_opacity,
    update_bloch_figure,
)
from qcs.core.viz.entanglement_plot import (
    curve_relayout,
    curve_step_at,
    entanglement_figure,
    set_curve_cursor,
)
from qcs.gui.jobs.inspector_job import InspectorRunner, wait_for_jobs
from qcs.gui.metrics import (
    INSPECTOR_CURVE_GOOD_HEIGHT,
    INSPECTOR_CURVE_MIN_HEIGHT,
    INSPECTOR_PAGE_MIN_HEIGHT,
    INSPECTOR_SPHERES_GOOD_HEIGHT,
    INSPECTOR_SPHERES_MIN_HEIGHT,
    INSPECTOR_TABLE_MIN_WIDTH,
    space,
)
from qcs.gui.motion import MotionStackedLayout
from qcs.gui.panels.inspector_checks import ChecksPage
from qcs.gui.panels.inspector_optimize import OptimizePage
from qcs.gui.panels.results import current_tokens
from qcs.gui.widgets.cards import Card, EmptyState
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.data_table import NAME, NUMBER, TEXT, DataTable
from qcs.gui.widgets.elided_label import ElidedLabel
from qcs.gui.widgets.flow_layout import FlowRow
from qcs.gui.widgets.mpl_view import FigureView
from qcs.gui.widgets.phase_dial import PhaseDial
from qcs.gui.widgets.ribbon_icons import glyph_icon
from qcs.gui.widgets.rounded_tip import hide_tip, show_tip
from qcs.gui.widgets.step_track import StepTrack
from qcs.gui.widgets.view_glide import ViewGlide

NA = "N/A"
PHASE_HIGHLIGHT = 1e-6  # 相位差超過這個值才標示（浮點誤差不算）
MAX_PHASE_ROWS = 32
INITIAL_BLOCH_VIEW = (30.0, 40.0)
PAGES = ("metrics", "prob", "phase", "entangle", "checks", "optimize")
PARTITION_LIST_MAX = 4  # A、B 的位元超過這麼多個就縮寫成「q0…q7（8 個）」
TIP_ROLE = Qt.ItemDataRole.UserRole + 1  # 表格格子的提示：(標題, 內文)
_CONNECTED = False


# ── 純格式化（沒有 Qt，測試直接呼叫）───────────────────────
def format_angle(value: float | None, unit: str = "rad") -> str:
    """角度的顯示；未定義是 N/A（不是 0）。rad 顯示成 π 的倍數，deg 顯示度。"""
    return format_phase(value, unit)


def format_number(value: float | None, digits: int = 4) -> str:
    if value is None:
        return NA
    if abs(value) < 0.5 * 10 ** (-digits):
        value = 0.0  # 不顯示 −0.0000
    return f"{value:.{digits}f}"


def basis_label(index: int, n: int) -> str:
    """基底態的標籤。index 是 Qiskit 狀態向量的索引；字串依介面順序，最左邊是 q0。"""
    return f"|{bitorder.label(index, n)}⟩"


@lru_cache(maxsize=1024)
def _readable_phase(degrees: int, base: str, background: str, minimum: float) -> str:
    color = rgb_to_hex(phase_color(math.radians(degrees), base))
    return ensure_contrast(hex_to_oklch(color), [background], minimum)


def phase_text_color(phase: float, tokens: Mapping[str, Any]) -> str:
    """相位文字的顏色：色相和色環一樣，明度調到在表格的底色上讀得清楚。

    取到整數度：看不出差別，而且一個主題最多算 361 次。播放時每一步都要重填整張表。"""
    minimum = HIGH_TEXT_MIN if tokens.get("theme.contrast") == "high" else TEXT_MIN
    background = solid_color(tokens, "glass.fill-strong")
    return _readable_phase(round(math.degrees(phase)), phase_base(tokens), background, minimum)


def phase_rows(
    left: StateSnapshot | None, right: StateSnapshot | None, limit: int = MAX_PHASE_ROWS
) -> list[int]:
    """相位表要列哪些基底態：位元少就全部，否則取機率最大的 limit 個。

    回傳 Qiskit 狀態向量的索引，依介面上的位元字串（最左邊是 q0）排序。"""
    snap = right if right is not None else left
    if snap is None:
        return []
    size = len(snap.probabilities)
    n = bitorder.num_qubits_of_length(size)
    if size <= limit:
        return [int(i) for i in bitorder.order(n)]
    strength = snap.probabilities.copy()
    if left is not None and right is not None:
        strength = np.maximum(left.probabilities, right.probabilities)
    top = np.argsort(-strength, kind="stable")[:limit]
    return sorted((int(i) for i in top if strength[i] > 1e-12), key=lambda i: bitorder.label(i, n))


def _teardown(disconnectors: list, insp: StepInspector) -> None:
    for disconnect in disconnectors:
        disconnect()
    insp.playing = False
    insp.set_active(False)


class _StepNotes(QWidget):
    """第幾步在上、狀態在下，兩行小字。

    擠在同一行的話，窄視窗裡兩段都只剩開頭幾個字。高度一律留兩行：狀態出現、消失時，
    下面的球才不會跟著跳。"""

    def __init__(self, step: ElidedLabel, status: ElidedLabel) -> None:
        super().__init__()
        self._step, self._status = step, status
        self._least = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lines = QVBoxLayout(self)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(0)
        lines.addWidget(step)
        lines.addWidget(status)

    def set_least(self, text: str) -> None:
        """寬度至少放得下 text（第幾步），再窄就整塊換到下一行。"""
        if text != self._least:
            self._least = text
            self.updateGeometry()

    def minimumSizeHint(self) -> QSize:
        width = self._step.fontMetrics().horizontalAdvance(self._least)
        return QSize(width, self._step.sizeHint().height() + self._status.sizeHint().height())


class _Pages(MotionStackedLayout):
    """右欄的六頁。寬度取最寬的一頁（換頁時欄寬不變），高度只看目前這一頁，不被「檢查」頁撐高。"""

    _room: int | None = None  # 還沒量之前不限制

    def set_room(self, height: int) -> None:
        """看得到的高度。左邊的球加上「↺」可能更高，右邊不必跟著變高：最後幾列會在畫面外。"""
        if height != self._room:
            self._room = height
            self.update()

    def minimumSize(self) -> QSize:
        size = super().minimumSize()
        page = self.currentWidget()
        if page is not None:
            size.setHeight(page.minimumSizeHint().height())
        return size

    def heightForWidth(self, width: int) -> int:
        """頁裡有會換行的文字時，Qt 問的是這個，不是 minimumSize；它原本取所有頁裡最高的。"""
        page = self.currentWidget()
        needed = page.heightForWidth(width) if page is not None else 0
        return max(needed, self.minimumSize().height())

    def setGeometry(self, rect: QRect) -> None:
        if self._room is not None:
            height = max(self._room, self.heightForWidth(rect.width()))
            rect = QRect(rect.x(), rect.y(), rect.width(), min(rect.height(), height))
        super().setGeometry(rect)


class StepInspectorPanel(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("StepInspectorPanel")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.ctx = ctx
        self.insp: StepInspector = inspector_of(ctx)
        runner = ctx.services.get("inspector_runner")
        if runner is None:
            runner = InspectorRunner(ctx)
            ctx.services["inspector_runner"] = runner
        self.runner: InspectorRunner = runner
        global _CONNECTED
        app = QApplication.instance()
        if not _CONNECTED and app is not None:
            app.aboutToQuit.connect(wait_for_jobs)  # 模組函式，不綁在會被銷毀的面板上
            _CONNECTED = True
        tr = ctx.tr
        self._syncing = False
        self._dirty = True  # 看不到的時候有新資料：等顯示出來再畫
        self._page_dirty = dict.fromkeys(PAGES, True)
        self._last_vectors: list[tuple[float, float, float]] = []
        self._shown_vectors: list[tuple[float, float, float]] = []
        self._view = INITIAL_BLOCH_VIEW
        self._roll = 0.0
        self._springs: list[ArrowSpring] = []
        self._sphere_layout: tuple = ()  # 上次整張重畫時球的版面
        self._needle: AngleSpring | None = None  # 相位轉盤的指針；和箭頭走同一種彈簧
        self._area: QWidget | None = None
        self._curve_host: QWidget | None = None
        self._spring_clock = 0.0
        self._spring_timer = QTimer(self)
        self._spring_timer.setInterval(16)
        self._spring_timer.timeout.connect(self._spring_tick)
        self._phase_row = 0  # 相位轉盤正在看哪一列（基底態的索引）
        self._phase_basis: list[int] = []
        self._prob_samples: tuple[dict[str, int], int] | None = None  # 機率圖上畫的取樣結果
        # 目前的曲線圖是哪份資料（CurveData 本身）、哪種量畫的；主題改了就清掉
        self._curve_fig_key: tuple | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="StepInspectorCard")
        outer.addWidget(card)
        body = card.body

        # ── 第一列：時間軸按鈕。這一列和下一列放不下就換行，面板不會比停靠區寬 ──
        bar = FlowRow(spacing=space(self.ctx, 2))
        self.buttons: dict[str, QToolButton] = {}
        self._transport_icon_state: tuple[str, str, bool] | None = None
        for key, glyph, command in (
            ("reset", "⏮", "inspect.step_reset"),
            ("prev", "◀", "inspect.step_prev"),
            ("play", "⏵", "inspect.play_toggle"),
            ("next", "▶", "inspect.step_next"),
            ("end", "⏭", "inspect.step_end"),
        ):
            button = QToolButton()
            button.setObjectName(f"InspectStep_{key}")
            button.setText(glyph)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setIconSize(QSize(22, 22))
            button.setProperty("qcsRole", "transport")
            button.setToolTip(self._command_tip(command))
            button.clicked.connect(lambda _c=False, c=command: ctx.run_command(c))
            bar.addWidget(button)
            self.buttons[key] = button
        self.speed_box = QComboBox()
        self.speed_box.setObjectName("InspectSpeed")
        self.speed_box.setToolTip(tr("inspect.speed"))
        for speed in SPEEDS:
            self.speed_box.addItem(f"{speed}×", speed)
        self.speed_box.currentIndexChanged.connect(self._speed_changed)
        bar.addWidget(self.speed_box)
        # 圖釘：把目前這一步設成基準（並切到固定基準模式）。放在步驟條旁邊：基準就畫在步驟條上
        self.pin_button = QToolButton()
        self.pin_button.setObjectName("InspectPinBase")
        self.pin_button.setProperty("qcsRole", "transport")
        self.pin_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.pin_button.setIconSize(QSize(18, 18))
        self.pin_button.setToolTip(self._command_tip("inspect.pin_base"))
        self.pin_button.clicked.connect(lambda _c=False: ctx.run_command("inspect.pin_base"))
        bar.addWidget(self.pin_button)
        self.slider = StepTrack(ctx)  # 每一步一個圓點的步驟條（仍然是 QSlider，objectName 照舊）
        # TabFocus：鍵盤 Tab 走得到、方向鍵可以逐步移動；滑鼠點擊不取得焦點（不搶畫布的焦點）
        self.slider.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.slider.valueChanged.connect(self._slider_changed)
        # 步驟條用這一列剩下的全部寬度，至少 MIN_TRACK_WIDTH。以前和步驟說明平分，停靠時只剩約 50 px、
        # 看起來像開關。寬度和文字長短無關，移動游標時不會忽寬忽窄
        bar.addWidget(self.slider)
        body.addWidget(bar)

        # ── 第二列：模式、位元、第幾步、狀態說明 ──
        row = FlowRow(spacing=space(self.ctx, 2))
        self.mode_control = SegmentedControl(
            [
                (MODE_BEFORE_AFTER, tr("inspect.mode.before_after")),
                (MODE_IDEAL_NOISY, tr("inspect.mode.ideal_noisy")),
                (MODE_PINNED, tr("inspect.mode.pinned")),
            ],
            MODE_BEFORE_AFTER,
        )
        self.mode_control.setObjectName("InspectMode")
        self.mode_control.changed.connect(lambda mode: ctx.run_command(f"inspect.mode_{mode}"))
        row.addWidget(self.mode_control)
        # 固定基準比理想態還是雜訊態：只在固定基準模式出現；沒有雜訊態時「雜訊」停用。
        # 用下拉選單（和位元選單一樣窄）：分段按鈕在英文＋最大字級時會讓這一列超出停靠區，
        # 放第一列又會把步驟條擠到幾乎沒有
        self.pinned_kind_box = QComboBox()
        self.pinned_kind_box.setObjectName("InspectPinnedKind")
        self.pinned_kind_box.setToolTip(tr("inspect.pinned.kind.tip"))
        for kind in (IDEAL, NOISY):
            self.pinned_kind_box.addItem(tr(f"inspect.pinned.{kind}"), kind)
        self.pinned_kind_box.currentIndexChanged.connect(self._pinned_kind_changed)
        self.pinned_kind_box.setVisible(False)
        row.addWidget(self.pinned_kind_box)
        self.qubit_box = QComboBox()
        self.qubit_box.setObjectName("InspectQubit")
        self.qubit_box.setToolTip(tr("inspect.qubit"))
        self.qubit_box.currentIndexChanged.connect(self._qubit_changed)
        row.addWidget(self.qubit_box)
        # 一行、放不下就用「…」，完整說明在提示：控制列不能把內容區擠掉
        self.sync_box = QCheckBox(tr("inspect.sync"))
        self.sync_box.setObjectName("InspectSync")
        self.sync_box.setToolTip(tr("inspect.sync.tip"))
        self.sync_box.setChecked(bool(ctx.settings.get("inspect.sync_panels")))
        self.sync_box.toggled.connect(lambda on: ctx.settings.set("inspect.sync_panels", on))
        row.addWidget(self.sync_box)
        self.step_label = ElidedLabel()
        self.step_label.setObjectName("InspectStepLabel")
        self.status_label = ElidedLabel()
        self.status_label.setObjectName("InspectStatus")
        self.status_label.hide()
        self.notes = _StepNotes(self.step_label, self.status_label)
        row.addWidget(self.notes)
        self.page_control = SegmentedControl(
            [(p, tr(f"inspect.page.{p}")) for p in PAGES], PAGES[0], squeeze=True
        )
        self.page_control.setObjectName("InspectPages")
        self.page_control.changed.connect(self._page_changed)
        # 分頁切換放在右欄表格的正上方，不和模式、位元、同步、狀態擠同一列：
        # 面板窄的時候那一列放不下，最右邊的「相位」會被切掉看不到
        body.addWidget(row)

        # ── 內容：空白／錯誤狀態 或 球＋三頁 ──
        host = self._host = QWidget()
        host.installEventFilter(self)
        self.stack = MotionStackedLayout(host, ctx)
        self.empty = EmptyState(tr("inspect.empty.title"), tr("inspect.empty.body"))
        self.stack.addWidget(self.empty)
        content = QWidget()
        h = QHBoxLayout(content)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(space(self.ctx, 4))  # 球的外框和右邊的表格要有距離
        self.figure = FigureView()
        self.figure.setObjectName("InspectBloch")
        self._glide = ViewGlide(ctx, self.figure, self)
        figure_col = self.figure_col = QVBoxLayout()
        figure_col.setContentsMargins(0, 0, 0, 0)
        figure_col.addWidget(self.figure)  # 高度由 _fit_heights() 決定
        reset_row = QHBoxLayout()
        reset_row.addStretch(1)
        self.reset_view_button = QPushButton("↺")
        self.reset_view_button.setObjectName("InspectBlochReset")
        self.reset_view_button.setToolTip(tr("results.bloch.reset"))
        self.reset_view_button.clicked.connect(self.reset_view)
        reset_row.addWidget(self.reset_view_button)
        figure_col.addLayout(reset_row)
        figure_col.addStretch(1)  # 右邊的頁比較高時，多的高度留在下面
        h.addLayout(figure_col, 4)  # 數值表格比布洛赫球更需要寬度（窄時球讓出空間）
        right = self.right_col = QVBoxLayout()
        h.addLayout(right, 7)
        right.addWidget(self.page_control)
        self.pages = _Pages(None, ctx)
        right.addLayout(self.pages, 1)
        self.metrics = self._make_table(
            "InspectMetrics",
            [
                (tr("inspect.col.metric"), NAME),  # 窄的時候名稱讓位，數字永遠完整
                (tr("inspect.col.left"), NUMBER),
                (tr("inspect.col.right"), NUMBER),
                (tr("inspect.col.change"), NUMBER),
            ],
        )
        for column in (1, 2, 3):
            self.metrics.reserve(column, format_angle(-math.pi / 2))  # 最寬的一種數字
        self.metrics.setMinimumWidth(INSPECTOR_TABLE_MIN_WIDTH)  # 再窄就由球讓出寬度
        self.pages.addWidget(self.metrics)
        self.prob_view = FigureView()
        self.prob_view.setObjectName("InspectProb")
        self.prob_view.setMinimumHeight(INSPECTOR_PAGE_MIN_HEIGHT)
        self.pages.addWidget(self.prob_view)
        phase_page = QWidget()
        pv = QHBoxLayout(phase_page)
        pv.setContentsMargins(0, 0, 0, 0)
        phase_columns = [(tr("inspect.col.state"), TEXT), *[("", NUMBER)] * 5]
        self.phase_table = self._make_table("InspectPhase", phase_columns)
        self.phase_table.itemSelectionChanged.connect(self._phase_selected)
        pv.addWidget(self.phase_table, 1)
        self.dial = PhaseDial()
        pv.addWidget(self.dial)
        self.pages.addWidget(phase_page)
        self.pages.addWidget(self._make_entangle_page())
        self.checks_page = ChecksPage(ctx, self.insp)
        self.pages.addWidget(self.checks_page)
        self.optimize_page = OptimizePage(ctx, self.insp)
        self.pages.addWidget(self.optimize_page)
        self.stack.addWidget(content)
        body.addWidget(host, 1)

        insp = self.insp
        # 事件接收者屬於會比面板活得久的 app 層物件：面板被銷毀時一定要取消連接，
        # 否則之後的編輯會呼叫已經刪除的 Qt 物件
        disconnectors = [
            insp.changed.connect(self._on_changed),
            insp.curve_changed.connect(self._on_curve_changed),
            insp.checks_changed.connect(self._on_checks_changed),
            ctx.document.changed.connect(self._on_document_for_hints),
            ctx.results.sample_result_changed.connect(self._on_samples_changed),
            ctx.settings.changed.connect(self._on_setting),
        ]
        self.destroyed.connect(lambda *_a, d=disconnectors, i=insp: _teardown(d, i))
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(lambda _t: self._theme_changed() if isValid(self) else None)
        self._cooling = False
        self._refresh_pending = False
        self._cool_timer = QTimer(self)
        self._cool_timer.setSingleShot(True)
        self._cool_timer.timeout.connect(self._cooled)
        self._play_timer = QTimer(self)
        self._play_timer.setSingleShot(False)
        self._play_timer.timeout.connect(self._play_tick)
        self._sync_speed_box()
        self._sync_controls()

    # ── 建構輔助 ───────────────────────────────────────
    def _command_tip(self, command_id: str) -> str:
        cmd = self.ctx.commands.get(command_id)
        return self.ctx.command_title(cmd) if cmd is not None else command_id

    def _make_table(self, name: str, columns: list[tuple[str, str]]) -> DataTable:
        table = DataTable(self.ctx, name, columns)
        table.setProperty("qcsRole", "inspect-table")
        # 提示不用 Qt 內建的 setToolTip：它是方角，而且視窗沒有焦點時不會出現。
        # 每一格把說明放在 TIP_ROLE，滑鼠移動時由下面的事件過濾器顯示圓角提示框
        table.viewport().setMouseTracking(True)
        table.viewport().installEventFilter(self)
        return table

    def _make_entangle_page(self) -> QWidget:
        """「糾纏」頁：上面是量（S／E_N）與二分，中間是曲線（或計算中／不適用的說明），下面是說明文字。"""
        ctx, tr = self.ctx, self.ctx.tr
        page = QWidget()
        page.setObjectName("InspectEntanglePage")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(space(self.ctx, 1.5))
        top = FlowRow()
        self.measure_control = SegmentedControl(
            [(ENTROPY, tr("inspect.curve.entropy")), (NEGATIVITY, tr("inspect.curve.negativity"))],
            ENTROPY,
        )
        self.measure_control.setObjectName("InspectCurveMeasure")
        self.measure_control.changed.connect(lambda m: ctx.run_command(f"inspect.curve_{m}"))
        top.addWidget(self.measure_control)
        # 和布洛赫球的「顯示」一樣用帶選單的 QPushButton：QSS 右邊留位置給 ▾，字不會被箭頭蓋住
        self.partition_button = QPushButton()
        self.partition_button.setObjectName("InspectPartition")
        self.partition_button.setProperty("qcsHasMenu", True)
        self.partition_button.setToolTip(tr("inspect.curve.partition.tip"))
        self.partition_menu = QMenu(self.partition_button)
        self.partition_menu.setObjectName("InspectPartitionMenu")
        self.partition_menu.aboutToShow.connect(self._fill_partition_menu)
        self.partition_button.setMenu(self.partition_menu)
        top.addWidget(self.partition_button)
        v.addWidget(top)
        host = self._curve_host = QWidget()
        host.installEventFilter(self)
        self.curve_stack = QStackedLayout(host)
        self.curve_empty = EmptyState(
            tr("inspect.curve.loading.title"), tr("inspect.curve.loading.body")
        )
        self.curve_stack.addWidget(self.curve_empty)
        self.curve_view = FigureView()
        self.curve_view.setObjectName("InspectCurve")
        self.curve_stack.addWidget(self.curve_view)
        v.addWidget(host, 1)
        self.curve_note = QLabel()
        self.curve_note.setObjectName("InspectCurveNote")
        self.curve_note.setProperty("qcsRole", "muted")
        self.curve_note.setWordWrap(True)
        v.addWidget(self.curve_note)
        return page

    def _side(self, pair: PairView, side: str) -> str:
        """左／右的標籤（固定基準模式帶步驟：「基準 · 第 3 步」）。"""
        key, step = (
            (pair.left_label, pair.left_step)
            if side == "left"
            else (pair.right_label, pair.right_step)
        )
        return self.ctx.tr(key, step=step) if step is not None else self.ctx.tr(key)

    # ── 可見性：看不到就不畫 ────────────────────────────
    def showEvent(self, event) -> None:
        super().showEvent(event)
        area = self.parentWidget()
        if area is not self._area:  # 外層捲動區的可視範圍。面板比它高時，拉動分隔線只有它會變
            self._area = area
            if area is not None:
                area.installEventFilter(self)
        self._fit_heights()
        self.insp.set_active(True)
        self.runner.ensure_built()
        self._apply_marker()
        if self._dirty:
            self.refresh()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        hide_tip()
        self._stop_springs()
        self.insp.set_active(False)
        self._stop_playback()
        self._clear_marker()
        # 只是被別的分頁蓋住（使用者還在用）就維持同步；真的被關掉會走 on_dock_closed

    def _room_below(self, widget: QWidget) -> int:
        """面板捲到最上面時，從這個元件的上緣往下還看得到多高。"""
        assert self._area is not None
        return self._area.height() - widget.mapTo(self, QPoint(0, 0)).y()

    def _fit_heights(self) -> None:
        """圖的高度只看「看得到多高」。球不跟著右邊那一頁的長短變（換頁時球才不會跳），
        也不會有一顆在畫面外；右邊的表格與糾纏曲線也不比看得到的高。"""
        if self._area is None:
            return
        room = self._room_below(self._host)
        button = self.reset_view_button.sizeHint().height() + self.figure_col.spacing()
        self.figure.setFixedHeight(
            max(
                min(room, INSPECTOR_SPHERES_GOOD_HEIGHT),
                room - button,
                INSPECTOR_SPHERES_MIN_HEIGHT,
            )
        )
        tabs = self.page_control.sizeHint().height() + self.right_col.spacing()
        self.pages.set_room(max(room - tabs, INSPECTOR_PAGE_MIN_HEIGHT))
        curve = min(self._room_below(self._curve_host), INSPECTOR_CURVE_GOOD_HEIGHT)
        self.curve_view.setMinimumHeight(max(curve, INSPECTOR_CURVE_MIN_HEIGHT))

    def on_dock_closed(self) -> None:
        """面板真的被關掉（停靠系統通知；只是被別的分頁蓋住不會走到這裡）：放開其他面板。"""
        self.insp.release()

    def closeEvent(self, event) -> None:
        self.insp.set_active(False)
        self._stop_playback()
        self.insp.release()
        super().closeEvent(event)

    def _stop_playback(self) -> None:
        if self.insp.playing:
            self.insp.set_playing(False)
        self._play_timer.stop()

    # ── 狀態變化 ───────────────────────────────────────
    def _on_changed(self) -> None:
        self._sync_playback_timer()
        if not self.isVisible():
            self._dirty = True
            self._invalidate_all()
            return
        self._request_refresh()
        self._apply_marker()

    REFRESH_MIN_MS = 33  # 播放時最多每 33 毫秒重畫一次（約 30 fps），多來的合併成最後一次

    def _request_refresh(self) -> None:
        """播放時的渲染節流：第一個要求馬上畫；冷卻期間來的只記下來，冷卻結束時用最新的狀態畫一次。"""
        if not self.insp.playing:  # 手動單步：使用者在等結果，不節流
            self._refresh_pending = False
            self.refresh()
            return
        if self._cooling:
            self._refresh_pending = True
            return
        self._cooling = True
        self.refresh()
        self._cool_timer.start(self.REFRESH_MIN_MS)

    def _cooled(self) -> None:
        self._cooling = False
        if self._refresh_pending:
            self._refresh_pending = False
            if self.isVisible():
                self._request_refresh()

    def _on_setting(self, key: str) -> None:
        if key == "inspect.sync_panels":
            on = bool(self.ctx.settings.get(key))
            if self.sync_box.isChecked() != on:
                self.sync_box.setChecked(on)
            self.insp._notify()  # 其他面板立刻換回來／換過去
        elif key == "inspect.speed":
            self._sync_speed_box()
            if self.insp.playing:
                self._play_timer.setInterval(self.insp.interval_ms)
        elif key == "inspect.curve_measure":
            self._curve_fig_key = None
            self._page_dirty["entangle"] = True
            if self.isVisible() and self.page_control.value == "entangle":
                self._render_page("entangle")
        elif key.startswith("bloch.") or key == "edit.angle_unit":
            self._invalidate_all()
            if self.isVisible():
                self.refresh()
        elif key.startswith("sim."):
            self._on_samples_changed()

    def _invalidate_all(self) -> None:
        self._dirty = True
        self._page_dirty = dict.fromkeys(PAGES, True)
        self._last_vectors = []  # 圖的結構可能變了：下次整張重建
        self._curve_fig_key = None

    def _theme_changed(self) -> None:
        self._invalidate_all()
        self._transport_icon_state = None
        self._sync_transport_icons()
        if self.isVisible():
            self._request_refresh()  # 只標記過期的話，畫面要到下一步才換色

    def _sync_transport_icons(self) -> None:
        tokens = current_tokens(self.ctx)
        state = (tokens["color.text"], tokens["color.text-disabled"], self.insp.playing)
        if state == self._transport_icon_state:
            return
        self._transport_icon_state = state
        color, disabled, playing = state
        for key, glyph in (
            ("reset", "step_reset"),
            ("prev", "step_prev"),
            ("play", "pause" if playing else "play"),
            ("next", "step_next"),
            ("end", "step_end"),
        ):
            self.buttons[key].setIcon(glyph_icon(glyph, color, disabled))
        self.pin_button.setIcon(glyph_icon("pin_step", color, disabled))

    def _sync_playback_timer(self) -> None:
        if self.insp.playing and self.isVisible():
            self._play_timer.setInterval(self.insp.interval_ms)
            if not self._play_timer.isActive():
                self._play_timer.start()
        else:
            self._play_timer.stop()

    def _play_tick(self) -> None:
        self.insp.tick()

    def _sync_speed_box(self) -> None:
        i = self.speed_box.findData(str(self.ctx.settings.get("inspect.speed")))
        self.speed_box.blockSignals(True)
        self.speed_box.setCurrentIndex(max(i, 0))
        self.speed_box.blockSignals(False)

    def _speed_changed(self, _index: int) -> None:
        self.ctx.settings.set("inspect.speed", self.speed_box.currentData())

    def _slider_changed(self, value: int) -> None:
        if not self._syncing:
            self.insp.set_step(value)

    def _pinned_kind_changed(self, index: int) -> None:
        kind = self.pinned_kind_box.itemData(index)
        if not self._syncing and kind in (IDEAL, NOISY):
            self.ctx.run_command(f"inspect.pinned_{kind}")

    def _qubit_changed(self, index: int) -> None:
        if not self._syncing and index >= 0:
            self.insp.set_qubit(index)

    def _page_changed(self, page: str) -> None:
        self.pages.setCurrentIndex(PAGES.index(page))
        if self._page_dirty.get(page):
            self._render_page(page)

    # ── 畫 ─────────────────────────────────────────────
    def refresh(self) -> None:
        self._dirty = False
        self._sync_controls()
        insp = self.insp
        if insp.status == EMPTY:
            self.empty.set_top_aligned(False)
            self.empty.set_body(self.ctx.tr("inspect.empty.body"))
            self.empty.title_label.setText(self.ctx.tr("inspect.empty.title"))
            self.stack.setCurrentIndex(0)
            return
        if insp.status in (ERROR, TOOLARGE) and insp.timeline is None:
            self.empty.set_top_aligned(True)
            self.empty.title_label.setText(self.ctx.tr("inspect.error.title"))
            key = "inspect.error.size" if insp.status == TOOLARGE else "inspect.error.body"
            self.empty.set_body(self.ctx.tr(key, detail=insp.error or ""))
            self.stack.setCurrentIndex(0)
            return
        if insp.timeline is None:  # 第一次計算中
            self.empty.set_top_aligned(False)
            self.empty.title_label.setText(self.ctx.tr("inspect.loading.title"))
            self.empty.set_body(self.ctx.tr("inspect.loading.body"))
            self.stack.setCurrentIndex(0)
            return
        if insp.status == LOADING:
            return  # 舊的畫面先留著（不閃），狀態列已顯示「計算中」
        pair = insp.pair()
        if pair is None:
            return
        self.stack.setCurrentIndex(1)
        self._render_spheres(pair)
        self._page_dirty = dict.fromkeys(PAGES, True)
        self._render_page(self.page_control.value or PAGES[0])

    def _sync_controls(self) -> None:
        insp = self.insp
        self._syncing = True
        try:
            n = insp.num_steps
            tl = insp.timeline
            usable = tl is not None and insp.status == READY
            maximum = tl.last_step if usable else n
            self.slider.setRange(0, max(maximum, 0))
            self.slider.setValue(min(insp.step, max(maximum, 0)))
            self.slider.setEnabled(usable)
            if self.mode_control.value != insp.mode:
                self.mode_control.set_value(insp.mode)
            has_noise = tl is not None and tl.has_noisy
            self.mode_control.set_options_enabled({MODE_IDEAL_NOISY: has_noise or tl is None})
            qubits = self.ctx.document.model.num_qubits
            if self.qubit_box.count() != qubits:
                self.qubit_box.clear()
                for q in range(qubits):
                    self.qubit_box.addItem(self.ctx.document.model.qubit_label(q), q)
            self.qubit_box.setCurrentIndex(min(insp.qubit, max(qubits - 1, 0)))
            for key in ("reset", "prev", "next", "end", "play"):
                self.buttons[key].setEnabled(usable)
            self.pin_button.setEnabled(usable)
            self.pinned_kind_box.setVisible(insp.mode == MODE_PINNED)
            self.pinned_kind_box.setCurrentIndex((IDEAL, NOISY).index(insp.pinned_effective_kind))
            noisy_item = self.pinned_kind_box.model().item(1)  # type: ignore[attr-defined]
            noisy_item.setEnabled(has_noise or tl is None)
            pinned = usable and insp.mode == MODE_PINNED
            self.slider.set_base(min(insp.base_step, maximum) if pinned else None)
            self.buttons["play"].setText("⏸" if insp.playing else "⏵")
            self._sync_transport_icons()
            self.buttons["reset"].setEnabled(usable and insp.step > 0)
            self.buttons["prev"].setEnabled(usable and insp.step > 0)
            at_end = usable and insp.step >= insp.last_step
            self.buttons["next"].setEnabled(usable and not at_end)
            self.buttons["end"].setEnabled(usable and not at_end)
            self.step_label.setText(self._step_text())
            total = insp.last_step if tl is not None else insp.num_steps
            self.notes.set_least(self.ctx.tr("inspect.step.plain", step=total, total=total))
            self._show_status()
        finally:
            self._syncing = False

    def _step_text(self) -> str:
        insp, tr = self.insp, self.ctx.tr
        total = insp.last_step if insp.timeline is not None else insp.num_steps
        stage = tr(f"inspect.stage.{insp.stage()}")
        plain = tr("inspect.step.plain", step=insp.step, total=total)
        if insp.status == LOADING:
            return f"{plain} · {tr('inspect.status.loading')}"
        if insp.step == 0:
            # 第 0 步的階段一定是「初始態」，文字開頭已經寫了，不再重複（原本是「初始態 …· 初始態」，
            # 窄的時候還因此被縮略掉一半）
            return tr("inspect.step.initial", total=total)
        tl = insp.timeline
        if tl is None or tl.revision != self.ctx.document.revision or insp.step > tl.num_steps:
            return plain
        info = tl.steps[insp.step - 1]
        model = self.ctx.document.model
        qubits = ",".join(model.qubit_label(q) for q in info.qubits)
        text = tr(
            "inspect.step.gate",
            step=insp.step,
            total=total,
            gate=self.ctx.gate_full(info.gate),
            qubits=qubits,
        )
        return f"{text} · {stage}"

    def _show_status(self) -> None:
        if self.insp.status == LOADING:  # 寫在步驟後面；每次編輯都多一行又收掉，看起來在閃
            return
        text = self._status_text()
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def _status_text(self) -> str:
        insp, tr = self.insp, self.ctx.tr
        if insp.status == TOOLARGE:
            return tr("inspect.error.size")
        tl = insp.timeline
        if tl is None:
            return ""
        parts: list[str] = []
        if tl.blocked_reason:
            parts.append(tr(f"inspect.blocked.{tl.blocked_reason}", step=tl.last_step + 1))
        if insp.mode == MODE_PINNED:
            parts.append(tr("inspect.pinned.status", step=min(insp.base_step, tl.last_step)))
        wants_noisy = insp.mode == MODE_IDEAL_NOISY or (
            insp.mode == MODE_PINNED and insp.pinned_kind == NOISY
        )
        if wants_noisy and not tl.has_noisy:
            parts.append(tr(f"inspect.noisy_missing.{tl.noisy_reason}"))
        elif any(s.gate in ("measure", "reset") for s in tl.steps[: max(insp.step, 0)]):
            parts.append(tr("inspect.ensemble"))
        if insp.break_hit is not None and insp.break_hit.step == insp.step:
            parts.insert(0, tr("inspect.checks.status.stopped", step=insp.step))
        failed = insp.failed_assertions()
        if failed:
            parts.append(tr("inspect.checks.status.failed", count=len(failed)))
        return "  ".join(parts)

    # 球 ----------------------------------------------------
    def _options(self) -> BlochOptions:
        s = self.ctx.settings
        return BlochOptions(**{name: s.get(f"bloch.show_{name}") for name in BLOCH_TOGGLES})

    def reset_view(self) -> None:
        """兩顆球一起回到逐步檢視的初始角度與縮放。"""
        self._view, self._roll = INITIAL_BLOCH_VIEW, 0.0
        self._glide.to(*INITIAL_BLOCH_VIEW, 0.0, zoom=1.0)

    def _render_spheres(self, pair: PairView) -> None:
        tr = self.ctx.tr
        q = min(self.insp.qubit, self.ctx.document.model.num_qubits - 1)
        vectors: list[tuple[float, float, float]] = []
        names: list[str] = []
        for snap, side in ((pair.left, "left"), (pair.right, "right")):
            if snap is not None and q < len(snap.bloch):
                vectors.append(snap.bloch[q])
                qubit = self.ctx.document.model.qubit_label(q)
                names.append(f"{self._side(pair, side)}{BLOCH_NAME_SEPARATOR}{qubit}")
        if not vectors:
            return
        labels = {
            key: tr(f"results.bloch.{key}")
            for key in ("qubit", "radius", "theta", "phi", "undefined")
        }
        tokens = current_tokens(self.ctx)
        fig = self.figure.figure
        in_place = (
            fig is not None
            and len(vectors) == len(getattr(fig, "_qcs_bloch", ()))
            and update_bloch_figure(fig, vectors, tokens, labels=labels, options=self._options())
        )
        if not in_place:
            single = getattr(fig, "_qcs_bloch", ())
            split_from = (
                single[0].ax.get_position(original=True).bounds
                if len(single) == 1 and len(vectors) == 2 and self._motion()
                else None
            )
            current = self.figure.current_view()
            if current is not None:
                self._view, self._roll = current, self.figure.current_roll()
            self.figure.set_figure(
                bloch_figure(
                    vectors,
                    tokens,
                    labels=labels,
                    options=self._options(),
                    view=self._view,
                    roll=self._roll,
                ),
                relayout=self._relayout_spheres,
            )
            self.figure.figure._qcs_split_from = split_from
            self.figure.enable_rotation()
            self.figure.canvas.mpl_connect(
                "button_press_event", lambda _event: self._glide.cancel()
            )
        fig = self.figure.figure
        name_bloch_spheres(fig, names)  # 「前／後 · q[0]」：兩顆球永遠看得出誰是誰
        self._relayout_spheres(fig)
        self._last_vectors = vectors
        self._retarget_springs(vectors)

    def _relayout_spheres(self, fig) -> None:
        bloch_relayout(fig)
        if fig is self.figure.figure and getattr(fig, "_qcs_split_from", None) is not None:
            fig._qcs_split_targets = [
                sphere.ax.get_position(original=True).bounds for sphere in fig._qcs_bloch
            ]
            self._position_split(fig, getattr(fig, "_qcs_split_progress", 0.0))

    @staticmethod
    def _position_split(fig, progress: float) -> None:
        start = fig._qcs_split_from
        for sphere, target in zip(fig._qcs_bloch, fig._qcs_split_targets, strict=True):
            bounds = [a + (b - a) * progress for a, b in zip(start, target, strict=True)]
            sphere.ax.set_position(bounds)
        fig._qcs_split_progress = progress
        if progress == 1.0:
            fig._qcs_split_from = None

    def _motion(self) -> bool:
        return self.ctx.settings.get("appearance.motion") == "on"

    # 箭頭動畫：每根箭頭一個彈簧（app/spring.py）。換步驟只是換「目標」，位置與速度不動，
    # 所以連按、或動畫跑到一半改點別的步驟，都是從目前的樣子繼續走，不會停頓或跳回起點
    def _retarget_springs(self, vectors: list[tuple[float, float, float]]) -> None:
        old = self._springs
        springs: list[ArrowSpring] = []
        for i, target in enumerate(vectors):
            if len(old) == len(vectors):
                prev = old[i]
            elif len(old) == 1 and len(vectors) == 2 and i == 1:
                prev = old[0]  # 初始態（一顆球）→ 有「前」「後」兩顆：原本那顆球是「後」
            elif len(old) == 2 and len(vectors) == 1:
                prev = old[1]
            else:
                prev = None
            if prev is None:
                # 第一次畫：直接放好；之後新出現的球：長度從 0 長出來、整顆淡入
                springs.append(ArrowSpring.entering(target) if old else ArrowSpring(target))
            else:
                prev.retarget(target, fade=1.0)
                springs.append(prev)
        if not self._motion():
            for spring in springs:
                spring.snap()
        self._springs = springs
        self._draw_spheres()
        self._apply_springs()
        self._sync_spring_timer()

    def _draw_spheres(self) -> None:
        """球的版面沒變就只重畫箭頭與文字。3D 球面每步整張重畫會讓 Windows 的堆積區越來越碎（issue #73）。"""
        fig = self.figure.figure
        layout = (
            fig,
            tuple(
                (
                    *sphere.ax.get_position(original=True).bounds,
                    getattr(sphere.ax, "_qcs_fade", 1.0),
                )
                for sphere in getattr(fig, "_qcs_bloch", ())
            ),
        )
        if layout == self._sphere_layout:
            self.figure.canvas.draw_moving(lambda: bloch_moving_artists(fig))
        else:
            self._sphere_layout = layout
            self.figure.canvas.draw_idle()

    def _sync_spring_timer(self) -> None:
        """箭頭或指針有一個還沒到位就要跑；都停了才關掉。"""
        needle = self._needle
        moving = not all(spring.settled for spring in self._springs)
        if not moving and (needle is None or needle.settled):
            self._spring_timer.stop()
        elif not self._spring_timer.isActive():
            self._spring_clock = time.perf_counter()
            self._spring_timer.start()

    def _apply_springs(self) -> None:
        fig = self.figure.figure
        if fig is None or self.figure.canvas is None:
            return
        only_arrows = True
        # 新球淡入的同時，讓兩顆球從原本的位置滑到各自的欄位。
        if getattr(fig, "_qcs_split_from", None) is not None and len(self._springs) == 2:
            self._position_split(fig, self._springs[0].fade)
            only_arrows = False
        for i, spring in enumerate(self._springs):
            set_bloch_arrow(fig, i, spring.vector)
            sphere = fig._qcs_bloch[i] if i < len(getattr(fig, "_qcs_bloch", ())) else None
            if sphere is None:
                continue
            gap = abs(getattr(sphere.ax, "_qcs_fade", 1.0) - spring.fade)
            # 差一點點就不重算（設透明度要重算所有線條）；但停下來的最後一次一定要補到 1.0，
            # 不然球會永遠停在 99.9% 的透明度
            if gap > 1e-3 or (gap > 0 and spring.settled):
                set_bloch_sphere_opacity(fig, i, spring.fade)
                only_arrows = False
        self._shown_vectors = [spring.vector for spring in self._springs]
        if only_arrows:
            self.figure.canvas.draw_moving(lambda: bloch_moving_artists(fig))
        else:
            self._draw_spheres()

    def _spring_tick(self) -> None:
        now = time.perf_counter()
        dt = min(now - self._spring_clock, 0.05)  # 視窗被卡住一下，動畫不要一次跳一大段
        self._spring_clock = now
        omega = OMEGA
        if self.insp.playing:  # 播放得快就走得快，下一步來之前才追得上
            omega *= min(max(800.0 / max(self.insp.interval_ms, 1), 1.0), 3.0)
        if not all(spring.settled for spring in self._springs):  # 箭頭都停了就不重畫球，圖很重
            for spring in self._springs:
                spring.step(dt, omega)
            self._apply_springs()
        if self._needle is not None and not self._needle.settled:
            self._needle.step(dt, omega)
            self.dial.set_needle(self._needle.angle)
        self._sync_spring_timer()

    def _stop_springs(self) -> None:
        self._spring_timer.stop()
        for spring in self._springs:
            spring.snap()
        if self._needle is not None:
            self._needle.snap()
            self.dial.set_needle(self._needle.angle)

    # 結果分頁 ---------------------------------------------------
    def _render_page(self, page: str) -> None:
        if self.stack.currentIndex() != 1:
            return
        pair = self.insp.pair()
        if pair is None:
            return
        self._page_dirty[page] = False
        render = {
            "metrics": self._render_metrics,
            "prob": self._render_prob,
            "phase": self._render_phase,
            "entangle": self._render_entangle,
            "checks": lambda _pair: self.checks_page.refresh(),
            "optimize": lambda _pair: self.optimize_page.refresh(),
        }[page]
        if page in ("metrics", "phase"):
            with (self.metrics if page == "metrics" else self.phase_table).filling():
                render(pair)
        else:
            render(pair)

    def _angle_unit(self) -> str:
        return self.ctx.settings.get("edit.angle_unit")

    def eventFilter(self, obj, event) -> bool:
        """表格的懸停提示：滑鼠移到有說明的格子上就顯示圓角提示框，離開就收起來。"""
        kind = event.type()
        # 拉動分隔線，或上面的控制列換行把內容往下推
        if obj in (self._area, self._host, self._curve_host):
            if kind in (QEvent.Type.Resize, QEvent.Type.Move):
                self._fit_heights()
        elif kind == QEvent.Type.MouseMove:
            for table in (self.metrics, self.phase_table):
                if obj is table.viewport():
                    item = table.itemAt(event.position().toPoint())
                    tip = item.data(TIP_ROLE) if item is not None else None
                    if tip:
                        title, body = tip
                        show_tip(
                            body,
                            event.globalPosition().toPoint(),
                            current_tokens(self.ctx),
                            title=title,
                        )
                    else:
                        hide_tip()
                    break
        elif kind in (QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.Wheel):
            hide_tip()
        return super().eventFilter(obj, event)

    def _render_metrics(self, pair: PairView) -> None:
        tr = self.ctx.tr
        q = min(self.insp.qubit, self.ctx.document.model.num_qubits - 1)
        ql = self.ctx.document.model.qubit_label(q)
        unit = self._angle_unit()
        lf, rt, d = pair.left, pair.right, pair.delta
        self.metrics.setHorizontalHeaderLabels(
            [
                tr("inspect.col.metric"),
                self._side(pair, "left"),
                self._side(pair, "right"),
                tr("inspect.col.change"),
            ]
        )
        rows: list[tuple[str, ...]] = []  # 名稱, 左, 右, 變化, 提示
        bl = lf.bloch[q] if lf is not None else None
        br = rt.bloch[q] if rt is not None else None
        rl = math.sqrt(sum(c * c for c in bl)) if bl is not None else None
        rr = math.sqrt(sum(c * c for c in br)) if br is not None else None
        az_l = bloch_azimuth(bl) if bl is not None else None
        az_r = bloch_azimuth(br) if br is not None else None
        # 一個分量一列：寫成 (x, y, z) 一長串，會把「作用後」「變化」兩欄擠到畫面外
        for i, axis in enumerate("xyz"):
            rows.append(
                (
                    tr("inspect.m.bloch", axis=axis, q=ql),
                    format_number(bl[i] if bl is not None else None),
                    format_number(br[i] if br is not None else None),
                    format_number(d.bloch_diff[q][i] if d is not None else None),
                    tr("inspect.tip.bloch"),
                )
            )
        rows.append(
            (
                tr("inspect.m.radius", q=ql),
                format_number(rl),
                format_number(rr),
                # 長度的變化（有正負）：Bell 的 CNOT 讓 |r| 從 1 變成 0，是 −1
                format_number(rr - rl) if rl is not None and rr is not None else NA,
                tr("inspect.tip.radius"),
            )
        )
        rows.append(
            (
                tr("inspect.m.shift", q=ql),
                "",
                "",
                # 向量的位移（永遠 ≥ 0）：和長度的變化不同，旋轉也會有位移
                format_number(d.bloch_shift[q]) if d is not None else NA,
                tr("inspect.tip.shift"),
            )
        )
        rows.append(
            (
                tr("inspect.m.azimuth", q=ql),
                format_angle(az_l, unit),
                format_angle(az_r, unit),
                format_angle(d.azimuth_diff[q], unit) if d is not None else NA,
                tr("inspect.tip.azimuth"),
            )
        )
        rows.append(
            (
                tr("inspect.m.purity_q", q=ql),
                format_number((1 + rl * rl) / 2) if rl is not None else NA,
                format_number((1 + rr * rr) / 2) if rr is not None else NA,
                format_number(((1 + rr * rr) - (1 + rl * rl)) / 2)
                if rl is not None and rr is not None
                else NA,
                tr("inspect.tip.purity_q"),
            )
        )
        rows.append(
            (
                tr("inspect.m.purity"),
                format_number(lf.purity) if lf else NA,
                format_number(rt.purity) if rt else NA,
                format_number(d.purity_diff) if d is not None else NA,
                tr("inspect.tip.purity"),
            )
        )
        rows.append(
            (
                tr("inspect.m.fidelity"),
                "",
                "",
                format_number(d.fidelity) if d is not None else NA,
                tr("inspect.tip.fidelity"),
            )
        )
        rows.append(
            (
                tr("inspect.m.trace_distance"),
                "",
                "",
                format_number(d.trace_distance) if d is not None else NA,
                tr("inspect.tip.trace_distance"),
            )
        )
        tvd_key = "inspect.m.tvd_noise" if pair.mode == MODE_IDEAL_NOISY else "inspect.m.tvd"
        rows.append(
            (
                tr(tvd_key),
                "",
                "",
                format_number(d.tvd) if d is not None else NA,
                tr("inspect.tip.tvd"),
            )
        )
        phase_ok = d is not None and d.phase_diff is not None
        rows.append(
            (
                tr("inspect.m.phase_ref"),
                "",
                "",
                basis_label(d.phase_reference, self.ctx.document.model.num_qubits)
                if phase_ok and d.phase_reference is not None
                else NA,
                tr("inspect.tip.phase_ref"),
            )
        )
        table = self.metrics
        table.setRowCount(len(rows))
        hint = tr("inspect.initial_hint") if pair.reason == "initial" else ""
        for r, (*cells, tip) in enumerate(rows):
            body = f"{tip}\n\n{hint}" if hint else tip
            for col, text in enumerate(cells):
                table.put(r, col, text).setData(TIP_ROLE, (cells[0], body))

    def _render_prob(self, pair: PairView) -> None:
        tr = self.ctx.tr
        n = self.ctx.document.model.num_qubits
        series: dict[str, dict[str, float]] = {}
        for snap, side in ((pair.left, "left"), (pair.right, "right")):
            if snap is not None:
                series[self._side(pair, side)] = {
                    format(i, f"0{n}b"): float(p) for i, p in enumerate(snap.probabilities)
                }
        if not series:
            return
        sampled = self._prob_samples = self._sampled_counts(pair)
        if sampled is not None:
            counts, shots = sampled
            total = sum(counts.values()) or 1
            series[tr("inspect.prob.sampled.short", shots=f"{shots:,}")] = {
                k: v / total for k, v in counts.items()
            }
        fig = histogram_figure(
            series,
            n,
            current_tokens(self.ctx),
            mode="prob",
            size=(5.0, 3.0),
            title=tr("inspect.prob.title"),
            value_labels=n <= 3,
            compact=True,
        )
        self.prob_view.set_figure(fig)
        self.prob_view.set_tips(self.prob_tip, current_tokens(self.ctx))

    def prob_tip(self, event) -> tuple[str, str] | None:
        """滑鼠指著的長條：（基底態, 每一組的機率）。位元多時長條上標不下數字。"""
        fig = self.prob_view.figure
        found = histogram_bar_at(fig, event.inaxes, event.xdata, event.ydata)
        if found is None:
            return None
        state, values = found
        tr, names = self.ctx.tr, list(values)
        if self._prob_samples is not None:  # 圖例放不下「估計值」，在這裡說
            names[-1] = tr("inspect.prob.sampled", shots=f"{self._prob_samples[1]:,}")
        rows = zip(names, values.values(), strict=True)
        return state, "\n".join(tr("inspect.prob.tip", name=n, prob=f"{p:.4f}") for n, p in rows)

    def _sampled_counts(self, pair: PairView) -> tuple[dict[str, int], int] | None:
        """最後一步才附上「取樣的計數」：那是有限 shots 的估計（有 √(p(1−p)/N) 的波動），
        和旁邊用狀態算出的解析機率是兩回事，圖例明確標示。中間的步驟沒有取樣結果。

        只在結果沒有過期（電路與設定都沒改過）、沒有測量元件（計數是古典位元，和基底態對不上）時附上。
        重新執行的途中，原本的結果仍然對得上這個電路。"""
        ctx = self.ctx
        result = ctx.results.result
        tl = self.insp.timeline
        if (
            result is None
            or tl is None
            or pair.step != tl.num_steps
            or result.measure_bits
            or "Z" not in result.bases
            or ctx.results.is_stale(ctx.current_config_hash())
        ):
            return None
        br = result.bases["Z"]
        use_noisy = pair.mode == MODE_IDEAL_NOISY and br.noisy_counts is not None
        counts = br.noisy_counts if use_noisy else br.ideal_counts
        return (counts, result.shots) if counts else None

    def _render_phase(self, pair: PairView) -> None:
        tr = self.ctx.tr
        n = self.ctx.document.model.num_qubits
        unit = self._angle_unit()
        lf, rt, d = pair.left, pair.right, pair.delta
        table = self.phase_table
        for column in (3, 4, 5):
            table.reserve(column, format_angle(-2.5, unit))
        table.setHorizontalHeaderLabels(
            [
                tr("inspect.col.state"),
                f"p · {self._side(pair, 'left')}",
                f"p · {self._side(pair, 'right')}",
                f"φ · {self._side(pair, 'left')}",
                f"φ · {self._side(pair, 'right')}",
                tr("inspect.col.dphi"),
            ]
        )
        self._phase_basis = phase_rows(lf, rt)
        table.setRowCount(len(self._phase_basis))
        tokens = current_tokens(self.ctx)
        highlight = QColor(tokens["color.accent-container"])
        for r, i in enumerate(self._phase_basis):
            table.put(r, 0, basis_label(i, n))
            table.put(r, 1, format_number(lf.probabilities[i]) if lf else NA)
            table.put(r, 2, format_number(rt.probabilities[i]) if rt else NA)
            for col, snap in ((3, lf), (4, rt)):
                phase = snap.phases[i] if snap is not None and snap.phases is not None else None
                item = table.put(r, col, format_angle(phase, unit))
                if phase is not None:
                    item.setForeground(QColor(phase_text_color(phase, tokens)))
                    item.setData(
                        TIP_ROLE, (tr("inspect.col.phase_cell"), tr("inspect.tip.phase_cell"))
                    )
            dphi = d.phase_diff[i] if d is not None and d.phase_diff is not None else None
            item = table.put(r, 5, format_angle(dphi, unit))
            item.setData(TIP_ROLE, (tr("inspect.col.dphi"), tr("inspect.tip.dphi")))
            if dphi is not None and abs(dphi) > PHASE_HIGHLIGHT:
                item.setBackground(QBrush(highlight))  # 相位差高亮；粗體不靠顏色也看得出來
                font = item.font()
                font.setBold(True)
                item.setFont(font)
        if self._phase_row >= len(self._phase_basis):
            self._phase_row = 0
        if self._phase_basis:
            table.selectRow(self._phase_row)
        self.dial.set_colors(phase_base(tokens), tokens["color.text"], tokens["color.text-muted"])
        self._update_dial(animate=self._motion())

    def _phase_selected(self) -> None:
        rows = self.phase_table.selectionModel().selectedRows()
        if rows:
            self._phase_row = rows[0].row()
            self._update_dial(animate=False)

    def _update_dial(self, *, animate: bool) -> None:
        pair = self.insp.pair()
        if pair is None or not self._phase_basis or self._phase_row >= len(self._phase_basis):
            self.dial.set_phases(None, None)
            self._aim_needle(None, None, animate=False)
            return
        i = self._phase_basis[self._phase_row]

        def phase_of(snap: StateSnapshot | None) -> float | None:
            return snap.phases[i] if snap is not None and snap.phases is not None else None

        # 轉盤的兩根指針用「同一個共同參考基底態」量相位，全域相位不會讓它亂轉
        before = after = None
        d = pair.delta
        if d is not None and d.phase_diff is not None and d.phase_reference is not None:
            ref = d.phase_reference
            lp = pair.left.phases if pair.left is not None else None
            if (
                lp is not None
                and lp[i] is not None
                and lp[ref] is not None
                and d.phase_diff[i] is not None
            ):
                before = wrap_pi(lp[i] - lp[ref])
                after = before + d.phase_diff[i]
        elif pair.left is None:  # 初始態：沒有「前」，只畫「後」
            after = phase_of(pair.right)
        else:
            before, after = phase_of(pair.left), phase_of(pair.right)
        self.dial.set_phases(before, after)
        self._aim_needle(before, after, animate=animate)

    def _aim_needle(self, before: float | None, after: float | None, *, animate: bool) -> None:
        """指針轉到 after。和布洛赫箭頭同一種彈簧、同一個計時器：兩邊同時起步、同時到位，
        連按下一步時也一樣從現在的角度與速度接著轉。"""
        if after is None:  # 相位沒有定義：不畫指針，下次出現時重新開始
            self._needle = None
            return
        if self._needle is None:
            self._needle = AngleSpring(after if before is None else before)
        self._needle.retarget(after)
        if not animate:
            self._needle.snap()
        self.dial.set_needle(self._needle.angle)
        self._sync_spring_timer()

    # 糾纏 ---------------------------------------------------
    def _on_document_for_hints(self, _revision: int) -> None:
        """最佳化頁只看電路、不等時間軸：電路一改就重畫（不然新時間軸算好前會顯示過期的提示）。"""
        if (
            self.isVisible()
            and self.page_control.value == "optimize"
            and self.stack.currentIndex() == 1
        ):
            self.optimize_page.refresh()

    def _on_checks_changed(self) -> None:
        """斷點、斷言改了（不動 revision，所以不會經過一般的重畫）：重畫檢查頁與狀態列。"""
        self._page_dirty["checks"] = True
        if self.isVisible():
            if self.page_control.value == "checks":
                self._render_page("checks")
            self._show_status()

    def _on_curve_changed(self) -> None:
        """曲線算好了、或二分改了：在看「糾纏」頁就重畫，不然等切過去再畫。"""
        self._page_dirty["entangle"] = True
        if self.isVisible() and self.page_control.value == "entangle":
            self._render_page("entangle")

    def _on_samples_changed(self) -> None:
        """有新的取樣結果，或設定改了讓結果過期（或恢復有效）：最後一步的機率圖多一組或少一組。"""
        pair = self.insp.pair()
        if pair is None or self._sampled_counts(pair) == self._prob_samples:
            return
        self._page_dirty["prob"] = True
        if not self.isVisible():
            self._dirty = True
        elif self.page_control.value == "prob":
            self._render_page("prob")

    def _partition_text(self) -> str:
        model = self.ctx.document.model
        part = self.insp.partition
        rest = [q for q in range(model.num_qubits) if q not in part]

        def names(qubits: list[int]) -> str:
            labels = [model.qubit_label(q) for q in qubits]
            if len(labels) <= PARTITION_LIST_MAX:
                return ",".join(labels)
            return self.ctx.tr(
                "inspect.curve.partition.more", first=labels[0], last=labels[-1], count=len(labels)
            )

        return self.ctx.tr("inspect.curve.partition", a=names(list(part)), b=names(rest))

    def _fill_partition_menu(self) -> None:
        """每個量子位元一個勾選項（勾＝在 A）；最後一項還原預設。"""
        menu, model = self.partition_menu, self.ctx.document.model
        menu.clear()
        part = set(self.insp.partition)
        for q in range(model.num_qubits):
            action = QAction(model.qubit_label(q), menu)
            action.setCheckable(True)
            action.setChecked(q in part)
            action.setObjectName(f"InspectPartition_{q}")
            action.toggled.connect(lambda on, q=q: self._toggle_partition(q, on))
            menu.addAction(action)
        menu.addSeparator()
        reset = QAction(self.ctx.tr("inspect.curve.partition_reset"), menu)
        reset.setObjectName("InspectPartitionReset")
        reset.triggered.connect(
            lambda _c=False: self.insp.set_partition(default_partition(model.num_qubits))
        )
        menu.addAction(reset)

    def _toggle_partition(self, qubit: int, on: bool) -> None:
        part = set(self.insp.partition)
        part = part | {qubit} if on else part - {qubit}
        # 不合法（A 空了或變成全部）就不改：下次打開選單，勾選狀態會照實際的二分重建
        self.insp.set_partition(part)
        self.partition_button.setText(self._partition_text())

    def _show_curve_message(self, title: str, body: str) -> None:
        self.curve_empty.title_label.setText(title)
        self.curve_empty.set_body(body)
        self.curve_stack.setCurrentIndex(0)
        self.curve_note.setText("")
        self._curve_fig_key = None

    def _render_entangle(self, _pair: PairView | None = None) -> None:
        insp, tr = self.insp, self.ctx.tr
        n = self.ctx.document.model.num_qubits
        measure = insp.curve_measure
        if self.measure_control.value != measure:
            self.measure_control.set_value(measure)
        self.partition_button.setText(self._partition_text() if n >= 2 else "")
        self.partition_button.setEnabled(n >= 2)
        if n < 2:
            self._show_curve_message(
                tr("inspect.curve.one_qubit.title"), tr("inspect.curve.one_qubit.body")
            )
            return
        if insp.curve_failed():
            self._show_curve_message(
                tr("inspect.curve.error.title"),
                tr("inspect.curve.error.body", detail=insp.curve_error or ""),
            )
            return
        if not insp.curve_ready():
            self.runner.ensure_curve()
            self._show_curve_message(
                tr("inspect.curve.loading.title"), tr("inspect.curve.loading.body")
            )
            self._page_dirty["entangle"] = True  # 算好時 curve_changed 會再畫
            return
        data = insp.curve
        assert data is not None
        step = min(insp.step, int(data.ideal.steps[-1]))
        key = (data, measure)  # 存資料本身（不是 id）：舊資料被回收後 id 可能被新資料重用
        fig = self.curve_view.figure
        old = self._curve_fig_key
        if old is None or old[0] is not data or old[1] != measure or fig is None:
            y_key = (
                "inspect.curve.y.negativity" if measure == NEGATIVITY else "inspect.curve.y.entropy"
            )
            fig = entanglement_figure(
                data.ideal,
                data.noisy,
                measure,
                n,
                current_tokens(self.ctx),
                cursor=step,
                labels={
                    "ideal": tr("inspect.curve.ideal"),
                    "noisy": tr("inspect.curve.noisy"),
                    "x": tr("inspect.curve.axis"),
                    "y": tr(y_key),
                    "mixed": tr("inspect.curve.mixed"),
                },
            )
            self.curve_view.set_figure(fig, relayout=curve_relayout)
            assert self.curve_view.canvas is not None
            self.curve_view.canvas.mpl_connect("button_press_event", self._curve_clicked)
            self._curve_fig_key = key
        else:
            set_curve_cursor(fig, step)
            if self.curve_view.canvas is not None:
                self.curve_view.canvas.draw_idle()
        self.curve_stack.setCurrentIndex(1)
        self.curve_note.setText(self._curve_note(data, measure, step))

    def _curve_note(self, data, measure: str, step: int) -> str:
        """游標那一步的數值，加上這種量該怎麼讀。"""
        tr = self.ctx.tr
        symbol = "E_N" if measure == NEGATIVITY else "S"
        values = []
        for curve, label in (
            (data.ideal, "inspect.curve.ideal"),
            (data.noisy, "inspect.curve.noisy"),
        ):
            point = curve.at(step) if curve is not None else None
            if point is not None:
                value = point.negativity if measure == NEGATIVITY else point.entropy
                values.append(f"{tr(label)} {symbol} = {format_number(value)}")
        lines = [tr("inspect.curve.value", step=step, values=" · ".join(values))] if values else []
        if measure == NEGATIVITY:
            lines.append(tr("inspect.curve.note.negativity"))
        else:
            mixed = (~data.ideal.pure).any() or (
                data.noisy is not None and (~data.noisy.pure).any()
            )
            lines.append(tr("inspect.curve.note.mixed" if mixed else "inspect.curve.note.pure"))
        return "\n".join(lines)

    def _curve_clicked(self, event) -> None:
        """點曲線：游標跳到最近的那一步。"""
        fig = self.curve_view.figure
        if fig is None or event.inaxes is None or self.insp.status != READY:
            return
        step = curve_step_at(fig, event.xdata)
        if step is not None:
            self.insp.set_step(step)

    # ── 畫布上的游標標線 ────────────────────────────────
    def _apply_marker(self) -> None:
        view = self.ctx.services.get("canvas_view")
        if view is not None and hasattr(view, "set_step_marker"):
            view.set_step_marker(
                self.insp.current_column() if self.insp.timeline else None,
                self.insp.marker_is_partial(),
            )

    def _clear_marker(self) -> None:
        view = self.ctx.services.get("canvas_view")
        if view is not None and hasattr(view, "set_step_marker"):
            view.set_step_marker(None)

    # ── 鍵盤 ───────────────────────────────────────────
    def keyPressEvent(self, event: QKeyEvent) -> None:
        mapping = {
            Qt.Key.Key_Right: "inspect.step_next",
            Qt.Key.Key_Left: "inspect.step_prev",
            Qt.Key.Key_Home: "inspect.step_reset",
            Qt.Key.Key_End: "inspect.step_end",
            Qt.Key.Key_Space: "inspect.play_toggle",
        }
        command = mapping.get(Qt.Key(event.key()))
        if command is not None and self.insp.status == READY:
            self.ctx.run_command(command)
            event.accept()
            return
        super().keyPressEvent(event)
