"""Issue #125 結果與分析面板介面修正回歸測試。"""

from __future__ import annotations

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.project import new_project, open_project_from, save_project_to
from qcs.core.sim.service import BasisResult, SimResult
from qcs.gui.panels.advanced_figures import AdvancedFiguresPanel
from qcs.gui.panels.inspector_checks import ChecksPage
from qcs.gui.panels.model_panel import ModelPanel, _fmt_csv
from qcs.gui.panels.noise_panel import FakeBackendDialog
from qcs.gui.panels.quantum_info import DASH, QuantumInfoPanel
from qcs.gui.panels.results import HistogramPanel, StatevectorPanel
from qcs.gui.panels.step_inspector import StepInspectorPanel
from qcs.gui.panels.transpile_panel import TranspilePanel
from qcs.gui.panels.vqe import VqePanel

pytestmark = pytest.mark.gui


def _fake_result(ctx, *, noise_enabled: bool = True) -> SimResult:
    vec = np.array([1.0, 0.0, 0.0, 0.0], dtype=complex)
    rho = np.outer(vec, vec.conj())
    return SimResult(
        revision=ctx.document.revision,
        num_qubits=ctx.document.model.num_qubits,
        shots=100,
        seed=1,
        noise_enabled=noise_enabled,
        statevector=vec,
        fidelity=0.98 if noise_enabled else None,
        density_matrix=rho if noise_enabled else None,
        bases={
            "Z": BasisResult(
                basis="Z",
                ideal_counts={"00": 100},
                noisy_counts={"00": 95, "01": 5} if noise_enabled else None,
                ideal_parity=1.0,
                noisy_parity=0.9 if noise_enabled else None,
                noisy_odd_probability=0.05 if noise_enabled else None,
            )
        },
        config_hash=ctx.current_config_hash(),
        non_noise_hash=ctx.current_non_noise_hash(),
    )


def test_statevector_adv_qi_clear_stale_banner_and_noise_only_stale_message(themed, qtbot) -> None:
    ctx = themed.ctx
    ctx.settings.set("appearance.motion", "off")
    sv = StatevectorPanel(ctx)
    adv = AdvancedFiguresPanel(ctx)
    qi = QuantumInfoPanel(ctx)
    hist = HistogramPanel(ctx)
    for w in (sv, adv, qi, hist):
        qtbot.addWidget(w)
        w.resize(640, 480)
        w.show()

    res = _fake_result(ctx, noise_enabled=True)
    ctx.results.accept_statevector(ctx.document.revision, res.statevector, ctx.document.revision)
    ctx.results.accept_result(res, ctx.document.revision)
    QApplication.processEvents()

    ctx.settings.set("sim.p1", float(ctx.settings.get("sim.p1")) + 0.01)
    QApplication.processEvents()
    assert ctx.result_state() == "stale"
    assert ctx.stale_reason() == "noise"
    hist.status_bar.update_state()
    assert hist.status_bar.text.text() in (
        ctx.tr("results.state.stale_noise"),
        ctx.tr("results.state.stale_noise.short"),
    )

    ctx.document.execute(AddOperation("h", (0,), column=0))
    new_vec = np.array([1 / np.sqrt(2), 1 / np.sqrt(2), 0.0, 0.0], dtype=complex)
    ctx.results.accept_statevector(ctx.document.revision, new_vec, ctx.document.revision)
    QApplication.processEvents()

    assert ctx.result_state() == "stale"
    assert sv._panel_result_state() == "valid"
    assert not sv._stale_badge.isVisible()
    assert adv._panel_result_state() == "valid"
    assert not adv._stale_badge.isVisible()
    assert qi._panel_result_state() == "valid"
    assert not qi._stale_badge.isVisible()

    adv.set_kind("city")
    adv.source.set_value("noisy")
    QApplication.processEvents()
    assert adv._panel_result_state() == "stale"


def test_advanced_figures_qsphere_and_ket_always_report_ideal_source(themed, qtbot) -> None:
    ctx = themed.ctx
    adv = AdvancedFiguresPanel(ctx)
    qtbot.addWidget(adv)
    res = _fake_result(ctx, noise_enabled=True)
    ctx.results.accept_statevector(ctx.document.revision, res.statevector, ctx.document.revision)
    ctx.results.accept_result(res, ctx.document.revision)
    adv.set_kind("city")
    adv.source.set_value("noisy")
    assert adv._state_source() == "noisy"

    for kind in ("qsphere", "ket"):
        adv.set_kind(kind)
        assert adv._state_source() == "ideal"


def test_quantum_info_empty_subsystem_shows_dash_and_reminder(themed, qtbot) -> None:
    ctx = themed.ctx
    qi = QuantumInfoPanel(ctx)
    qtbot.addWidget(qi)
    vec = np.array([1 / np.sqrt(2), 0.0, 0.0, 1 / np.sqrt(2)], dtype=complex)
    ctx.results.accept_statevector(ctx.document.revision, vec, ctx.document.revision)
    qi.refresh()
    assert len(qi.subsystem_boxes) == 2

    for box in qi.subsystem_boxes:
        box.setChecked(False)
    qi.refresh()
    assert qi.selected_subsystem() == ()
    assert qi.values["entanglement_entropy"].text() == DASH
    assert qi.values["entanglement_entropy"].toolTip() == ctx.tr("info.subsystem.empty")
    assert qi.values["mutual_information"].text() == DASH


def test_histogram_clears_on_new_project_and_open_project(themed, qtbot, tmp_path) -> None:
    ctx = themed.ctx
    hist = HistogramPanel(ctx)
    qtbot.addWidget(hist)
    hist.show()
    res = _fake_result(ctx, noise_enabled=False)
    ctx.results.accept_result(res, ctx.document.revision)
    QApplication.processEvents()
    assert hist.stack.currentWidget() is hist.figure

    saved = save_project_to(ctx, tmp_path / "demo.qcs")
    new_project(ctx)
    QApplication.processEvents()
    assert ctx.results.result is None
    assert hist.stack.currentWidget() is hist.empty

    res2 = _fake_result(ctx, noise_enabled=False)
    ctx.results.accept_result(res2, ctx.document.revision)
    QApplication.processEvents()
    assert hist.stack.currentWidget() is hist.figure

    open_project_from(ctx, saved)
    QApplication.processEvents()
    assert ctx.results.result is None
    assert hist.stack.currentWidget() is hist.empty


def test_step_inspector_over_16_qubits_shows_reason_at_top(themed, qtbot) -> None:
    from qcs.app.step_inspector import TOOLARGE

    ctx = themed.ctx
    panel = StepInspectorPanel(ctx)
    qtbot.addWidget(panel)
    panel.show()
    panel.insp.status = TOOLARGE
    panel.insp.timeline = None
    panel.refresh()
    assert panel.status_label.isVisible()
    assert panel.status_label.text() == ctx.tr("inspect.error.size")
    assert panel.empty._layout.stretch(0) == 0


def test_beginner_statevector_toggle_amplitudes_refits_columns(themed, qtbot) -> None:
    ctx = themed.ctx
    ctx.settings.set("ui.mode", "beginner")
    ctx.settings.set("ui.beginner_amplitudes", False)
    sv = StatevectorPanel(ctx)
    qtbot.addWidget(sv)
    sv.resize(520, 420)
    sv.show()
    vec = np.array([1 / np.sqrt(2), 1 / np.sqrt(2), 0.0, 0.0], dtype=complex)
    ctx.results.accept_statevector(ctx.document.revision, vec, ctx.document.revision)
    sv.refresh()
    QApplication.processEvents()

    assert sv.table.isColumnHidden(1)
    ctx.settings.set("ui.beginner_amplitudes", True)
    QApplication.processEvents()
    assert not sv.table.isColumnHidden(1)
    total_width = sum(sv.table.columnWidth(c) for c in range(4))
    assert total_width <= sv.table.viewport().width() + 2


def test_checks_describe_vector_uses_minus_and_i(themed, qtbot) -> None:
    from qcs.app.step_inspector import inspector_of

    ctx = themed.ctx
    tab = ChecksPage(ctx, inspector_of(ctx))
    qtbot.addWidget(tab)
    text_real = tab._describe_vector(np.array([1 / np.sqrt(2), -1 / np.sqrt(2), 0.0, 0.0]))
    assert " - " in text_real
    assert "+ -" not in text_real
    text_imag = tab._describe_vector(np.array([0.5 + 0.5j, -0.5j, 0.0, 0.0]))
    assert "i|" in text_imag
    assert "j" not in text_imag


def test_transpile_backend_basis_label_and_fake_backend_dialog_navigation(themed, qtbot) -> None:
    ctx = themed.ctx
    panel = TranspilePanel(ctx)
    qtbot.addWidget(panel)
    panel.use_backend("FakeManilaV2")
    assert panel.basis_box.currentData() == "backend"
    assert "FakeManilaV2" in panel.basis_box.currentText()

    panel.gates_edit.setText("rx, rz")
    panel._gates_edited("rx, rz")
    assert panel.basis_box.currentData() == "custom"

    dlg = FakeBackendDialog(ctx, intro_key="transpile.backend.intro")
    qtbot.addWidget(dlg)
    dlg.show()
    assert dlg.intro is not None
    assert "T1" not in dlg.intro.text()
    dlg.search.setFocus()
    dlg.search.setText("manila")
    QApplication.processEvents()
    key_down = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Down, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(dlg.search, key_down)
    QApplication.processEvents()
    assert dlg.list.currentItem() is not None
    assert not dlg.list.currentItem().isHidden()


def test_model_panel_zero_time_csv_minus_zero_and_longitudinal_h_restore(themed, qtbot) -> None:
    ctx = themed.ctx
    panel = ModelPanel(ctx)
    qtbot.addWidget(panel)
    panel.show()

    panel.stop.setValue(0.0)
    panel.start("entropy")
    assert panel.status.text() == ctx.tr("physics.time_error")
    assert _fmt_csv(-0.0) == "0"
    assert _fmt_csv(0.0) == "0"

    assert panel.h.value() == pytest.approx(1.0)
    idx_long = panel.kind.findData("longitudinal")
    idx_tfim = panel.kind.findData("transverse")
    panel.kind.setCurrentIndex(idx_long)
    QApplication.processEvents()
    assert panel.h.value() == pytest.approx(0.7)
    assert panel.status.text() == ctx.tr("physics.longitudinal_h_adjusted")

    panel.kind.setCurrentIndex(idx_tfim)
    QApplication.processEvents()
    assert panel.h.value() == pytest.approx(1.0)


def test_vqe_cancelled_before_first_result_shows_empty_cancel_message(themed, qtbot) -> None:
    ctx = themed.ctx
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    panel.job = object()
    panel.points = []
    panel._obsolete = False
    panel._stopped()
    assert panel.note.text() == ctx.tr("vqe.cancelled_empty")
    assert panel.values["energy"].text() == ctx.tr("vqe.na")


def test_ideal_information_does_not_show_stale_sampling_as_current(gui, qtbot) -> None:
    from tests.gui.test_quantum_info_panel import panel_of, wait_state

    ctx = gui.ctx
    ctx.run_command("template.load.bell.phi_plus")
    assert ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: ctx.results.result is not None, timeout=120000)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.refresh()
    assert "取樣" in panel.sampling.text() and "4096" in panel.sampling.text()
    ctx.document.execute(AddOperation("x", (0,)))
    wait_state(gui, qtbot)
    panel.refresh()
    assert ctx.result_state() == "stale" and panel.status_bar.state == "valid"
    assert np.isclose(abs(ctx.results.statevector[3]) ** 2, 0)
    assert panel.sampling.text() == ctx.tr("info.sampling.stale")
    assert ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: ctx.result_state() == "valid", timeout=120000)
    panel.refresh()
    assert "4096" in panel.sampling.text()
    # 改取樣設定而不改電路，也不能繼續顯示舊比較。
    ctx.settings.set("sim.shots", 1024)
    assert panel.sampling.text() == ctx.tr("info.sampling.stale")


def test_model_autofilled_h_does_not_leak_between_projects(themed, qtbot, tmp_path) -> None:
    from qcs.core.physics.hamiltonian import HamiltonianSpec

    ctx = themed.ctx
    panel = ModelPanel(ctx)
    qtbot.addWidget(panel)
    panel.store.set(HamiltonianSpec(kind="longitudinal", h=0.7, qubits=3))
    path = tmp_path / "mine.qcs"
    save_project_to(ctx, path)
    new_project(ctx)
    panel.kind.setCurrentIndex(panel.kind.findData("longitudinal"))
    assert panel.h.value() == pytest.approx(0.7)
    open_project_from(ctx, path)
    panel.kind.setCurrentIndex(panel.kind.findData("transverse"))
    assert panel.h.value() == pytest.approx(0.7)
    assert panel.store.spec.h == pytest.approx(0.7)


def test_status_bar_resize_does_not_hash_circuit(themed, qtbot, monkeypatch) -> None:
    from qcs.gui.widgets.result_status import ResultStatusBar

    ctx = themed.ctx
    ctx.results.accept_result(_fake_result(ctx), ctx.document.revision)
    bar = ResultStatusBar(ctx, inline=True)
    qtbot.addWidget(bar)
    calls = []
    original = ctx.stale_reason

    def traced():
        calls.append(1)
        return original()

    monkeypatch.setattr(ctx, "stale_reason", traced)
    bar.update_state()
    for width in (180, 200, 95, 400):
        bar.resize(width, 32)
        bar._fit()
    assert calls == []
    ctx.settings.set("sim.p1", float(ctx.settings.get("sim.p1")) + 0.01)
    assert bar.state == "stale"
    assert calls
    calls.clear()
    for width in (180, 90, 400):
        bar.resize(width, 32)
        bar._fit()
    assert calls == []
    assert "雜訊" in bar.toolTip() or "雜訊" in bar.text.text()


def test_project_change_notifies_correct_path_and_cleared_sample(themed, tmp_path) -> None:
    ctx = themed.ctx
    ctx.document.execute(AddOperation("h", (0,)))
    saved = save_project_to(ctx, tmp_path / "saved.qcs")
    observed = []
    ctx.document.changed.connect(
        lambda *_a: observed.append((ctx.project_path, ctx.results.result))
    )

    ctx.results.accept_result(_fake_result(ctx), ctx.document.revision)
    new_project(ctx)
    assert observed[-1] == (None, None)

    ctx.results.accept_result(_fake_result(ctx), ctx.document.revision)
    open_project_from(ctx, saved)
    assert observed[-1] == (saved, None)
