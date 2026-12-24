"""面板透過 Windows spawn 收到 VQE 進度，並可取消。"""

import multiprocessing as mp

import pytest

from qcs.app.physics_model import model_of
from qcs.core.messages import lmsg
from qcs.core.physics.hamiltonian import HamiltonianSpec, transverse_ising
from qcs.core.vqe.ansatz import MAX_VQE_QUBITS
from qcs.core.vqe.solver import VqeRequest, run_vqe
from qcs.gui.panels.vqe import VqeJob, VqePanel

pytestmark = pytest.mark.gui


def test_vqe_panel_executes_background_worker_and_displays_exact_comparison(gui, qtbot):
    gui.window.docking.show_panel("results.vqe")
    panel = gui.window.docking.docks["results.vqe"].widget()
    assert isinstance(panel, VqePanel)
    panel.kind.setCurrentIndex(panel.kind.findData("hea"))
    panel.qubits.setValue(1)
    panel.depth.setValue(1)
    panel.starts.setValue(1)
    panel.operator.setText("Z")
    panel._start()
    assert panel.job is not None and panel.stop_button.isEnabled()
    qtbot.waitUntil(lambda: panel.job is None, timeout=30_000)
    assert panel.result is not None, panel.note.text()
    assert float(panel.values["energy"].text()) == pytest.approx(-1, abs=1e-8)
    assert float(panel.values["exact"].text()) == -1
    assert abs(float(panel.values["error"].text())) < 1e-8
    assert len(panel._figure.figure.axes[0].lines) == 2
    panel.depth.setValue(2)
    assert panel.result is None and panel._figure.isHidden()
    assert panel.points == [] and panel.bar.value() == 0
    assert all(label.text() == gui.ctx.tr("vqe.na") for label in panel.values.values())


def test_vqe_cancel_preserves_panel_usability(gui, qtbot):
    panel = VqePanel(gui.ctx)
    qtbot.addWidget(panel)
    panel.show()
    children = {child.pid for child in mp.active_children()}
    panel._start()
    assert panel.job is not None
    panel._cancel()
    qtbot.waitUntil(lambda: panel.job is None, timeout=30_000)
    assert panel.result is None
    assert panel.run_button.isEnabled() and not panel.stop_button.isEnabled()
    assert {child.pid for child in mp.active_children()} <= children


def test_project_change_cancels_and_ignores_queued_callbacks(themed, qtbot, monkeypatch):
    ctx, _ = themed
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    store = model_of(ctx)
    assert not panel.project.isEnabled()
    spec = HamiltonianSpec("cluster", 3, g=0.8, periodic=True)
    store.load(spec)
    panel.operator.setText("ZZ")
    panel.qubits.setValue(2)
    panel.project.setChecked(True)
    monkeypatch.setattr(VqeJob, "start", lambda self: None)
    panel._start()
    job = panel.job
    assert job.request.project_spec == spec
    job.progressed.emit(0.1, "1,-2.5")
    assert panel.points
    store.load(HamiltonianSpec(qubits=4))
    assert job.cancelled.is_set()
    assert not panel.points and not panel._plot_timer.isActive()
    job.progressed.emit(0.9, "2,-3")
    job.succeeded.emit(object())
    job.failed.emit(ValueError("stale"))
    job.stopped.emit()
    job.finished.emit()
    assert not panel.points and panel.result is None and panel.job is None
    assert panel.note.text() == ctx.tr("vqe.note")
    assert panel.run_button.isEnabled() and not panel.stop_button.isEnabled()
    store.load(None)
    assert not panel.project.isChecked()
    assert panel.operator.text() == "ZZ" and panel.qubits.value() == 2


def test_project_model_above_the_vqe_limit_is_explained(themed, qtbot):
    """專案的模型最多 256 個位元，VQE 只到 18 個。說明原因，不露出例外類別的名字。"""
    ctx, _ = themed
    model_of(ctx).set(HamiltonianSpec(qubits=40))
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    panel.project.setChecked(True)
    panel._start()
    assert panel.job.request.project_spec.qubits == 40
    qtbot.waitUntil(lambda: panel.job is None, timeout=30_000)
    assert panel.result is None
    assert panel.note.text() == ctx.tr(
        "vqe.failed", reason=lmsg("physics.error.spec", limit=MAX_VQE_QUBITS)
    )


def test_vqe_displays_resolved_difference_when_absolute_energies_round_together(
    themed, qtbot, monkeypatch
):
    from qcs.core.vqe.solver import run_vqe_input

    ctx, _ = themed
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    panel.kind.setCurrentIndex(panel.kind.findData("hva"))
    panel.qubits.setValue(1)
    panel.depth.setValue(1)
    panel.starts.setValue(1)
    panel.operator.setText("1e17*I + Z")
    monkeypatch.setattr(VqeJob, "start", lambda self: None)
    panel._start()
    job = panel.job
    job.succeeded.emit(run_vqe_input(job.request))
    job.finished.emit()
    assert panel.values["energy"].text() == panel.values["exact"].text()
    assert float(panel.values["error"].text()) == 1
    percent = float(panel.values["relative"].text().removesuffix("%"))
    assert percent == pytest.approx(1e-15, abs=0, rel=1e-6)


def test_worker_failure_clears_progress_and_retry_shows_roundtrip_precision(
    themed, qtbot, monkeypatch
):
    ctx, _ = themed
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    monkeypatch.setattr(VqeJob, "start", lambda self: None)
    panel._start()
    job = panel.job
    job.progressed.emit(0.1, "1,-2.5")
    job.failed.emit(ValueError("bad input"))
    job.finished.emit()
    assert panel.job is None and not panel.points and panel.result is None
    assert "bad input" in panel.note.text() and panel.run_button.isEnabled()
    panel._start()
    result = run_vqe(VqeRequest(transverse_ising(4), starts=1, evaluations_per_start=2))
    panel.job.succeeded.emit(result)
    panel.job.finished.emit()
    assert float(panel.values["energy"].text()) == result.energy
    assert float(panel.values["exact"].text()) == result.exact_energy
    assert float(panel.values["error"].text()) == result.energy - result.exact_energy


def test_progress_and_exact_lines_follow_data_colors_not_ui_colors(themed, qtbot):
    from matplotlib.colors import to_hex

    from qcs.core.vqe.solver import VqeResult
    from qcs.gui.theme.engine import tokens_from_settings

    ctx, theme = themed
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    panel.points = [(1, -1.0), (2, -1.9)]
    panel.result = VqeResult(-1.9, -2.0, 0.1, 0.05, (), (-1.0, -1.9), 2, 1)
    colors = {"chart.ideal": "#4632bb", "chart.reference": "#2d8199"}
    for accent in ("#f36410", "#a53c5f"):
        ctx.settings.set("appearance.accent", accent)
        theme.tokens = tokens_from_settings(ctx, snippet_tokens=colors)
        panel._theme_changed()
        lines = panel._figure.figure.axes[0].lines
        assert [to_hex(line.get_color()) for line in lines] == list(colors.values())
