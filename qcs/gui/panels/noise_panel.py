"""「雜訊」面板：雜訊來源（自訂規則或假後端）、進階規則表、雜訊設定檔的存取。

- 規則表的資料就是設定 `sim.noise_rules`（改了就是改設定，結果自動過期）；規則的順序有意義
  （同一個閘依列出的順序作用），所以有上移、下移。
- 通道的欄位由 `NOISE_CHANNELS` 的參數表自動產生，外掛註冊的新通道也會出現。
- 要做的動作（新增規則、挑假後端、存讀設定檔…）寫成這個模組的函式，按鈕和命令共用。
- 雜訊本身怎麼算不在這裡：這裡只改設定。
"""

from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qcs.app.context import AppContext
from qcs.app.experiment import apply_noise_profile, experiment_from_settings
from qcs.app.noise_profiles import read_profile
from qcs.core.messages import lmsg
from qcs.core.mitigation import MAX_MITIGATION_QUBITS
from qcs.core.model.experiment import ALL_1Q, ALL_2Q, NoiseProfile, NoiseRule
from qcs.core.noise.build import noisy_gate_names
from qcs.core.noise.channels import NOISE_CHANNELS, READOUT, ChannelSpec, rule_params
from qcs.core.noise.fake import (
    BackendSummary,
    backend_summary,
    backend_warnings,
    circuit_two_qubit_pairs,
    fake_backend_name,
    fake_backend_names,
    prewarm,
    source_for,
)
from qcs.core.noise.profile_io import (
    NoiseFormatError,
    rules_from_list,
    rules_to_list,
)
from qcs.gui.metrics import NOISE_QUICK_SLIDER_MIN_WIDTH
from qcs.gui.motion import MotionDialog
from qcs.gui.widgets import hold_confirm
from qcs.gui.widgets.cards import Card
from qcs.gui.widgets.data_table import MARK, TEXT, DataTable
from qcs.gui.widgets.elided_combo import ElidedCombo
from qcs.gui.widgets.field_state import set_field_state, show_value
from qcs.gui.widgets.flow_layout import FlowLayout
from qcs.gui.widgets.inline_notice import InlineNotice
from qcs.gui.widgets.notch_slider import NotchSlider
from qcs.gui.widgets.scroll_fade import ScrollFade
from qcs.gui.widgets.strict_spin import StrictDoubleSpinBox
from qcs.gui.widgets.switch import InkSwitch

DASH = "—"
# 規則「上移」「下移」按鈕只顯示箭頭（文字放在工具提示與無障礙名稱），進階規則那排才不會撐寬面板
MOVE_GLYPHS = {"up": "↑", "down": "↓"}
PREWARM_DELAY_MS = 6000  # 啟動後這麼久才在背景載入假後端名單（避免和建視窗搶 CPU）


# ── 小工具 ─────────────────────────────────────────────────────────────
def parse_qubits(text: str) -> tuple[int, ...] | None:
    """「0, 1」「0 1」「0、1」→ (0, 1)；留空 → None（全部位元）。不是整數就丟 ValueError。"""
    cleaned = (
        text.replace(lmsg("gui.panels.noise_panel.01"), ",")
        .replace(lmsg("app.style.themes.05"), ",")
        .replace(",", " ")
        .split()
    )
    if not cleaned:
        return None
    try:
        return tuple(int(part) for part in cleaned)
    except ValueError as exc:
        raise ValueError(lmsg("gui.panels.noise_panel.02")) from exc


def parse_gates(text: str) -> tuple[str, ...]:
    names = (
        text.replace(lmsg("gui.panels.noise_panel.01"), ",")
        .replace(lmsg("app.style.themes.05"), ",")
        .replace(",", " ")
        .split()
    )
    if not names:
        raise ValueError(lmsg("gui.panels.noise_panel.03"))
    return tuple(dict.fromkeys(name.lower() for name in names))


def fmt_value(value: float) -> str:
    return f"{value:g}"


def pct(value: float | None) -> str:
    return DASH if value is None else f"{value * 100:.2f}%"


def micro(value: float | None) -> str:
    return DASH if value is None else f"{value * 1e6:.0f} µs"


def current_noise(ctx: AppContext) -> NoiseProfile:
    return experiment_from_settings(ctx.settings).noise


def set_rules(ctx: AppContext, rules: tuple[NoiseRule, ...] | list[NoiseRule]) -> None:
    ctx.settings.set("sim.noise_rules", rules_to_list(tuple(rules)))


def rules_now(ctx: AppContext) -> tuple[NoiseRule, ...]:
    return rules_from_list(ctx.settings.get("sim.noise_rules"))


# ── 規則編輯視窗 ───────────────────────────────────────────────────────
class RuleDialog(MotionDialog):
    """新增或編輯一條雜訊規則。欄位依通道的參數表產生；不合法的內容用白話說明，不關視窗。"""

    def __init__(self, ctx: AppContext, rule: NoiseRule | None, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx, self.rule = ctx, None
        tr = ctx.tr
        self.setObjectName("NoiseRuleDialog")
        self.setWindowTitle(tr("noise.rule.title.new" if rule is None else "noise.rule.title.edit"))
        self.resize(460, 0)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)

        self.channel = QComboBox()
        self.channel.setObjectName("NoiseRuleChannel")
        for spec in NOISE_CHANNELS:
            self.channel.addItem(tr(spec.title_key), spec.id)
        form.addRow(tr("noise.rule.channel"), self.channel)

        self.gate_kind = QComboBox()
        self.gate_kind.setObjectName("NoiseRuleGateKind")
        self.gate_kind.addItem(tr("noise.gates.all_1q"), ALL_1Q)
        self.gate_kind.addItem(tr("noise.gates.all_2q"), ALL_2Q)
        self.gate_kind.addItem(tr("noise.gates.list"), "list")
        self.gate_list = QLineEdit()
        self.gate_list.setObjectName("NoiseRuleGateList")
        one, two = noisy_gate_names()
        self.gate_list.setPlaceholderText(", ".join(one[:3] + two[:2]))
        self.gate_list.setToolTip(tr("noise.rule.gates.tip", names=", ".join(one + two)))
        self.gate_label = QLabel(tr("noise.rule.gates"))
        gate_box = QWidget()
        gate_row = QHBoxLayout(gate_box)
        gate_row.setContentsMargins(0, 0, 0, 0)
        gate_row.addWidget(self.gate_kind)
        gate_row.addWidget(self.gate_list, 1)
        form.addRow(self.gate_label, gate_box)
        self._gate_box = gate_box

        self.qubits = QLineEdit()
        self.qubits.setObjectName("NoiseRuleQubits")
        self.qubits.setPlaceholderText(tr("noise.rule.qubits.placeholder"))
        form.addRow(tr("noise.rule.qubits"), self.qubits)
        self.missing = QLabel("")
        self.missing.setObjectName("NoiseRuleMissing")
        self.missing.setWordWrap(True)
        self.missing.setProperty("qcsRole", "muted")
        self.missing.hide()
        form.addRow(self.missing)
        self.qubits.textChanged.connect(lambda _t: self._check_qubits())
        self._form = form

        self.params_form = QFormLayout()
        self.param_edits: dict[str, QLineEdit] = {}
        layout.addLayout(self.params_form)

        self.enabled = QCheckBox(tr("noise.rule.enabled"))
        self.enabled.setChecked(True)
        layout.addWidget(self.enabled)
        self.error = QLabel("")
        self.error.setObjectName("NoiseRuleError")
        self.error.setWordWrap(True)
        self.error.setProperty("qcsRole", "error")
        layout.addWidget(self.error)
        self.hint = QLabel("")
        self.hint.setObjectName("NoiseRuleHint")
        self.hint.setWordWrap(True)
        self.hint.setProperty("qcsRole", "muted")
        layout.addWidget(self.hint)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("noise.rule.ok"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            tr("template.dialog.close")
        )
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.channel.currentIndexChanged.connect(lambda _i: self._rebuild_params({}))
        self.gate_kind.currentIndexChanged.connect(lambda _i: self._sync_gate_row())
        self._load(rule)

    # 載入與欄位 ----------------------------------------------------------
    def _spec(self) -> ChannelSpec:
        spec = NOISE_CHANNELS.get(self.channel.currentData())
        assert spec is not None
        return spec

    def _load(self, rule: NoiseRule | None) -> None:
        if rule is None:
            self._rebuild_params({})
            self._sync_gate_row()
            return
        self.channel.blockSignals(True)
        self.channel.setCurrentIndex(max(0, self.channel.findData(rule.channel)))
        self.channel.blockSignals(False)
        if isinstance(rule.gates, str):
            self.gate_kind.setCurrentIndex(self.gate_kind.findData(rule.gates))
        else:
            self.gate_kind.setCurrentIndex(self.gate_kind.findData("list"))
            self.gate_list.setText(", ".join(rule.gates))
        self.qubits.setText("" if rule.qubits is None else ", ".join(map(str, rule.qubits)))
        self.enabled.setChecked(rule.enabled)
        self._rebuild_params(rule_params(rule))
        self._sync_gate_row()

    def _check_qubits(self) -> None:
        """指定了電路裡沒有的量子位元：規則存得起來，但不會作用，要講清楚。"""
        count = self.ctx.document.model.num_qubits
        try:
            chosen = parse_qubits(self.qubits.text()) or ()
        except ValueError:
            chosen = ()  # 打到一半；按確定時另外報錯
        absent = [str(q) for q in chosen if q >= count]
        if absent:
            self.missing.setText(
                self.ctx.tr(
                    "noise.rule.missing_qubits",
                    names=", ".join(absent),
                    count=count,
                    last=count - 1,
                )
            )
        self.missing.setVisible(bool(absent))

    def _align_labels(self) -> None:
        """上下兩個表單的標籤同寬，輸入欄才對得齊。"""
        labels = [
            item.widget()
            for form in (self._form, self.params_form)
            for row in range(form.rowCount())
            if (item := form.itemAt(row, QFormLayout.ItemRole.LabelRole)) is not None
        ]
        for label in labels:
            label.setMinimumWidth(0)
        width = max((label.sizeHint().width() for label in labels), default=0)
        for label in labels:
            label.setMinimumWidth(width)

    def _rebuild_params(self, values: dict[str, float]) -> None:
        tr = self.ctx.tr
        while self.params_form.rowCount():
            self.params_form.removeRow(0)
        self.param_edits = {}
        spec = self._spec()
        for p in spec.params:
            edit = QLineEdit(repr(values.get(p.name, p.default)))
            edit.setObjectName(f"NoiseParam_{p.name}")
            unit = f" {p.unit}" if p.unit else ""
            label = tr(f"noise.param.{p.name}") + (f" ({p.unit})" if p.unit else "")
            edit.setToolTip(
                tr("noise.param.range", lo=fmt_value(p.minimum), hi=fmt_value(p.maximum), unit=unit)
            )
            self.param_edits[p.name] = edit
            self.params_form.addRow(label, edit)
        key = f"noise.channel.{spec.id}.hint"
        self.hint.setText(tr(key) if self.ctx.catalog.has(key) else "")
        self._sync_gate_row()
        self._align_labels()

    def _sync_gate_row(self) -> None:
        readout = self._spec().id == READOUT
        self.gate_label.setVisible(not readout)
        self._gate_box.setVisible(not readout)
        self.gate_list.setVisible(not readout and self.gate_kind.currentData() == "list")

    # 組成規則 ------------------------------------------------------------
    def build_rule(self) -> NoiseRule:
        """把欄位組成規則；任何不合法的地方丟 ValueError（訊息是白話）。"""
        spec = self._spec()
        params: dict[str, float] = {}
        for name, edit in self.param_edits.items():
            try:
                params[name] = float(edit.text().strip())
            except ValueError as exc:
                raise ValueError(
                    self.ctx.tr("noise.rule.not_number", name=self.ctx.tr(f"noise.param.{name}"))
                ) from exc
        gates: str | tuple[str, ...] = ALL_1Q
        if spec.id != READOUT:
            kind = self.gate_kind.currentData()
            if kind == "list":
                gates = parse_gates(self.gate_list.text())
                one, two = noisy_gate_names()
                unknown = [g for g in gates if g not in one + two]
                if unknown:
                    raise ValueError(
                        self.ctx.tr(
                            "noise.rule.unknown_gates",
                            names=lmsg("app.style.themes.05").join(unknown),
                            valid=", ".join(one + two),
                        )
                    )
            else:
                gates = kind
        return NoiseRule.make(
            spec.id,
            gates=gates,
            qubits=parse_qubits(self.qubits.text()),
            enabled=self.enabled.isChecked(),
            **params,
        )

    def _accept(self) -> None:
        try:
            self.rule = self.build_rule()
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.accept()


# ── 假後端挑選視窗 ─────────────────────────────────────────────────────
def summary_text(ctx: AppContext, s: BackendSummary) -> str:
    tr = ctx.tr
    return tr(
        "noise.backend.details",
        qubits=s.num_qubits,
        gates=", ".join(s.native_gates),
        links=s.num_couplings,
        two=s.two_qubit_gate or DASH,
        t1=micro(s.median_t1),
        t2=micro(s.median_t2),
        e1=pct(s.median_1q_error),
        e2=pct(s.median_2q_error),
        ro=pct(s.median_readout_error),
    )


class FakeBackendDialog(MotionDialog):
    """挑一個假後端（`qiskit_ibm_runtime.fake_provider`）。選到的名稱放在 `.chosen`。"""

    def __init__(
        self,
        ctx: AppContext,
        parent: QWidget | None = None,
        *,
        intro_key: str | None = "noise.backend.intro",
    ) -> None:
        super().__init__(parent)
        self.ctx, self.chosen = ctx, None
        tr = ctx.tr
        self.setObjectName("FakeBackendDialog")
        self.setWindowTitle(tr("noise.backend.title"))
        self.resize(520, 480)
        layout = QVBoxLayout(self)
        self.intro: QLabel | None = None
        if intro_key:
            self.intro = QLabel(tr(intro_key))
            self.intro.setWordWrap(True)
            self.intro.setProperty("qcsRole", "muted")
            layout.addWidget(self.intro)
        self.search = QLineEdit()
        self.search.setObjectName("FakeBackendSearch")
        self.search.setPlaceholderText(tr("noise.backend.search"))
        self.search.textChanged.connect(self._filter)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.setObjectName("FakeBackendList")
        layout.addWidget(self.list, 1)
        self.details = QLabel(tr("noise.backend.pick"))
        self.details.setObjectName("FakeBackendDetails")
        self.details.setWordWrap(True)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.details)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setText(tr("noise.backend.use"))
        self.ok_button.setEnabled(False)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(
            tr("template.dialog.close")
        )
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)  # 第一次載入套件要約 2 秒
        try:
            self.names = fake_backend_names()
        finally:
            QApplication.restoreOverrideCursor()
        self.list.addItems(self.names)
        self.list.currentTextChanged.connect(self._show)
        self.list.itemDoubleClicked.connect(lambda _i: self._accept())

    def eventFilter(self, obj, event) -> bool:
        from PySide6.QtCore import QEvent

        if (
            obj is self.search
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Down
        ):
            self._focus_first_visible()
            return True
        return super().eventFilter(obj, event)

    def _focus_first_visible(self) -> None:
        current = self.list.currentItem()
        if current is None or current.isHidden():
            for i in range(self.list.count()):
                item = self.list.item(i)
                if not item.isHidden():
                    self.list.setCurrentRow(i)
                    break
        self.list.setFocus()

    def _filter(self, text: str) -> None:
        needle = text.strip().lower()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(bool(needle) and needle not in item.text().lower())

    def _show(self, name: str) -> None:
        if not name:
            return
        try:
            self.details.setText(summary_text(self.ctx, backend_summary(name)))
            self.ok_button.setEnabled(True)
        except Exception as exc:  # 資料壞掉的後端：說明原因，不能選
            self.details.setText(self.ctx.tr("noise.backend.broken", reason=str(exc)))
            self.ok_button.setEnabled(False)

    def _accept(self) -> None:
        item = self.list.currentItem()
        if item is None or not self.ok_button.isEnabled():
            return
        self.chosen = item.text()
        self.accept()


# ── 動作（按鈕與命令共用）──────────────────────────────────────────────
def pick_fake_backend(ctx: AppContext, parent: QWidget | None = None) -> FakeBackendDialog:
    dialog = FakeBackendDialog(ctx, parent)

    def done() -> None:
        if dialog.chosen:
            use_fake_backend(ctx, dialog.chosen)

    dialog.accepted.connect(done)
    ctx.services["fake_backend_dialog"] = dialog
    dialog.open()
    return dialog


def use_fake_backend(ctx: AppContext, name: str) -> None:
    ctx.settings.set("sim.noise_source", source_for(name))
    ctx.settings.set("sim.noise_enabled", True)


def clear_source(ctx: AppContext) -> None:
    ctx.settings.set("sim.noise_source", "")


def add_rule(ctx: AppContext, parent: QWidget | None = None) -> RuleDialog:
    dialog = RuleDialog(ctx, None, parent)
    dialog.accepted.connect(lambda: set_rules(ctx, (*rules_now(ctx), dialog.rule)))
    ctx.services["noise_rule_dialog"] = dialog
    dialog.open()
    return dialog


def edit_rule(ctx: AppContext, index: int, parent: QWidget | None = None) -> RuleDialog:
    rules = rules_now(ctx)
    dialog = RuleDialog(ctx, rules[index], parent)

    def done() -> None:
        updated = list(rules_now(ctx))
        updated[index] = dialog.rule
        set_rules(ctx, updated)

    dialog.accepted.connect(done)
    ctx.services["noise_rule_dialog"] = dialog
    dialog.open()
    return dialog


def _confirm_overwrite(ctx: AppContext, parent: QWidget | None, title: str, name: str) -> bool:
    message = ctx.tr("noise.profile.overwrite", name=name)
    if "<" in message:
        message = f"<qt>{html.escape(message)}</qt>"
    return (
        QMessageBox.question(
            parent,
            title,
            message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        == QMessageBox.StandardButton.Yes
    )


def save_profile(
    ctx: AppContext, parent: QWidget | None = None, name: str | None = None
) -> Path | None:
    """把目前的雜訊設定存成雜訊設定檔。同名的會先問要不要取代。"""
    tr = ctx.tr
    if name is None:
        name, ok = QInputDialog.getText(parent, tr("noise.profile.save"), tr("noise.profile.name"))
        if not ok:
            return None
    try:
        name = name.strip()
        if ctx.noise_profiles.get(name) is not None and not _confirm_overwrite(
            ctx, parent, tr("noise.profile.save"), name
        ):
            return None
        return ctx.noise_profiles.save(current_noise(ctx), name)
    except (ValueError, OSError) as exc:
        ctx.report_error("noise.profile.save", exc)
        return None


def load_profile(
    ctx: AppContext, parent: QWidget | None = None, name: str | None = None
) -> NoiseProfile | None:
    tr = ctx.tr
    profiles, _warnings = ctx.noise_profiles.list_profiles()
    if name is None:
        if not profiles:
            QMessageBox.information(parent, tr("noise.profile.load"), tr("noise.profile.none"))
            return None
        name, ok = QInputDialog.getItem(
            parent, tr("noise.profile.load"), tr("noise.profile.pick"),
            [p.name for p in profiles], 0, False,
        )  # fmt: skip
        if not ok:
            return None
    profile = next((p for p in profiles if p.name == name), None)
    if profile is None:
        ctx.report_error("noise.profile.load", ValueError(tr("noise.profile.missing", name=name)))
        return None
    apply_noise_profile(ctx.settings, profile)
    return profile


def import_profile_file(
    ctx: AppContext, parent: QWidget | None = None, path: Path | None = None
) -> NoiseProfile | None:
    tr = ctx.tr
    if path is None:
        chosen, _ = QFileDialog.getOpenFileName(
            parent, tr("noise.profile.import"), str(Path.home()), tr("noise.profile.filter")
        )
        if not chosen:
            return None
        path = Path(chosen)
    try:
        profile = ctx.noise_profiles.import_file(
            path,
            confirm_overwrite=lambda name: _confirm_overwrite(
                ctx, parent, tr("noise.profile.import"), name
            ),
        )
        if profile is None:
            return None
    except (NoiseFormatError, ValueError, OSError) as exc:
        QMessageBox.warning(
            parent, tr("noise.profile.import"), tr("noise.profile.bad", reason=str(exc))
        )
        return None
    apply_noise_profile(ctx.settings, profile)
    return profile


def export_profile_file(
    ctx: AppContext, parent: QWidget | None = None, path: Path | None = None
) -> Path | None:
    tr = ctx.tr
    if path is None:
        chosen, _ = QFileDialog.getSaveFileName(
            parent, tr("noise.profile.export"), str(ctx.export_start_dir() / "noise.json"),
            tr("noise.profile.filter"),
        )  # fmt: skip
        if not chosen:
            return None
        path = Path(chosen)
    try:
        ctx.noise_profiles.export_file(current_noise(ctx), path)
    except OSError as exc:
        ctx.report_error("noise.profile.export", exc)
        return None
    return path


# ── 面板 ───────────────────────────────────────────────────────────────
_SUBSCRIPT_DIGITS = {chr(0x2080 + d): str(d) for d in range(10)}


def _symbol_markup(text: str) -> str:
    """「p₁」→「p<sub>1</sub>」。介面字型沒有下標數字（₁），系統借別的字型來畫，和 p 之間會空一格；
    改用 HTML 的 <sub>，下標用同一個字型縮小畫，就貼著 p。"""
    out: list[str] = []
    for char in text:
        if char in _SUBSCRIPT_DIGITS:
            out.append(f"<sub>{_SUBSCRIPT_DIGITS[char]}</sub>")
        else:
            out.append(html.escape(char))
    return "".join(out)


def _fit_probability_slider(slider: NotchSlider, value: float) -> None:
    """機率的滑桿：一般的雜訊很小，範圍 0～0.2、每 0.01 一格；值超過 0.2 就放大到 0～1、每 0.1 一格。"""
    if value <= 0.2 + 1e-9:
        slider.set_domain(0.0, 0.2, 0.01, major_every=5)
    else:
        slider.set_domain(0.0, 1.0, 0.1, major_every=5)
    slider.set_value_float(value)


class NoisePanel(QWidget):
    COLUMNS = (
        "noise.col.on",
        "noise.col.channel",
        "noise.col.gates",
        "noise.col.qubits",
        "noise.col.params",
    )

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.setObjectName("NoisePanel")
        self.ctx = ctx
        tr = ctx.tr
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        card = Card(object_name="NoiseCard")
        scroll = QScrollArea()
        scroll.setObjectName("NoiseScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(card)
        scroll.viewport().setAutoFillBackground(False)
        card.setAutoFillBackground(False)
        outer.addWidget(scroll)
        self.fade = ScrollFade(scroll, ctx)  # 下面還有內容時，底緣淡出提示
        body = card.body

        self.enabled = InkSwitch(tr("experiment.noise"), ctx)
        self.enabled.setObjectName("NoiseEnabled")
        self.enabled.toggled.connect(lambda v: ctx.settings.set("sim.noise_enabled", bool(v)))
        body.addWidget(self.enabled)

        # ── 來源 ──
        body.addWidget(self._title("noise.section.source"))
        self.source_label = QLabel("")
        self.source_label.setObjectName("NoiseSourceLabel")
        self.source_label.setWordWrap(True)
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.source_label)
        row = FlowLayout()  # 英文的兩顆按鈕並排超過 365 px：放不下就換行
        self.pick_backend = QPushButton(tr("noise.backend.pick_button"))
        self.pick_backend.setObjectName("NoisePickBackend")
        self.pick_backend.clicked.connect(lambda: pick_fake_backend(ctx, self.window()))
        self.clear_source = QPushButton(tr("noise.backend.clear"))
        self.clear_source.setObjectName("NoiseClearSource")
        self.clear_source.clicked.connect(lambda: clear_source(ctx))
        row.addWidget(self.pick_backend)
        row.addWidget(self.clear_source)
        body.addLayout(row)
        self.warnings = QLabel("")
        self.warnings.setObjectName("NoiseWarnings")
        self.warnings.setWordWrap(True)
        self.warnings.setProperty("qcsRole", "muted")
        body.addWidget(self.warnings)

        # ── 快速設定（摘要）──
        body.addWidget(self._title("noise.section.quick"))
        self.quick = QLabel(tr("noise.quick.summary"))
        self.quick.setObjectName("NoiseQuick")
        self.quick.setWordWrap(True)
        self.quick.setProperty("qcsRole", "muted")
        self.quick.setToolTip(tr("noise.quick.summary.tip"))
        body.addWidget(self.quick)
        # 用假後端時改成醒目的行內提示（設計審查第 7 點、第四份審查第 3 點），上面的灰字摘要收起來
        self.backend_notice = InlineNotice("info", object_name="NoiseBackendNotice")
        self.backend_notice.setVisible(False)
        body.addWidget(self.backend_notice)
        # 開關、來源、數值原本分散在「實驗設定」卡片與這個面板：在這裡直接改，和卡片是同一組設定。
        # 四欄「符號｜說明｜數值｜滑桿」（第四份審查第 3 點）：符號和說明分開，數值欄才會上下對齊，
        # 說明短（「單位元閘」），窄的停靠區也放得下；完整說明在摘要與工具提示
        self.quick_grid = QGridLayout()
        self.quick_grid.setColumnStretch(3, 1)
        self.quick_spins: dict[str, QDoubleSpinBox] = {}
        self.quick_sliders: dict[str, NotchSlider] = {}
        for row, (key, label) in enumerate(
            (
                ("p1", "experiment.p1"),
                ("p2", "experiment.p2"),
                ("readout", "experiment.e"),
            )
        ):
            plain = tr(f"noise.quick.symbol.{key}")
            symbol = QLabel(_symbol_markup(plain))
            symbol.setObjectName(f"NoiseQuickSymbol_{key}")
            symbol.setTextFormat(Qt.TextFormat.RichText)
            symbol.setAccessibleName(plain)  # 螢幕閱讀器念「p₁」，不念標記
            describe = QLabel(tr(f"noise.quick.desc.{key}"))
            describe.setObjectName(f"NoiseQuickDesc_{key}")
            describe.setProperty("qcsRole", "muted")
            # 大字級（20 px）或英文時四欄會比停靠區寬：說明欄放不下就換行，其他三欄不動
            describe.setWordWrap(True)
            spin = StrictDoubleSpinBox()
            spin.setObjectName(f"NoiseQuick_{key}")
            spin.setDecimals(4)
            spin.setSingleStep(0.01)
            spin.setRange(0.0, 1.0)
            spin.valueChanged.connect(lambda v, k=key: ctx.settings.set(f"sim.{k}", float(v)))
            spin.setAccessibleName(tr(label))  # 螢幕閱讀器念「p₁（單位元閘）」，不是只念數字
            self.quick_spins[key] = spin
            slider = NotchSlider(ctx, major_every=5)
            slider.setObjectName(f"NoiseQuickSlider_{key}")
            slider.setMinimumWidth(NOISE_QUICK_SLIDER_MIN_WIDTH)
            _fit_probability_slider(slider, spin.value())
            # 拖動中只更新旁邊的數字；放開才寫進設定（設定一改，結果就算過期、介面重畫）
            slider.previewed.connect(lambda v, sp=spin: show_value(sp, v))
            slider.committed.connect(lambda v, k=key: ctx.settings.set(f"sim.{k}", round(v, 6)))
            slider.setAccessibleName(tr(label))
            self.quick_sliders[key] = slider
            self.quick_grid.addWidget(symbol, row, 0)
            self.quick_grid.addWidget(describe, row, 1)
            self.quick_grid.addWidget(spin, row, 2)
            self.quick_grid.addWidget(slider, row, 3)
        body.addLayout(self.quick_grid)

        # ── 進階規則 ──
        body.addWidget(self._title("noise.section.rules"))
        kinds = (MARK, TEXT, TEXT, TEXT, TEXT)
        columns = [(tr(key), kind) for key, kind in zip(self.COLUMNS, kinds, strict=True)]
        self.table = DataTable(ctx, "NoiseRulesTable", columns, stretch=len(columns) - 1)
        self.table.itemChanged.connect(self._rule_toggled)
        self.table.itemSelectionChanged.connect(self._sync_buttons)
        # 連點勾選框是勾了又取消，不是要編輯
        self.table.itemDoubleClicked.connect(lambda i: i.column() and self.edit_selected())
        # 空狀態：沒有規則時表格裡只放一行灰字，不加圖示（一張空表看起來像還沒載入）
        self.rules_empty = QLabel(tr("noise.rules.empty"))
        self.rules_empty.setObjectName("NoiseRulesEmpty")
        self.rules_empty.setProperty("qcsRole", "muted")
        self.rules_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.rules_empty.setWordWrap(True)
        self.rules_empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        empty_layout = QVBoxLayout(self.table.viewport())
        empty_layout.addWidget(self.rules_empty)
        body.addWidget(self.table)
        # 放不下就換行（英文、大字級、寬鬆密度時），面板最小寬度不會被這排按鈕撐大
        buttons = FlowLayout()
        self.btn: dict[str, QPushButton] = {}
        for key, handler in (
            ("add", lambda: add_rule(ctx, self.window())),
            ("edit", self.edit_selected),
            ("delete", self.delete_selected),
            ("up", lambda: self.move_selected(-1)),
            ("down", lambda: self.move_selected(1)),
        ):
            button = QPushButton(MOVE_GLYPHS.get(key) or tr(f"noise.rule.{key}"))
            button.setObjectName(f"NoiseRule_{key}")
            if key in MOVE_GLYPHS:  # 只有箭頭：說明放工具提示，螢幕閱讀器念「上移」不是念箭頭
                button.setProperty("qcsRole", "icon")
                button.setToolTip(tr(f"noise.rule.{key}"))
                button.setAccessibleName(tr(f"noise.rule.{key}"))
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # 滑鼠點擊不取得焦點
            button.clicked.connect(handler)
            buttons.addWidget(button)
            self.btn[key] = button
        body.addLayout(buttons)
        self.rules_note = QLabel(tr("noise.note.compose"))
        self.rules_note.setObjectName("NoiseRulesNote")
        self.rules_note.setWordWrap(True)
        self.rules_note.setProperty("qcsRole", "muted")
        body.addWidget(self.rules_note)

        # ── 讀取錯誤緩解 ──
        body.addWidget(self._title("noise.section.mitigation"))
        self.mitigate = QCheckBox(tr("noise.mitigation.enable"))
        self.mitigate.setObjectName("NoiseMitigate")
        self.mitigate.setToolTip(tr("noise.mitigation.tip"))
        self.mitigate.toggled.connect(lambda v: ctx.settings.set("sim.mitigate_readout", bool(v)))
        body.addWidget(self.mitigate)
        self.mitigation_status = QLabel("")
        self.mitigation_status.setObjectName("NoiseMitigationStatus")
        self.mitigation_status.setWordWrap(True)
        self.mitigation_status.setProperty("qcsRole", "muted")
        self.mitigation_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.mitigation_status)

        # ── 設定檔 ──
        body.addWidget(self._title("noise.section.profiles"))
        self.profiles = ElidedCombo()
        self.profiles.setObjectName("NoiseProfiles")
        # 依「最少字數」決定寬度，不依最長的名稱：設定檔名稱很長時，面板最小寬度不會被撐大
        self.profiles.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.profiles.setMinimumContentsLength(6)
        # 英文、大字級時，清單和「載入」「刪除」並排會超過停靠區。清單獨佔一行，
        # 按鈕在下一行依可用寬度折行，長名稱也能從提示讀到全名。
        self.profiles.currentTextChanged.connect(self._show_profile_name)
        body.addWidget(self.profiles)
        self.load_button = QPushButton(tr("noise.profile.load_button"))
        self.load_button.setObjectName("NoiseProfileLoad")
        self.load_button.clicked.connect(self._load_selected)
        self.delete_profile_button = QPushButton(tr("noise.profile.delete_button"))
        self.delete_profile_button.setObjectName("NoiseProfileDelete")
        self.delete_profile_button.clicked.connect(self._delete_selected_profile)
        profile_actions = FlowLayout()
        profile_actions.addWidget(self.load_button)
        profile_actions.addWidget(self.delete_profile_button)
        for key, handler in (
            ("save", self._save_profile),
            ("import", lambda: import_profile_file(ctx, self.window())),
            ("export", lambda: export_profile_file(ctx, self.window())),
        ):
            button = QPushButton(tr(f"noise.profile.{key}_button"))
            button.setObjectName(f"NoiseProfile_{key}")
            button.clicked.connect(handler)
            profile_actions.addWidget(button)
        body.addLayout(profile_actions)
        self.profile_warnings = QLabel("")
        self.profile_warnings.setObjectName("NoiseProfileWarnings")
        self.profile_warnings.setWordWrap(True)
        self.profile_warnings.setProperty("qcsRole", "muted")
        body.addWidget(self.profile_warnings)
        body.addStretch(1)

        ctx.settings.changed.connect(lambda k: self.refresh() if k.startswith("sim.") else None)
        # 匯入 IBM 套件時，即使在背景執行緒也會搶 GIL、觸發耗時的垃圾回收。
        # 切換工作區後重新算閒置時間；只延後預載，直接開假後端挑選器仍會立即載入。
        warmup = QTimer(self)
        warmup.setSingleShot(True)
        warmup.setInterval(PREWARM_DELAY_MS)
        workspaces = ctx.services.get("workspaces")
        if workspaces is not None:
            disconnect = workspaces.changed.connect(warmup.start)
            warmup.timeout.connect(disconnect)
            warmup.destroyed.connect(lambda *_: disconnect())
        warmup.timeout.connect(prewarm)
        warmup.start()
        ctx.document.changed.connect(lambda _r: self._refresh_source())
        ctx.noise_profiles.changed.connect(lambda *_a: self._refresh_profiles())
        ctx.results.mitigation_changed.connect(lambda *_a: self._refresh_mitigation())
        ctx.results.sample_result_changed.connect(lambda *_a: self._refresh_mitigation())
        self.refresh()

    def _title(self, key: str) -> QLabel:
        label = QLabel(self.ctx.tr(key))
        label.setProperty("qcsRole", "title")
        return label

    # ── 重畫 ───────────────────────────────────────────
    def refresh(self) -> None:
        self._refresh_enabled()
        self._refresh_source()
        self._refresh_quick()
        self._refresh_table()
        self._refresh_profiles()
        self._refresh_mitigation()

    def _refresh_enabled(self) -> None:
        self.enabled.blockSignals(True)
        self.enabled.setChecked(bool(self.ctx.settings.get("sim.noise_enabled")))
        self.enabled.blockSignals(False)

    def _backend(self) -> str | None:
        return fake_backend_name(self.ctx.settings.get("sim.noise_source") or None)

    def _refresh_source(self) -> None:
        ctx, tr = self.ctx, self.ctx.tr
        name = self._backend()
        self.clear_source.setVisible(name is not None)
        if name is None:
            self.source_label.setText(tr("noise.source.custom"))
            self.warnings.setText("")
            self.warnings.setVisible(False)
            return
        try:
            text = (
                tr("noise.source.backend", name=name)
                + "\n"
                + summary_text(ctx, backend_summary(name))
            )
            notes = backend_warnings(
                name, ctx.document.model.num_qubits, circuit_two_qubit_pairs(ctx.document.model)
            )
        except Exception as exc:  # 後端名稱不存在（舊版專案檔、手改設定）
            text, notes = tr("noise.source.broken", name=name, reason=str(exc)), []
        self.source_label.setText(text)
        self.warnings.setText("\n".join(f"⚠ {n}" for n in notes))
        self.warnings.setVisible(bool(notes))

    def _refresh_quick(self) -> None:
        s, tr = self.ctx.settings, self.ctx.tr
        name = self._backend()
        using_backend = name is not None
        # 用假後端時這三個數字「不作用」（設計審查第 7 點）：不只是暫時不能改，而是根本不會參與這次的
        # 模擬。欄位變灰、標上 inactive（螢幕閱讀器念得到原因），上面的說明改成醒目的說明框
        reason = tr("noise.quick.inactive", name=name) if using_backend else ""
        for key, spin in self.quick_spins.items():
            show_value(spin, float(s.get(f"sim.{key}")))
            spin.setEnabled(not using_backend)
            set_field_state(spin, "inactive" if using_backend else None, reason)
            slider = self.quick_sliders[key]
            _fit_probability_slider(slider, spin.value())
            slider.setEnabled(not using_backend)
            set_field_state(slider, "inactive" if using_backend else None, reason)
        if using_backend:
            self.backend_notice.set_message(
                "info", tr("noise.quick.ignored.title", name=name), tr("noise.quick.ignored")
            )
        self.backend_notice.setVisible(using_backend)
        self.quick.setVisible(not using_backend)

    def _gates_text(self, rule: NoiseRule) -> str:
        if rule.channel == READOUT:
            return DASH
        if rule.gates == ALL_1Q:
            return self.ctx.tr("noise.gates.all_1q")
        if rule.gates == ALL_2Q:
            return self.ctx.tr("noise.gates.all_2q")
        return ", ".join(rule.gates)

    def _params_text(self, rule: NoiseRule) -> str:
        tr = self.ctx.tr
        return ", ".join(
            f"{tr(f'noise.param.{name}')}={fmt_value(value)}" for name, value in rule.params
        )

    def _row_texts(self, rule: NoiseRule) -> tuple[str, str, str, str]:
        tr = self.ctx.tr
        spec = NOISE_CHANNELS.get(rule.channel)
        return (
            tr(spec.title_key) if spec else rule.channel,
            self._gates_text(rule),
            tr("noise.qubits.all") if rule.qubits is None else ", ".join(map(str, rule.qubits)),
            self._params_text(rule),
        )

    def _rule_toggled(self, item: QTableWidgetItem) -> None:
        if item.column() == 0:
            self._set_enabled(item.row(), item.checkState() == Qt.CheckState.Checked)

    def _refresh_table(self) -> None:
        tr = self.ctx.tr
        rules = rules_now(self.ctx)
        selected = self.selected_index()
        with self.table.filling():
            self.table.setRowCount(len(rules))
            for row, rule in enumerate(rules):
                self.table.put_check(row, 0, rule.enabled)
                for col, text in enumerate(self._row_texts(rule), start=1):
                    # 停用的規則文字變淡，不靠勾選框也看得出來
                    self.table.put(row, col, text, dim=not rule.enabled)
            if selected is not None and selected < len(rules):
                self.table.selectRow(selected)
        self.table.show_rows(max(3, min(len(rules), 10)))  # 規則多了表跟著長，再多就捲動
        self.rules_empty.setVisible(not rules)
        locked = self._backend() is not None
        self.table.setEnabled(not locked)
        # 鎖住（使用假後端）時整張表明顯變淡，一眼看得出不能編輯
        if locked and self.table.graphicsEffect() is None:
            effect = QGraphicsOpacityEffect(self.table)
            effect.setOpacity(0.4)
            self.table.setGraphicsEffect(effect)
        elif not locked and self.table.graphicsEffect() is not None:
            self.table.setGraphicsEffect(None)
        self.rules_note.setText(tr("noise.note.locked" if locked else "noise.note.compose"))
        self._sync_buttons()

    def _refresh_mitigation(self) -> None:
        ctx, tr = self.ctx, self.ctx.tr
        on = bool(ctx.settings.get("sim.mitigate_readout"))
        self.mitigate.blockSignals(True)
        self.mitigate.setChecked(on)
        self.mitigate.blockSignals(False)
        results = ctx.results
        if not on:
            text = tr("noise.mitigation.status.off")
        elif results.mitigation_error is not None:
            code, message = results.mitigation_error
            key = f"noise.mitigation.status.{code}"
            text = tr(key, limit=MAX_MITIGATION_QUBITS) if ctx.catalog.has(key) else message
        elif results.mitigation_running:
            text = tr("noise.mitigation.status.running")
        elif (outcome := results.current_mitigation()) is not None:
            cal = outcome.calibration
            items = [
                tr(
                    "noise.mitigation.cal_item",
                    q=q,
                    p01=f"{cal.p01(q):.2%}",
                    p10=f"{cal.p10(q):.2%}",
                )
                for q in range(min(cal.num_qubits, 6))
            ]
            more = "…" if cal.num_qubits > 6 else ""
            text = tr(
                "noise.mitigation.status.done",
                shots=cal.shots,
                cal=lmsg("gui.file_actions.01").join(items) + more,
            )
        else:
            text = tr("noise.mitigation.status.idle")
        self.mitigation_status.setText(text)

    def _show_profile_name(self, name: str) -> None:
        # 名稱可能來自匯入的檔案，不讓 Qt 把它當成 HTML。
        self.profiles.setToolTip(f"<qt>{html.escape(name)}</qt>" if "<" in name else name)

    def _refresh_profiles(self) -> None:
        profiles, warnings = self.ctx.noise_profiles.list_profiles()
        current = self.profiles.currentText()
        self.profiles.blockSignals(True)
        self.profiles.clear()
        self.profiles.addItems([p.name for p in profiles])
        self.profiles.setCurrentIndex(max(0, self.profiles.findText(current)))
        self.profiles.blockSignals(False)
        self._show_profile_name(self.profiles.currentText())
        self.load_button.setEnabled(bool(profiles))
        self.delete_profile_button.setEnabled(bool(profiles))
        self.profile_warnings.setText(
            "\n".join(self.ctx.tr("noise.profile.skipped", reason=w) for w in warnings)
        )

    def _save_profile(self) -> None:
        path = save_profile(self.ctx, self.window())
        if path is None:
            return
        name = read_profile(path).name  # 剛存的那一份直接選起來，接著載入的才不是舊的
        self.profiles.setCurrentIndex(self.profiles.findText(name))
        self._show_profile_name(name)

    # ── 規則的操作 ─────────────────────────────────────
    def selected_index(self) -> int | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return rows[0].row() if rows else None

    def _sync_buttons(self) -> None:
        locked = self._backend() is not None
        index = self.selected_index()
        count = self.table.rowCount()
        self.btn["add"].setEnabled(not locked)
        self.btn["edit"].setEnabled(not locked and index is not None)
        self.btn["delete"].setEnabled(not locked and index is not None)
        self.btn["up"].setEnabled(not locked and index is not None and index > 0)
        self.btn["down"].setEnabled(not locked and index is not None and index < count - 1)

    def _set_enabled(self, row: int, enabled: bool) -> None:
        rules = list(rules_now(self.ctx))
        if not 0 <= row < len(rules):
            return
        r = rules[row]
        rules[row] = NoiseRule(r.channel, r.params, r.gates, r.qubits, enabled)
        set_rules(self.ctx, rules)

    def edit_selected(self) -> None:
        index = self.selected_index()
        if index is not None and self._backend() is None:
            edit_rule(self.ctx, index, self.window())

    def delete_selected(self) -> None:
        index = self.selected_index()
        if index is None:
            return
        rules = list(rules_now(self.ctx))
        del rules[index]
        set_rules(self.ctx, rules)

    def move_selected(self, step: int) -> None:
        index = self.selected_index()
        if index is None:
            return
        target = index + step
        rules = list(rules_now(self.ctx))
        if not 0 <= target < len(rules):
            return
        rules[index], rules[target] = rules[target], rules[index]
        set_rules(self.ctx, rules)
        self.table.selectRow(target)

    # ── 設定檔的操作 ───────────────────────────────────
    def _load_selected(self) -> None:
        name = self.profiles.currentText()
        if name:
            load_profile(self.ctx, self.window(), name)

    def _delete_selected_profile(self) -> None:
        name = self.profiles.currentText()
        if not name:
            return
        tr = self.ctx.tr
        if hold_confirm.confirm_hold(
            self.ctx,
            self.window(),
            tr("noise.profile.delete_button"),
            tr("noise.profile.confirm_delete", name=name),
            tr("hold.action.delete"),
        ):
            self.ctx.noise_profiles.delete(name)
