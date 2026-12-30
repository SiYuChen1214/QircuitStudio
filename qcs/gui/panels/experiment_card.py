"""實驗設定卡片：測量基底、shots、seed、雜訊開關與參數，加上執行／取消與進度。

控制項與設定（sim.*）雙向綁定：改設定檔再重新載入，這裡也會跟著更新。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.core.noise.fake import fake_backend_name
from qcs.core.sim.backends import SAMPLING_BACKENDS, effective_backend_id
from qcs.gui.metrics import space
from qcs.gui.widgets.cards import Card
from qcs.gui.widgets.controls import SegmentedControl
from qcs.gui.widgets.elided_combo import ElidedCombo
from qcs.gui.widgets.field_state import set_field_state, show_value
from qcs.gui.widgets.inline_notice import InlineNotice
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.strict_spin import StrictDoubleSpinBox, StrictSpinBox
from qcs.gui.widgets.switch import InkSwitch


def stage_text(ctx: AppContext, stage: str) -> str:
    kind, _, basis = stage.partition(".")
    key = f"stage.{kind}"
    return ctx.tr(key, basis=basis) if ctx.catalog.has(key) else stage


class ExperimentCard(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("ExperimentCard")
        self.ctx = ctx
        s = ctx.settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="ExperimentCardBody")
        # 放進捲動區：面板可以縮得比內容矮（內容太長時出現捲軸），不會因為表單的最小高度
        # 而拖不動分隔線
        scroll = QScrollArea()
        scroll.setObjectName("ExperimentScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(card)
        self.fade = ScrollFade(scroll, ctx)
        self._right_fade = ScrollFade(scroll, ctx, edge="right")
        scroll.viewport().setAutoFillBackground(False)
        card.setAutoFillBackground(False)
        outer.addWidget(scroll)
        form = QFormLayout()
        self._form = form
        form.setSpacing(space(self.ctx, 2.5))
        card.body.addLayout(form)

        self.basis = SegmentedControl([("Z", "Z"), ("X", "X")], s.get("sim.basis"))
        self.basis.changed.connect(lambda v: s.set("sim.basis", v))
        form.addRow(ctx.tr("experiment.basis"), self.basis)

        self.both = QCheckBox(ctx.tr("experiment.both"))
        self.both.setToolTip(ctx.tr("experiment.both.tip"))
        self.both.toggled.connect(lambda v: s.set("sim.run_both_bases", bool(v)))
        form.addRow("", self.both)

        self.shots = StrictSpinBox()
        self.shots.setRange(1, 1_000_000)
        self.shots.setGroupSeparatorShown(True)
        self.shots.valueChanged.connect(lambda v: s.set("sim.shots", int(v)))
        form.addRow(ctx.tr("experiment.shots"), self.shots)

        self.seed = StrictSpinBox()
        self.seed.setRange(0, 2**31 - 1)
        self.seed.valueChanged.connect(lambda v: s.set("sim.seed", int(v)))
        form.addRow(ctx.tr("experiment.seed"), self.seed)

        self.random_seed = QCheckBox(ctx.tr("experiment.random_seed"))
        self.random_seed.setObjectName("RandomSeedCheck")
        self.random_seed.toggled.connect(lambda v: s.set("sim.random_seed", bool(v)))
        form.addRow("", self.random_seed)

        # 取樣後端：只有外掛加了別的後端時才出現（內建只有 Aer，沒有可選的）
        self.backend = ElidedCombo()
        self.backend.setObjectName("SamplingBackend")
        # 依「最少字數」決定寬度，不依最長的後端名稱（和雜訊面板的設定檔選單同一個做法）：
        # 外掛的後端名稱很長（「BasicSimulator（範例外掛）」）時，曾把面板最小寬度撐到 324 px，
        # 窄的面板右邊整排被切掉。展開的清單照樣顯示完整名稱
        self.backend.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.backend.setMinimumContentsLength(8)
        self.backend.currentIndexChanged.connect(self._backend_chosen)
        self.backend.setToolTip(ctx.tr("experiment.backend.tip"))
        form.addRow(ctx.tr("experiment.backend"), self.backend)
        # 外掛啟用或停用時，後端清單會變；面板銷毀時要取消連接
        disconnect = SAMPLING_BACKENDS.changed.connect(self.sync_from_settings)
        self.destroyed.connect(lambda *_: disconnect())

        self.noise = InkSwitch(ctx.tr("experiment.noise"), ctx)
        self.noise.toggled.connect(lambda v: s.set("sim.noise_enabled", bool(v)))
        form.addRow("", self.noise)

        self.advanced = QPushButton()
        self.advanced.setObjectName("AdvancedNoiseToggle")
        self.advanced.setCheckable(True)
        self.advanced.setFlat(True)
        self.advanced.toggled.connect(lambda _v: self.sync_from_settings())
        form.addRow("", self.advanced)

        self.noise_spins: dict[str, QDoubleSpinBox] = {}
        for key, label in (
            ("p1", "experiment.p1"),
            ("p2", "experiment.p2"),
            ("readout", "experiment.e"),
        ):
            spin = StrictDoubleSpinBox()
            spin.setDecimals(4)
            spin.setSingleStep(0.01)
            spin.setRange(0.0, 1.0)
            spin.valueChanged.connect(lambda v, k=key: s.set(f"sim.{k}", float(v)))
            self.noise_spins[key] = spin
            form.addRow(ctx.tr(label), spin)

        self.noise_hint = QLabel("")
        self.noise_hint.setObjectName("NoiseHint")
        self.noise_hint.setWordWrap(True)
        self.noise_hint.setProperty("qcsRole", "muted")
        # 摺疊或展開進度時，表單會把多行說明壓回預設高度；獨立一列依實際可用寬度換行。
        card.body.addWidget(self.noise_hint)
        # 用假後端時改顯示行內提示（和「雜訊」面板同一個元件）：p₁、p₂、e 不作用要一眼看得出來
        self.noise_notice = InlineNotice("info", object_name="NoiseHintNotice")
        form.addRow(self.noise_notice)  # 橫跨兩欄：放在欄位那一欄太窄，英文標題會折成兩行

        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        self.stage = QLabel("")
        self.stage.setWordWrap(True)
        self.stage.setProperty("qcsRole", "muted")
        card.body.addWidget(self.progress)
        card.body.addWidget(self.stage)
        card.body.addStretch(1)

        self._viewport = scroll.viewport()
        self._viewport.installEventFilter(self)
        card.installEventFilter(self)  # 字級改變、顯示或收合進階選項時也要重新量
        s.changed.connect(lambda _k: self.sync_from_settings())
        ctx.results.run_state_changed.connect(self.sync_run_state)
        self.sync_from_settings()
        self.sync_run_state()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self._fit_form()
        return super().eventFilter(obj, event)

    def _fit_form(self) -> None:
        # 左右兩欄共用同一條分界線。WrapLongRows 只估單列，在臨界寬度仍會
        # 把短標籤右邊的數值框擠到小於最小寬度；空間不足時整張表改上下排。
        form = self._form
        label = field = 0
        for index in range(form.count()):
            _, role = form.getItemPosition(index)
            item = form.itemAt(index)
            if role == QFormLayout.ItemRole.LabelRole:
                label = max(label, item.minimumSize().width())
            elif role == QFormLayout.ItemRole.FieldRole:
                field = max(field, item.minimumSize().width())
        policy = (
            QFormLayout.RowWrapPolicy.WrapAllRows
            if self._viewport.width() < label + form.horizontalSpacing() + field
            else QFormLayout.RowWrapPolicy.DontWrapRows
        )
        if form.rowWrapPolicy() != policy:
            form.setRowWrapPolicy(policy)

    def _backend_chosen(self, _index: int) -> None:
        backend_id = self.backend.currentData()
        if backend_id:
            self.ctx.settings.set("sim.backend", backend_id)

    def _sync_backend(self) -> None:
        """下拉選單依註冊表重建；只有一個後端（內建的 Aer）就整列藏起來。
        設定裡存的後端現在不能用（外掛停用了）就顯示 Aer，但設定的值不動，重新啟用後自動回來。"""
        self.backend.clear()
        for backend in SAMPLING_BACKENDS:
            self.backend.addItem(self.ctx.backend_title(backend), backend.id)
        wanted = effective_backend_id(self.ctx.settings.get("sim.backend"))
        self.backend.setCurrentIndex(max(0, self.backend.findData(wanted)))
        self._form.setRowVisible(self.backend, len(SAMPLING_BACKENDS) > 1)

    def sync_from_settings(self) -> None:
        s = self.ctx.settings
        widgets = [
            self.backend,
            self.basis,
            self.both,
            self.shots,
            self.seed,
            self.random_seed,
            self.noise,
            *self.noise_spins.values(),
        ]
        for w in widgets:
            w.blockSignals(True)
        self._sync_backend()
        self.basis.set_value(s.get("sim.basis"))
        self.both.setChecked(s.get("sim.run_both_bases"))
        show_value(self.shots, s.get("sim.shots"))
        show_value(self.seed, s.get("sim.seed"))
        self.random_seed.setChecked(s.get("sim.random_seed"))
        self.seed.setEnabled(not s.get("sim.random_seed"))
        self.noise.setChecked(s.get("sim.noise_enabled"))
        backend = fake_backend_name(s.get("sim.noise_source") or None)
        # 用假後端時 p₁、p₂、e「不作用」（和「雜訊」面板的快速設定同一套）：以前這裡照樣可以改、
        # 看起來照常生效，只有下面一行灰字提示
        reason = self.ctx.tr("noise.quick.inactive", name=backend) if backend else ""
        for key, spin in self.noise_spins.items():
            show_value(spin, float(s.get(f"sim.{key}")))
            spin.setEnabled(bool(s.get("sim.noise_enabled")) and not backend)
            set_field_state(spin, "inactive" if backend else None, reason)
            # 進階參數：要勾選雜訊、而且按開「進階雜訊參數」才展開
            self._form.setRowVisible(
                spin, bool(s.get("sim.noise_enabled")) and self.advanced.isChecked()
            )
        self._form.setRowVisible(self.advanced, bool(s.get("sim.noise_enabled")))
        self.noise_hint.setText(self.ctx.tr("experiment.noise.hint"))
        if backend:
            self.noise_notice.set_message(
                "info",
                self.ctx.tr("noise.quick.ignored.title", name=backend),
                self.ctx.tr("experiment.noise.hint.backend"),
            )
        noise_on = bool(s.get("sim.noise_enabled"))
        self.noise_hint.setVisible(noise_on and not backend)
        self._form.setRowVisible(self.noise_notice, noise_on and bool(backend))
        arrow = "▾" if self.advanced.isChecked() else "▸"
        self.advanced.setText(f"{arrow} {self.ctx.tr('experiment.advanced')}")
        for w in widgets:
            w.blockSignals(False)
        self.basis.setEnabled(not s.get("sim.run_both_bases"))
        # 停用時說明原因，不然使用者看到選了 X 卻還是顯示 Z 會以為是錯誤
        self.basis.setToolTip(
            self.ctx.tr("experiment.basis.disabled_tip") if s.get("sim.run_both_bases") else ""
        )

    def sync_run_state(self) -> None:
        r = self.ctx.results
        self.progress.setVisible(r.running)
        self.progress.setValue(int(r.progress * 1000) if r.running else 0)
        if r.running:
            self.stage.setText(
                stage_text(self.ctx, r.progress_stage) or self.ctx.tr("experiment.running")
            )
        elif r.message_key:
            self.stage.setText(self.ctx.tr(r.message_key))
        else:
            self.stage.setText("")
        self.stage.setVisible(bool(self.stage.text()))
