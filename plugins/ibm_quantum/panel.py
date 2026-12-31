"""「IBM Quantum」面板：存 token、選後端、送出、看工作狀態、取回結果並和模擬並排比較。

規則：
- **所有網路都在背景執行緒**（`Task`），介面執行緒不連網路；連「建立服務」（會驗證 token）也算網路。
- token 只經過 `TokenStore`（keyring）；輸入框存完就清空，畫面上不顯示、不複製到別的地方。
- 面板看不到的時候不輪詢；有排隊中的工作才輪詢，間隔 30 秒起、沒有變化就加倍（最多 5 分鐘）。
- 示範模式（假後端，本機）不需要帳號，同一條程式路徑，立刻完成。
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from qcs.app.secrets import scrub
from qcs.core.viz.figures import histogram_figure
from qcs.gui.panels.results import current_tokens
from qcs.gui.widgets import hold_confirm
from qcs.gui.widgets.data_table import NUMBER, TEXT, DataTable
from qcs.gui.widgets.mpl_view import FigureView
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.strict_spin import StrictSpinBox

from . import compare
from .client import (
    DEFAULT_LEVEL,
    TOKEN_LENGTH,
    BackendInfo,
    IBMError,
    TokenStore,
    hardware_circuit,
    make_client,
)
from .store import JobRecord, JobStore

PREFIX = "com.qcircuitstudio.ibm-quantum"
POLL_START_MS, POLL_MAX_MS = 30_000, 300_000
SLOW_MS = 45_000  # 連線超過這麼久沒回應：提醒使用者（網路慢，或帳號設定有問題）
log = logging.getLogger(__name__)
_TASKS: set[QThread] = set()
_CONNECTED = False


def wait_for_tasks() -> None:
    for task in list(_TASKS):
        task.wait(10000)


class Task(QThread):
    """在背景執行一個函式：成功發 done(結果)，失敗發 failed(白話訊息，已洗掉 token)。"""

    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.fn = fn

    def run(self) -> None:
        try:
            self.done.emit(self.fn())
        except IBMError as exc:
            self.failed.emit(scrub(str(exc)))
        except (
            Exception
        ) as exc:  # 沒預料到的錯誤：只給型別與洗過的訊息，不給 traceback（可能帶 token）
            self.failed.emit(scrub(f"{type(exc).__name__}: {exc}"))


class IBMPanel(QWidget):
    def __init__(
        self,
        ctx: Any,
        store: JobStore,
        tokens: TokenStore | None = None,
        client_factory: Callable[..., Any] = make_client,
    ) -> None:
        super().__init__()
        self.setObjectName("IBMPanel")
        self.ctx, self.store = ctx, store
        self.tokens = tokens or TokenStore()
        self.client_factory = client_factory
        global _CONNECTED
        if not _CONNECTED and QApplication.instance() is not None:
            QApplication.instance().aboutToQuit.connect(wait_for_tasks)
            _CONNECTED = True
        tr = self._t
        self._poll_ms = POLL_START_MS
        self._busy = 0
        self._compare_for: str | None = None  # 正在算或已經畫出來的是哪個工作
        self._drawn: tuple[Any, ...] | None = None  # 畫面上那張圖的資料（換主題時重畫用）
        self._backend_qubits: dict[str, int] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        self.fade = ScrollFade(
            scroll, ctx
        )  # 下面還有內容時，底緣淡出提示可以往下捲（捲軸是隱藏的）
        scroll.viewport().setAutoFillBackground(False)
        body.setAutoFillBackground(False)
        col = QVBoxLayout(body)

        # ── 訊息列：放在最上面，載入中、成功、錯誤都看得到（原本在捲動區中段，錯誤常常被捲出畫面）──
        self.note = QLabel("")
        self.note.setObjectName("IbmNote")
        self.note.setWordWrap(True)
        self.note.setProperty("qcsRole", "muted")
        self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(self.note)

        # ── 帳號 ──
        col.addWidget(self._heading("heading.account"))
        self.demo = QCheckBox(tr("demo"))
        self.demo.setObjectName("IbmDemo")
        self.demo.setToolTip(tr("demo.tip"))
        self.demo.setChecked(bool(ctx.settings.get(f"{PREFIX}.demo")))
        self.demo.toggled.connect(self._mode_changed)
        col.addWidget(self.demo)
        row = QHBoxLayout()
        self.token = QLineEdit()
        self.token.setObjectName("IbmToken")
        self.token.setEchoMode(QLineEdit.EchoMode.Password)  # 輸入時不顯示
        self.token.setPlaceholderText(tr("token.placeholder"))
        self.save_token = QPushButton(tr("token.save"))
        self.save_token.setObjectName("IbmSaveToken")
        self.save_token.clicked.connect(self.save_token_now)
        self.clear_token = QPushButton(tr("token.clear"))
        self.clear_token.setObjectName("IbmClearToken")
        self.clear_token.clicked.connect(self.clear_token_now)
        row.addWidget(self.token, 1)
        row.addWidget(self.save_token)
        row.addWidget(self.clear_token)
        col.addLayout(row)
        self.token_status = QLabel("")
        self.token_status.setObjectName("IbmTokenStatus")
        self.token_status.setProperty("qcsRole", "muted")
        self.token_status.setWordWrap(True)
        col.addWidget(self.token_status)

        # ── 送出 ──
        col.addWidget(self._heading("heading.submit"))
        row = QHBoxLayout()
        self.backend = QComboBox()
        self.backend.setObjectName("IbmBackend")
        self.backend.setPlaceholderText(tr("backend.placeholder"))
        self.load_button = QPushButton(tr("load"))
        self.load_button.setObjectName("IbmLoadBackends")
        self.load_button.clicked.connect(self.load_backends)
        row.addWidget(QLabel(tr("backend")))
        row.addWidget(self.backend, 1)
        row.addWidget(self.load_button)
        col.addLayout(row)
        row = QHBoxLayout()
        self.shots = StrictSpinBox()
        self.shots.setObjectName("IbmShots")
        self.shots.setRange(1, 100_000)
        self.shots.setValue(int(ctx.settings.get("sim.shots")))
        self.level = StrictSpinBox()
        self.level.setObjectName("IbmLevel")
        self.level.setRange(0, 3)
        self.level.setValue(DEFAULT_LEVEL)
        self.level.setToolTip(tr("level.tip"))
        self.submit_button = QPushButton(tr("submit"))
        self.submit_button.setObjectName("IbmSubmit")
        self.submit_button.setProperty("qcsRole", "primary")
        self.submit_button.clicked.connect(self.submit)
        row.addWidget(QLabel(tr("shots")))
        row.addWidget(self.shots)
        row.addWidget(QLabel(tr("level")))
        row.addWidget(self.level)
        row.addStretch(1)
        row.addWidget(self.submit_button)
        col.addLayout(row)

        # ── 工作 ──
        col.addWidget(self._heading("heading.jobs"))
        kinds = {"time": TEXT, "backend": TEXT, "shots": NUMBER, "status": TEXT, "depth": NUMBER}
        columns = [(tr(f"col.{name}"), kind) for name, kind in kinds.items()]
        self.table = DataTable(ctx, "IbmJobs", columns)
        self.table.setMinimumHeight(140)
        self.table.itemSelectionChanged.connect(self._selected)
        col.addWidget(self.table)
        row = QHBoxLayout()
        self.refresh_button = QPushButton(tr("refresh"))
        self.refresh_button.setObjectName("IbmRefresh")
        self.refresh_button.clicked.connect(self.refresh)
        self.cancel_button = QPushButton(tr("cancel"))
        self.cancel_button.setObjectName("IbmCancel")
        self.cancel_button.clicked.connect(self.cancel_selected)
        self.remove_button = QPushButton(tr("remove"))
        self.remove_button.setObjectName("IbmRemove")
        self.remove_button.clicked.connect(self.remove_selected)
        for b in (self.refresh_button, self.cancel_button, self.remove_button):
            row.addWidget(b)
        row.addStretch(1)
        col.addLayout(row)
        # ── 結果 ──
        col.addWidget(self._heading("heading.result"))
        self.show_noise = QCheckBox(tr("noise"))
        self.show_noise.setObjectName("IbmShowNoise")
        self.show_noise.setToolTip(tr("noise.tip"))
        self.show_noise.toggled.connect(lambda _v: self._selected())
        col.addWidget(self.show_noise)
        self.figure = FigureView()
        self.figure.setMinimumHeight(260)
        self.figure.hide()  # 選了有結果的工作才出現，平常不留一個空框
        col.addWidget(self.figure)
        self.result_note = QLabel("")
        self.result_note.setObjectName("IbmResultNote")
        self.result_note.setWordWrap(True)
        self.result_note.setProperty("qcsRole", "muted")
        col.addWidget(self.result_note)
        col.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._poll)
        self._slow = QTimer(self)
        self._slow.setSingleShot(True)
        self._slow.timeout.connect(lambda: self._info(self._t("slow")) if self.busy else None)
        theme = ctx.services.get("theme")
        if theme is not None:
            theme.changed.connect(self._redraw)
        if store.warning:  # 紀錄檔看不懂、從空白開始：要說出來，不然像是紀錄自己不見了
            self._error(store.warning)
        self._sync()

    # ── 小工具 ───────────────────────────────────────
    def _t(self, key: str, **params: Any) -> str:
        return self.ctx.tr(f"{PREFIX}.{key}", **params)

    def _heading(self, key: str) -> QLabel:
        label = QLabel(self._t(key))
        label.setProperty("qcsRole", "heading")
        return label

    def _instance(self) -> str:
        return str(self.ctx.settings.get(f"{PREFIX}.instance") or "")

    def run_task(
        self,
        fn: Callable[[], Any],
        on_done: Callable[[Any], None],
        on_fail: Callable[[str], None] | None = None,
    ) -> Task:
        def while_open(slot: Callable[..., None]) -> Callable[..., None]:
            """工作做到一半外掛被停用時，面板已經沒有了：晚到的結果直接丟掉。"""

            def deliver(*args: Any) -> None:
                if isValid(self):
                    slot(*args)

            return deliver

        task = Task(fn)
        task.done.connect(while_open(on_done))
        task.failed.connect(while_open(on_fail or self._fail))
        task.finished.connect(lambda t=task: _TASKS.discard(t))
        task.finished.connect(while_open(self._task_finished))
        _TASKS.add(task)
        self._busy += 1
        self._sync()
        task.start()
        self._slow.start(SLOW_MS)  # 超過這麼久還沒回應就提醒使用者
        return task

    def _task_finished(self) -> None:
        self._busy = max(0, self._busy - 1)
        if self._busy == 0:
            self._slow.stop()
        self._sync()

    # ── 訊息列 ───────────────────────────────────────
    def _info(self, text: str) -> None:
        self._set_note(text, error=False)

    def _error(self, text: str) -> None:
        """錯誤：醒目的樣式，並寫進日誌（text 已經洗掉 token；日誌的 handler 也會再洗一次）。"""
        log.warning("IBM Quantum：%s", text)
        self._set_note(text, error=True)

    def _set_note(self, text: str, *, error: bool) -> None:
        self.note.setProperty("qcsRole", "warning" if error else "muted")
        self.note.style().unpolish(self.note)
        self.note.style().polish(self.note)
        QLabel.setText(self.note, text)

    def _fail(self, message: str) -> None:
        self._error(message)

    @property
    def busy(self) -> bool:
        return self._busy > 0

    # ── token ────────────────────────────────────────
    def save_token_now(self) -> bool:
        text = self.token.text()
        self.token.clear()  # 先清掉：畫面上不留 token
        try:
            self.tokens.set(text)
        except IBMError as exc:
            self._error(scrub(str(exc)))
            return False
        self._sync()
        shape = self.tokens.shape()
        saved = self._t("token.saved")
        if shape is not None:
            n, ok = shape
            check = (
                self._t("token.check.ok", n=n)
                if ok
                else self._t("token.check.bad", n=n, want=TOKEN_LENGTH)
            )
            (self._info if ok else self._error)(f"{saved}\n{check}")
        else:
            self._info(saved)
        return True

    def clear_token_now(self) -> None:
        try:
            self.tokens.delete()
        except IBMError as exc:
            self._error(scrub(str(exc)))
            return
        self._info(self._t("token.cleared"))
        self._sync()

    def _mode_changed(self, demo: bool) -> None:
        self.ctx.settings.set(f"{PREFIX}.demo", demo)
        self.backend.clear()
        self._sync()

    # ── 後端 ─────────────────────────────────────────
    def _client(self) -> Any:
        demo = self.demo.isChecked()
        token = None if demo else self.tokens.get()
        return self.client_factory(token, self._instance(), demo)

    def load_backends(self) -> bool:
        try:
            client = self._client()
        except IBMError as exc:
            self._error(scrub(str(exc)))
            return False
        self._info(self._t("loading"))
        demo = self.demo.isChecked()

        def for_this_mode(show: Callable[[Any], None]) -> Callable[[Any], None]:
            """載入到一半切換了示範模式：晚到的是另一種模式的清單（或錯誤），不能放進來。"""

            def deliver(value: Any) -> None:
                if self.demo.isChecked() == demo:
                    show(value)
                else:
                    self._info("")

            return deliver

        self.run_task(
            client.list_backends, for_this_mode(self._backends_loaded), for_this_mode(self._fail)
        )
        return True

    def _backends_loaded(self, infos: list[BackendInfo]) -> None:
        self.backend.clear()
        self._backend_qubits = {info.name: info.num_qubits for info in infos}
        for info in infos:
            self.backend.addItem(
                self._t(
                    "backend.item", name=info.name, n=info.num_qubits, pending=info.pending_jobs
                ),
                info.name,
            )
        # 直接選好第一個放得下目前電路的後端；清單有東西卻停在提示字上，送出會被擋
        needed = self.ctx.document.model.num_qubits
        usable = (
            i for i, info in enumerate(infos) if info.operational and info.num_qubits >= needed
        )
        fits = next(usable, 0)
        self.backend.setCurrentIndex(fits if infos else -1)
        self._info(self._t("loaded", n=len(infos)) if infos else self._t("loaded_none"))
        self._sync()

    # ── 送出 ─────────────────────────────────────────
    def confirm_submit(self) -> bool:
        """真機：先提醒 Open Plan 每月的 QPU 時間有限、可能排很久。示範模式不用問。"""
        if self.demo.isChecked():
            return True
        return hold_confirm.confirm_hold(
            self.ctx,
            self,
            self._t("submit"),
            self._t("submit.confirm"),
            self._t("submit.hold"),
            danger=False,  # 不是刪除，是「會用掉 QPU 時間」：用強調色，不用錯誤色
        )

    def submit(self) -> bool:
        backend = self.backend.currentData()
        if not backend:
            self._info(self._t("need_backend"))
            return False
        model = self.ctx.document.model
        limit = self._backend_qubits.get(backend)
        if limit is not None and model.num_qubits > limit:  # 不然轉譯器會丟英文的 TranspilerError
            self._error(self._t("too_many_qubits", name=backend, n=model.num_qubits, limit=limit))
            return False
        try:
            circuit = hardware_circuit(model)
            client = self._client()
        except IBMError as exc:
            self._error(scrub(str(exc)))
            return False
        if not self.confirm_submit():
            return False
        snapshot = model.file_snapshot()  # 送出當下的電路：之後比較用它，不用編輯器裡現在的
        shots, level = self.shots.value(), self.level.value()
        demo = self.demo.isChecked()
        self._info(self._t("submitting"))

        def done(sub: Any) -> None:
            record = JobRecord(
                job_id=sub.job_id,
                backend=sub.backend,
                shots=shots,
                level=level,
                created=time.time(),
                status="DONE" if sub.counts is not None else "QUEUED",
                demo=demo,
                depth=sub.depth,
                two_qubit=sub.two_qubit,
                circuit=snapshot,
                counts=sub.counts,
            )
            self.store.add(record)
            self._info(self._t("submitted", id=sub.job_id[:8]))
            self._fill_table(select=sub.job_id)
            self._schedule_poll(reset=True)

        self.run_task(lambda: client.submit(circuit, backend, shots, level), done)
        return True

    # ── 工作表 ───────────────────────────────────────
    def _fill_table(self, select: str | None = None) -> None:
        jobs = list(reversed(self.store.jobs))  # 新的在上面
        with self.table.filling():
            self.table.setRowCount(len(jobs))
            for row, job in enumerate(jobs):
                cells = [
                    time.strftime("%m-%d %H:%M", time.localtime(job.created)),
                    job.backend + (" ·demo" if job.demo else ""),
                    str(job.shots),
                    self._t(f"status.{job.status}"),
                    f"{job.depth} / {job.two_qubit}",
                ]
                for c, text in enumerate(cells):
                    item = self.table.put(row, c, text)
                    item.setData(Qt.ItemDataRole.UserRole, job.job_id)
                    if job.error:
                        item.setToolTip(job.error)
        if select is not None:
            for row in range(self.table.rowCount()):
                if self.table.item(row, 0).data(Qt.ItemDataRole.UserRole) == select:
                    self.table.selectRow(row)
                    break
        # 新工作插在原本選著的那一列時，選取「沒有改變」、不會發訊號：自己更新一次圖
        self._selected()

    def selected_job(self) -> JobRecord | None:
        row = self.table.currentRow()
        if row < 0 or self.table.item(row, 0) is None:
            return None
        return self.store.get(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))

    def _selected(self) -> None:
        self._sync()
        job = self.selected_job()
        if job is None or job.counts is None:
            self._compare_for = self._drawn = None
            self.figure.hide()  # 不留著上一個工作的圖，不然會以為是這個工作的結果
            self.result_note.setText(self._t("result.none") if job is not None else "")
            return
        self._show_comparison(job)

    # ── 更新狀態 ─────────────────────────────────────
    def refresh(self) -> bool:
        pending = self.store.pending()
        if not pending:
            self._info(self._t("nothing_pending"))
            return False
        modes = {j.demo for j in pending}
        try:
            clients = {m: self._make_client_for(m) for m in modes}
        except IBMError as exc:
            self._error(scrub(str(exc)))
            return False
        ids = [(j.job_id, j.demo) for j in pending]

        def work() -> tuple[list[tuple[str, str, str, dict[str, int] | None]], list[str]]:
            found, problems = [], []
            for job_id, demo in ids:
                client = clients[demo]
                try:  # 其中一個問不到（換了帳號、伺服器上已經沒有）：其他的還是要更新
                    state = client.status(job_id)
                    counts = client.counts(job_id) if state.status == "DONE" else None
                except IBMError as exc:
                    problems.append(str(exc))
                else:
                    found.append((job_id, state.status, state.error, counts))
            return found, problems

        self._info(self._t("refreshing"))
        self.run_task(work, self._refreshed, self._refresh_failed)
        return True

    def _refresh_failed(self, message: str) -> None:
        """排隊可能要幾小時，途中網路斷一下很正常：說明哪裡有問題，之後照樣再問。"""
        self._error(message)
        self._schedule_poll()

    def _make_client_for(self, demo: bool) -> Any:
        token = None if demo else self.tokens.get()
        return self.client_factory(token, self._instance(), demo)

    def _refreshed(
        self, outcome: tuple[list[tuple[str, str, str, dict[str, int] | None]], list[str]]
    ) -> None:
        results, problems = outcome
        changed = False
        for job_id, status, error, counts in results:
            record = self.store.get(job_id)
            if record is None:
                continue
            if record.status != status or (counts is not None and record.counts is None):
                changed = True
            self.store.update(job_id, status=status, error=error, counts=counts or record.counts)
        if problems:
            self._error("\n".join(dict.fromkeys(problems)))  # 同一句話不重複列
        else:
            self._info(self._t("refreshed"))
        self._fill_table(select=self.selected_job().job_id if self.selected_job() else None)
        self._schedule_poll(reset=changed)

    def cancel_selected(self) -> bool:
        job = self.selected_job()
        if job is None or job.final:
            return False
        try:
            client = self._make_client_for(job.demo)
        except IBMError as exc:
            self._error(scrub(str(exc)))
            return False
        self.run_task(lambda: client.cancel(job.job_id), lambda _r: self.refresh())
        return True

    def remove_selected(self) -> None:
        job = self.selected_job()
        if job is None or not hold_confirm.confirm_hold(
            self.ctx,
            self,
            self._t("remove"),
            self._t("remove.confirm"),
            self._t("remove.hold"),
        ):
            return
        self.store.remove(job.job_id)
        self._fill_table()

    # ── 輪詢 ─────────────────────────────────────────
    def _schedule_poll(self, reset: bool = False) -> None:
        if reset:
            self._poll_ms = POLL_START_MS
        else:
            self._poll_ms = min(self._poll_ms * 2, POLL_MAX_MS)
        if self.isVisible() and any(not j.demo for j in self.store.pending()):
            self._timer.start(self._poll_ms)
        else:
            self._timer.stop()

    def _poll(self) -> None:
        if self.busy or not self.refresh():  # 正在忙、或這次問不成：下次再問，不能從此停下來
            self._schedule_poll()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self._fill_table(select=self.selected_job().job_id if self.selected_job() else None)
        if any(not j.demo for j in self.store.pending()):
            self._schedule_poll(reset=True)

    def hideEvent(self, event: Any) -> None:
        super().hideEvent(event)
        self._timer.stop()  # 看不到的時候不輪詢

    # ── 結果與比較 ───────────────────────────────────
    def _show_comparison(self, job: JobRecord) -> None:
        include_noise = self.show_noise.isChecked()
        key = f"{job.job_id}:{include_noise}"
        if key == self._compare_for:  # 已經畫好（或正在算）：只是狀態更新的話，不要讓圖閃一下
            return
        self._compare_for = key
        counts = dict(job.counts or {})
        self.result_note.setText(self._t("comparing"))

        def work() -> dict[str, Any]:
            if not compare.can_simulate(job):
                return {"series": {"hardware": counts}, "fake": None}
            series = {"ideal": compare.ideal_counts(job), "hardware": counts}
            fake = compare.fake_name_for(job.backend) if include_noise else None
            if fake is not None:
                series["noisy"] = compare.noisy_counts(job, fake)
            return {"series": series, "fake": fake}

        def done(data: dict[str, Any]) -> None:
            if self._compare_for != key:  # 使用者已經選了別的：丟掉
                return
            self._drawn = (job, data["series"], data["fake"], include_noise)
            self._redraw()

        def failed(message: str) -> None:
            if self._compare_for == key:
                self._compare_for = None  # 再選一次就會重試
                self.result_note.setText(message)

        self.run_task(work, done, failed)

    def _redraw(self, _tokens: Any = None) -> None:
        if self._drawn is not None:
            self._draw(*self._drawn)

    def _draw(
        self, job: JobRecord, series: dict[str, dict[str, int]], fake: str | None, asked_noise: bool
    ) -> None:
        labels = {
            "ideal": self._t("legend.ideal"),
            "hardware": self._t("legend.hardware", name=job.backend)
            if not job.demo
            else self._t("legend.demo", name=job.backend),
            "noisy": self._t("legend.noisy", name=fake or ""),
        }
        named = {labels[k]: v for k, v in series.items()}
        fig = histogram_figure(
            named,
            compare.result_bits(job),
            current_tokens(self.ctx),
            title=self._t("figure.title", shots=job.shots),
            mode="prob",
            size=(6.0, 3.4),
            ylabel_prob=self._t("figure.ylabel"),
            xlabel=self._t("figure.xlabel"),
            value_labels=False,
        )
        self.figure.set_figure(fig)
        self.figure.show()
        lines = []
        if "ideal" not in series:
            lines.append(self._t("result.too_big", n=job.circuit.get("num_qubits", 0)))
        else:
            distance = compare.tv_distance(series["hardware"], series["ideal"])
            lines.append(self._t("tv", name=labels["hardware"], value=f"{distance:.3f}"))
            if "noisy" in series:
                distance = compare.tv_distance(series["hardware"], series["noisy"])
                lines.append(self._t("tv.noisy", value=f"{distance:.3f}"))
            elif asked_noise:
                lines.append(self._t("noise.none", name=job.backend))
        lines.append(
            self._t("result.transpiled", level=job.level, depth=job.depth, two=job.two_qubit)
        )
        self.result_note.setText("\n".join(lines))

    # ── 按鈕狀態 ─────────────────────────────────────
    def _sync(self) -> None:
        demo = self.demo.isChecked()
        saved = self.tokens.has()
        self.token.setEnabled(not demo)
        self.save_token.setEnabled(not demo)
        self.clear_token.setEnabled(not demo and saved)
        shape = None if demo or not saved else self.tokens.shape()
        if demo:
            status = self._t("token.status.demo")
        elif shape is not None:  # 只顯示長度，不顯示內容：長度不對就知道貼錯東西了
            status = self._t("token.status.saved.n", n=shape[0])
        else:
            status = self._t("token.status.saved" if saved else "token.status.none")
        self.token_status.setText(status)
        idle = not self.busy
        self.load_button.setEnabled(idle and (demo or saved))
        self.submit_button.setEnabled(idle and self.backend.count() > 0)
        job = self.selected_job()
        self.cancel_button.setEnabled(idle and job is not None and not job.final)
        self.remove_button.setEnabled(job is not None)
        self.refresh_button.setEnabled(idle and bool(self.store.pending()))
