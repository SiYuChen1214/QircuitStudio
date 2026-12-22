"""「轉譯」面板：同一個電路，換基底閘組與連線限制，比較最佳化等級 0～3 的深度與閘數，並看轉譯後的電路。

- 純檢視，和模擬隔離（鐵則 9：模擬永遠是 optimization_level=0）；這裡的結果不會回頭影響任何模擬。
- 改電路或選項就自動重新轉譯（面板看得到的時候；稍微等一下，連續編輯不會每一下都算）。
- 轉譯在背景執行緒，結果帶 revision；算的時候電路又改了就丟掉重算（鐵則 7）。
- 計算在 `qcs.core.sim.transpile_view`（不需要 Qt、有單獨的測試）；這裡只負責選項與顯示。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from qcs.app.context import AppContext
from qcs.app.paths import free_path
from qcs.core.io.exports import write_csv
from qcs.core.sim import SimCancelled
from qcs.core.sim.transpile_view import (
    BASIS_PRESETS,
    DEFAULT_SEED,
    MAX_DEVICE_QUBITS,
    TOPOLOGIES,
    TranspileRequest,
    TranspileResult,
    TranspileSetup,
    TranspileViewError,
    parse_gates,
    run_transpile_view,
    setup_from_backend,
    summary_rows,
)
from qcs.gui.metrics import TRANSPILE_LEFT_WIDTH, space
from qcs.gui.motion import MotionStackedLayout
from qcs.gui.panels.results import current_tokens
from qcs.gui.widgets.cards import Card
from qcs.gui.widgets.controls import SegmentedControl

_JOBS: set[QThread] = set()
_CONNECTED = False
DEBOUNCE_MS = 250
SHOW_DELAY_MS = 1500  # 面板剛顯示時，延後多久才自動轉譯
MPL_MAX_GATES = 150  # 圖形版的閘太多會畫很久（在介面執行緒），超過就請使用者看文字
_TOPOLOGY_KEYS = [t for t in TOPOLOGIES if t != "edges"] + ["backend"]
_SIZED = ("line", "ring", "grid", "star")  # 位元數可以自己指定的連線方式
LEVEL_ROWS = ("original", 0, 1, 2, 3)


def wait_for_jobs() -> None:
    for job in list(_JOBS):
        job.cancel()
        job.wait(10000)


def text_drawing(circuit) -> str:
    """Qiskit 文字版電路圖：不折行（水平捲動），沒用到的線不畫（假後端有 127 條線）。

    用 pythonw（桌面捷徑）啟動時 `sys.stdout` 是 None，而 Qiskit 的文字繪圖會去讀
    `sys.stdout.encoding`（`draw()` 沒有參數可以改），所以畫的這一瞬間換上一個記憶體裡的替身。
    """
    import contextlib
    import io
    import sys

    with contextlib.ExitStack() as stack:
        if sys.stdout is None:
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        return str(circuit.draw("text", fold=-1, idle_wires=False))


class TranspileJob(QThread):
    succeeded = Signal(object)
    failed = Signal(object)
    was_cancelled = Signal()

    def __init__(self, request: TranspileRequest) -> None:
        super().__init__()
        self.request = request
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            self.succeeded.emit(run_transpile_view(self.request, cancelled=lambda: self._cancel))
        except SimCancelled:
            self.was_cancelled.emit()
        except Exception as exc:
            self.failed.emit(exc)


class TranspilePanel(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("TranspilePanel")
        self.ctx = ctx
        global _CONNECTED
        if not _CONNECTED and QApplication.instance() is not None:
            QApplication.instance().aboutToQuit.connect(wait_for_jobs)
            _CONNECTED = True
        tr = ctx.tr
        self._result: TranspileResult | None = None
        self._closing = False
        self._job: TranspileJob | None = None
        self._backend: TranspileSetup | None = None  # 從假後端帶入的裝置（基底閘與連線）
        self._row = 2  # 目前顯示哪一列（0 = 原電路，1～4 = 等級 0～3）
        self._dirty = True
        self._rerun = False
        self._filling = False  # 程式在改欄位（不是使用者），不要觸發重新轉譯
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self.run)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="TranspileCard")
        outer.addWidget(card)
        # 主要按鈕固定在面板頂部（捲動區外面）：選項欄一頁放不下，原本在最底下的「轉譯」要往下捲才按得到
        buttons = QHBoxLayout()
        card.body.addLayout(buttons)
        columns = QHBoxLayout()
        card.body.addLayout(columns, 1)
        # 面板放在比較矮的停靠區時，左邊的選項一頁放不下：用捲動區包起來
        left_box = QWidget()
        left, right = QVBoxLayout(left_box), QVBoxLayout()
        left.setContentsMargins(0, 0, space(self.ctx, 2), 0)
        left_scroll = QScrollArea()
        left_scroll.setObjectName("TranspileOptionsScroll")
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setWidget(left_box)
        left_scroll.viewport().setAutoFillBackground(False)
        left_box.setAutoFillBackground(False)
        left_scroll.setFixedWidth(TRANSPILE_LEFT_WIDTH)
        columns.addWidget(left_scroll, 0)
        columns.addLayout(right, 1)

        # ── 左：目標裝置 ──
        self.basis_box = QComboBox()
        self.basis_box.setObjectName("TranspileBasis")
        for key in (*BASIS_PRESETS, "custom"):
            self.basis_box.addItem(tr(f"transpile.basis.{key}"), key)
        self.basis_box.currentIndexChanged.connect(lambda _i: self._basis_changed())
        left.addWidget(QLabel(tr("transpile.basis")))
        left.addWidget(self.basis_box)
        self.gates_edit = QLineEdit()
        self.gates_edit.setObjectName("TranspileGates")
        self.gates_edit.setPlaceholderText(tr("transpile.gates.placeholder"))
        self.gates_edit.textEdited.connect(self._gates_edited)
        self.gates_edit.editingFinished.connect(self._schedule)
        left.addWidget(self.gates_edit)

        self.topology_box = QComboBox()
        self.topology_box.setObjectName("TranspileTopology")
        for key in _TOPOLOGY_KEYS:
            self.topology_box.addItem(tr(f"transpile.topology.{key}"), key)
        self.topology_box.currentIndexChanged.connect(lambda _i: self._topology_changed())
        # 「假後端」這一項要先從假後端帶入裝置才能選
        self.topology_box.model().item(_TOPOLOGY_KEYS.index("backend")).setEnabled(False)
        left.addWidget(QLabel(tr("transpile.topology")))
        left.addWidget(self.topology_box)
        self.device_spin = QSpinBox()
        self.device_spin.setObjectName("TranspileDeviceQubits")
        self.device_spin.setRange(0, MAX_DEVICE_QUBITS)
        self.device_spin.setSpecialValueText(tr("transpile.device_qubits.auto"))
        self.device_spin.valueChanged.connect(lambda _v: self._schedule())
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("transpile.device_qubits")))
        row.addWidget(self.device_spin, 1)
        left.addLayout(row)

        self.backend_button = QPushButton(tr("transpile.backend.pick"))
        self.backend_button.setObjectName("TranspileBackend")
        self.backend_button.clicked.connect(lambda: self.pick_backend())
        left.addWidget(self.backend_button)

        self.seed_spin = QSpinBox()
        self.seed_spin.setObjectName("TranspileSeed")
        self.seed_spin.setRange(0, 2**31 - 1)
        self.seed_spin.setValue(DEFAULT_SEED)
        self.seed_spin.setToolTip(tr("transpile.seed.tip"))
        self.seed_spin.valueChanged.connect(lambda _v: self._schedule())
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("transpile.seed")))
        row.addWidget(self.seed_spin, 1)
        left.addLayout(row)

        self.run_button = QPushButton(tr("transpile.run"))
        self.run_button.setObjectName("TranspileRun")
        self.run_button.setProperty("qcsRole", "primary")
        self.run_button.clicked.connect(lambda: self.run())
        self.export_button = QPushButton(tr("transpile.export"))
        self.export_button.setObjectName("TranspileExport")
        self.export_button.clicked.connect(lambda: self.export_csv())
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.export_button)
        buttons.addStretch(1)
        self.note = QLabel("")
        self.note.setObjectName("TranspileNote")
        self.note.setWordWrap(True)
        self.note.setProperty("qcsRole", "muted")
        left.addWidget(self.note)
        left.addStretch(1)

        # ── 右：比較表＋電路 ──
        self.table = QTableWidget(len(LEVEL_ROWS), 4)
        self.table.setObjectName("TranspileTable")
        self.table.setHorizontalHeaderLabels(
            [tr(f"transpile.col.{c}") for c in ("depth", "size", "two_qubit", "equivalent")]
        )
        equiv_header = self.table.horizontalHeaderItem(3)
        if equiv_header is not None:  # 欄名縮成「等價」，完整意思放在提示
            equiv_header.setToolTip(tr("transpile.col.equivalent.tip"))
        self.table.setVerticalHeaderLabels(
            [tr("transpile.row.original")]
            + [tr("transpile.row.level", level=lv) for lv in LEVEL_ROWS[1:]]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        # 「雙位元閘」比其他欄名長：平均分配時在窄的面板裡被截成「雙位元」（實測 1280×720 只有
        # 47 px）。這一欄依欄名寬度，其他欄平分剩下的寬度
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        two_qubit_header = self.table.horizontalHeaderItem(2)
        if two_qubit_header is not None:
            two_qubit_header.setToolTip(tr("transpile.col.two_qubit.tip"))
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self._fit_table_height()
        self.table.currentCellChanged.connect(lambda r, _c, _pr, _pc: self._select_row(r))
        right.addWidget(self.table)
        self.detail = QLabel("")
        self.detail.setObjectName("TranspileDetail")
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right.addWidget(self.detail)

        controls = QHBoxLayout()
        self.view_control = SegmentedControl(
            [("text", tr("transpile.view.text")), ("figure", tr("transpile.view.figure"))], "text"
        )
        self.view_control.changed.connect(lambda _v: self._show_circuit())
        controls.addWidget(self.view_control)
        controls.addStretch(1)
        right.addLayout(controls)
        host = QWidget()
        self.stack = MotionStackedLayout(host, ctx)
        self.text = QPlainTextEdit()
        self.text.setObjectName("TranspileText")
        self.text.setReadOnly(True)
        self.text.setProperty("qcsRole", "code")
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        # 圖形版畫成圖片放進捲動區：電路有多寬就多寬，不縮小（縮小了字會疊在一起看不清楚）
        self.picture = QLabel()
        self.picture.setObjectName("TranspilePicture")
        self.picture.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.figure = QScrollArea()
        self.figure.setObjectName("TranspileFigure")
        self.figure.setWidget(self.picture)
        self.figure.setFrameShape(QScrollArea.Shape.NoFrame)
        self.figure.viewport().setAutoFillBackground(False)
        self.big_note = QLabel(tr("transpile.too_big"))
        self.big_note.setObjectName("TranspileTooBig")
        self.big_note.setWordWrap(True)
        self.big_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.big_note.setProperty("qcsRole", "muted")
        for w in (self.text, self.figure, self.big_note):
            self.stack.addWidget(w)
        right.addWidget(host, 1)

        ctx.document.changed.connect(lambda _r: self._schedule())
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(lambda _t: self._show_circuit())
        self._fill_basis("ibm_cx")
        self.table.selectRow(self._row)
        self._topology_changed(schedule=False)
        self._sync_buttons()
        self._show_pending()

    # ── 選項 ───────────────────────────────────────────
    def _fill_basis(self, key: str) -> None:
        """換基底閘組預設值：把閘清單填進欄位。"""
        self._filling = True
        try:
            self.basis_box.setCurrentIndex(self.basis_box.findData(key))
            if key in BASIS_PRESETS:
                self.gates_edit.setText(", ".join(BASIS_PRESETS[key]))
        finally:
            self._filling = False

    def _basis_changed(self) -> None:
        if self._filling:
            return
        key = self.basis_box.currentData()
        if key in BASIS_PRESETS:
            self._fill_basis(key)
        self._schedule()

    def _gates_edited(self, _text: str) -> None:
        """使用者自己改了閘清單：就是「自訂」。"""
        self._filling = True
        try:
            self.basis_box.setCurrentIndex(self.basis_box.findData("custom"))
        finally:
            self._filling = False

    def _topology_changed(self, schedule: bool = True) -> None:
        key = self.topology_box.currentData()
        self.device_spin.setEnabled(key in _SIZED)
        if schedule and not self._filling:
            self._schedule()

    def current_setup(self) -> TranspileSetup:
        gates = parse_gates(self.gates_edit.text())
        seed = self.seed_spin.value()
        topology = self.topology_box.currentData()
        if topology == "backend":
            if self._backend is None:
                raise TranspileViewError(self.ctx.tr("transpile.error.no_backend"))
            return replace(self._backend, basis_gates=gates, seed=seed)
        return TranspileSetup(gates, topology, self.device_spin.value(), (), seed)

    def pick_backend(self, name: str | None = None) -> None:
        """從假後端帶入基底閘與連線。name 給了就直接用（測試與命令）；否則開選擇視窗。"""
        if name is not None:
            self.use_backend(name)
            return
        from qcs.gui.panels.noise_panel import FakeBackendDialog

        dialog = FakeBackendDialog(self.ctx, self.window())

        def done() -> None:
            if dialog.chosen:
                self.use_backend(dialog.chosen)

        dialog.accepted.connect(done)
        self.ctx.services["transpile_backend_dialog"] = dialog
        dialog.open()

    def use_backend(self, name: str) -> None:
        try:
            setup = setup_from_backend(name)
        except Exception as exc:
            self.note.setText(self.ctx.tr("transpile.error.backend", name=name, reason=str(exc)))
            return
        self._backend = setup
        self.topology_box.model().item(_TOPOLOGY_KEYS.index("backend")).setEnabled(True)
        self._filling = True
        try:
            self.topology_box.setCurrentIndex(_TOPOLOGY_KEYS.index("backend"))
            self.gates_edit.setText(", ".join(setup.basis_gates))
            self.basis_box.setCurrentIndex(self.basis_box.findData("custom"))
        finally:
            self._filling = False
        self.topology_box.setItemText(
            _TOPOLOGY_KEYS.index("backend"),
            self.ctx.tr("transpile.topology.backend_named", name=name, n=setup.num_device_qubits),
        )
        self._topology_changed()

    # ── 執行 ───────────────────────────────────────────
    @property
    def running(self) -> bool:
        return self._job is not None and self._job.isRunning()

    def _sync_buttons(self) -> None:
        self.export_button.setEnabled(self._result is not None)

    def prepare_shutdown(self) -> TranspileJob | None:
        """取消重算及工作本身，不在介面執行緒等轉譯。"""
        self._closing = True
        self._rerun = False
        self._timer.stop()
        if self.running:
            self._job.cancel()
            return self._job
        return None

    def _schedule(self) -> None:
        if self._closing or self._filling:
            return
        if self.isVisible():
            self._timer.start()
        else:
            self._dirty = True

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._closing and (self._dirty or self._result is None):
            self._dirty = False
            # 剛被切出來（常常是切換工作區）先別算：轉譯會佔住 Python 的 GIL，
            # 馬上算介面就卡。等一下再開始，切換先順順地完成
            self._timer.start(SHOW_DELAY_MS)

    def build_request(self) -> TranspileRequest:
        return TranspileRequest(
            self.ctx.document.model.snapshot(),
            self.current_setup(),
            revision=self.ctx.document.revision,
        )

    def run(self) -> bool:
        """轉譯（按鈕、命令與自動更新共用）。算的時候又要算，就等這次結束再來一次。"""
        if self._closing:
            return False
        self._timer.stop()
        if self.running:
            self._rerun = True
            self._job.cancel()
            return False
        tr = self.ctx.tr
        try:
            request = self.build_request()
        except TranspileViewError as exc:
            self.note.setText(str(exc))
            return False
        if self.ctx.document.model.num_qubits < 1:
            return False
        job = TranspileJob(request)
        job.succeeded.connect(self._on_done)
        job.failed.connect(self._on_failed)
        job.finished.connect(lambda j=job: self._on_finished(j))
        self._job = job
        _JOBS.add(job)
        self.note.setText(tr("transpile.running"))
        if self._result is None:
            self._show_pending()
        job.start()
        return True

    def _on_done(self, result: TranspileResult) -> None:
        if not isValid(self) or self._closing:  # 背景工作跑完時，面板（視窗）可能已經被銷毀了
            return
        if result.revision != self.ctx.document.revision:
            self._rerun = True  # 算的時候電路改了：丟掉，結束後重算（鐵則 7）
            return
        self._result = result
        tr = self.ctx.tr
        notes = []
        if result.equivalence_note:
            notes.append(tr(f"transpile.equiv_note.{result.equivalence_note}"))
        self.note.setText("\n".join(notes))
        self._fill_table()
        self._sync_buttons()

    def _on_failed(self, exc: Exception) -> None:
        if not isValid(self) or self._closing:
            return
        # 設定的問題（裝置放不下、不認得的閘…）寫在面板上，不跳錯誤視窗
        if isinstance(exc, TranspileViewError):
            self.note.setText(str(exc))
            self._result = None
            self._clear_table()
        else:
            self.note.setText("")
            self.ctx.report_error("transpile.run", exc)

    def _on_finished(self, job: TranspileJob) -> None:
        _JOBS.discard(job)
        if not isValid(self) or self._closing:  # 面板已經銷毀：它的計時器也沒了，不能再碰
            return
        if self._rerun:
            self._rerun = False
            self._timer.start()

    # ── 顯示 ───────────────────────────────────────────
    def _clear_table(self) -> None:
        for r in range(self.table.rowCount()):
            for c in range(self.table.columnCount()):
                self.table.setItem(r, c, QTableWidgetItem(""))
        self.detail.setText("")
        self.text.setPlainText("")
        self.stack.setCurrentWidget(self.text)
        self._sync_buttons()

    def _show_pending(self) -> None:
        """還沒有任何結果（第一次開啟要等延遲加上轉譯，約幾秒）：表格先填「…」、下方寫「轉譯中…」，
        不然一整塊空白看起來像壞掉了。已經有舊結果時不用：舊數字留著，直到新結果取代。"""
        tr = self.ctx.tr
        for r in range(self.table.rowCount()):
            for c in range(self.table.columnCount()):
                self.table.setItem(r, c, self._cell("…", tr("transpile.running")))
        self.detail.setText(tr("transpile.running"))

    def _fit_table_height(self) -> None:
        """表格剛好容得下標題列和 5 列資料，底下不留一條空白。"""
        t = self.table
        rows = sum(t.verticalHeader().sectionSize(r) for r in range(t.rowCount()))
        t.setFixedHeight(t.horizontalHeader().height() + rows + 2 * t.frameWidth() + 2)

    def _cell(self, text: str, tip: str = "") -> QTableWidgetItem:
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if tip:
            item.setToolTip(tip)
        return item

    def _fill_table(self) -> None:
        result, tr = self._result, self.ctx.tr
        if result is None:
            return
        rows = [(result.original, None)] + [(lv.stats, lv) for lv in result.levels]
        for r, (stats, lv) in enumerate(rows):
            self.table.setItem(r, 0, self._cell(str(stats.depth)))
            self.table.setItem(r, 1, self._cell(str(stats.size)))
            self.table.setItem(r, 2, self._cell(str(stats.two_qubit)))
            if lv is None:
                mark, tip = "", ""
            elif lv.equivalent is None:
                mark, tip = (
                    "—",
                    tr(f"transpile.equiv_note.{result.equivalence_note or 'no_unitary'}"),
                )
            elif lv.equivalent:
                mark, tip = "✓", tr("transpile.equiv.yes")
            else:
                mark, tip = "✗", tr("transpile.equiv.no")
            self.table.setItem(r, 3, self._cell(mark, tip))
        self._fit_table_height()
        self._select_row(self._row)

    def _select_row(self, row: int) -> None:
        if row < 0:
            return
        self._row = row
        self._show_detail()
        self._show_circuit()

    def _current(self) -> tuple[Any, Any]:
        """（目前選的那一列的電路, 統計）；沒有結果就是 (None, None)。"""
        result = self._result
        if result is None:
            return None, None
        if self._row == 0:
            return result.original_circuit, result.original
        lv = result.levels[self._row - 1]
        return lv.circuit, lv.stats

    def _show_detail(self) -> None:
        result, tr = self._result, self.ctx.tr
        if result is None:
            self.detail.setText("")
            return
        _circuit, stats = self._current()
        ops = " · ".join(f"{name} ×{n}" for name, n in stats.ops) or "—"
        lines = [tr("transpile.detail.ops", ops=ops)]
        if self._row > 0:
            lv = result.levels[self._row - 1]
            if lv.initial_layout is not None:
                place = ", ".join(f"q{i}→{p}" for i, p in enumerate(lv.initial_layout))
                lines.append(tr("transpile.detail.layout", layout=place))
                if lv.final_layout != lv.initial_layout:
                    final = ", ".join(f"q{i}→{p}" for i, p in enumerate(lv.final_layout))
                    lines.append(tr("transpile.detail.final", layout=final))
            lines.append(tr("transpile.detail.time", ms=round(lv.elapsed * 1000)))
        else:
            lines.append(tr("transpile.detail.original"))
        self.detail.setText("\n".join(lines))

    def _show_circuit(self) -> None:
        circuit, stats = self._current()
        if circuit is None:
            self.stack.setCurrentWidget(self.text)
            return
        if self.view_control.value == "figure":
            if stats.size > MPL_MAX_GATES:
                self.stack.setCurrentWidget(self.big_note)
                return
            self.picture.setPixmap(self._mpl_pixmap(circuit))
            self.picture.adjustSize()
            self.stack.setCurrentWidget(self.figure)
            return
        # 文字版：不折行（水平捲動），沒用到的線不畫（假後端有 127 條線）
        self.text.setPlainText(text_drawing(circuit))
        self.stack.setCurrentWidget(self.text)

    def _mpl_pixmap(self, circuit) -> QPixmap:
        """Qiskit 的 mpl 電路圖（文字、線條用主題的顏色）→ 透明背景的圖片。"""
        import io

        import matplotlib.pyplot as plt

        tokens = current_tokens(self.ctx)
        text, muted = tokens["color.text"], tokens["color.text-muted"]
        fig = circuit.draw(
            "mpl",
            idle_wires=False,
            fold=-1,
            style={
                "backgroundcolor": tokens["color.card"],  # 量子位元名稱底下的方塊（預設是白的）
                "textcolor": text,
                "linecolor": text,
                "creglinecolor": muted,
                "subtextcolor": muted,
            },
        )
        try:
            buffer = io.BytesIO()
            # 照螢幕縮放畫足像素；不然 150%、200% 的螢幕上是把小圖放大，文字和線條會糊
            scale = self.devicePixelRatioF()
            dpi = 110 * scale
            fig.savefig(buffer, format="png", dpi=dpi, transparent=True, bbox_inches="tight")
        finally:
            plt.close(fig)  # pyplot 不要留著它（不然每換一次圖就多一張，記憶體一直漲）
        pixmap = QPixmap()
        pixmap.loadFromData(buffer.getvalue(), "PNG")
        pixmap.setDevicePixelRatio(scale)
        return pixmap

    # ── 匯出 ───────────────────────────────────────────
    def export_csv(self, path: Path | None = None) -> Path | None:
        if self._result is None:
            return None
        if path is None:
            chosen, _ = QFileDialog.getSaveFileName(
                self.window(),
                self.ctx.tr("transpile.export"),
                str(free_path(self.ctx.export_start_dir() / "transpile.csv")),
                self.ctx.tr("scan.csv_filter"),
            )
            if not chosen:
                return None
            path = Path(chosen)
        try:
            write_csv(path, summary_rows(self._result))
        except OSError as exc:
            self.ctx.report_error("transpile.export", exc)
            return None
        notify = self.ctx.services.get("notify_status")
        if notify is not None:
            notify("status.csv_saved", path=str(path))
        return path

    # ── 工作區 ─────────────────────────────────────────
    def save_state(self) -> dict[str, Any]:
        return {
            "basis": self.basis_box.currentData(),
            "gates": self.gates_edit.text(),
            "topology": self.topology_box.currentData(),
            "device_qubits": self.device_spin.value(),
            "seed": self.seed_spin.value(),
            "row": self._row,
            "view": self.view_control.value,
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        self._filling = True
        try:
            if isinstance(state.get("gates"), str):
                self.gates_edit.setText(state["gates"])
            basis = state.get("basis")
            if self.basis_box.findData(basis) >= 0:
                self.basis_box.setCurrentIndex(self.basis_box.findData(basis))
            topology = state.get("topology")
            if topology in _TOPOLOGY_KEYS and topology != "backend":  # 後端的連線沒有存
                self.topology_box.setCurrentIndex(_TOPOLOGY_KEYS.index(topology))
            for key, box, low, high in (
                ("device_qubits", self.device_spin, 0, MAX_DEVICE_QUBITS),
                ("seed", self.seed_spin, 0, 2**31 - 1),
            ):
                value = state.get(key)
                if isinstance(value, int) and low <= value <= high:
                    box.setValue(value)
            if state.get("view") in ("text", "figure"):
                self.view_control.set_value(state["view"])
            row = state.get("row")
            if isinstance(row, int) and 0 <= row < len(LEVEL_ROWS):
                self._row = row
                self.table.selectRow(row)
        finally:
            self._filling = False
        self._topology_changed(schedule=False)
