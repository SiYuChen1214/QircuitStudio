"""入門顯示的是機率。取樣、精確態與匯出都要用相符的單位。"""

from types import SimpleNamespace

import numpy as np
import pytest
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector

from qcs.core.viz import statevector_figure
from qcs.gui import export
from tests.gui.test_lazy_result_panels import show
from tests.gui.test_results_round10 import give_result


def heights(ax):
    return [bar.get_height() for bar in ax.patches]


def test_probabilities_and_phase_labels_match_native_qiskit(themed):
    qc = QuantumCircuit(2)
    qc.ry(np.pi / 3, 0)
    qc.s(0)
    vector = Statevector(qc)
    expected = vector.probabilities(qargs=[1, 0])
    fig = statevector_figure(
        vector.data,
        themed.theme.tokens,
        probabilities=True,
        angle_text=lambda a: str(round(np.degrees(a))),
    )
    ax = fig.axes[0]
    np.testing.assert_allclose(heights(ax), expected, atol=1e-12)
    np.testing.assert_allclose([a.xy[1] for a in ax.texts], [0.75, 0.25], atol=1e-12)
    assert [a.get_text() for a in ax.texts] == ["0", "90"]
    assert ax.patches[0].get_facecolor() != ax.patches[2].get_facecolor()
    assert ax.get_ylabel() == themed.ctx.tr("results.mode.prob")
    normal = statevector_figure(vector.data, themed.theme.tokens)
    np.testing.assert_allclose(heights(normal.axes[0]), np.sqrt(expected), atol=1e-12)


def test_using_beginner_layout_in_full_mode_does_not_override_beginner_units(gui):
    hist = show(gui, "results.histogram")
    manager = gui.window.workspaces
    manager.switch("builtin.beginner")
    assert hist.mode_control.value == "counts"
    manager.switch("builtin.all")
    gui.ctx.run_command("ui.mode.beginner")
    assert hist.mode_control.value == "prob"
    gui.ctx.run_command("ui.mode.research")
    assert hist.mode_control.value == "counts"


def test_mode_changes_do_not_resample_or_lose_full_mode_choices(gui):
    ctx = gui.ctx
    result = give_result(gui, noise=False)
    hist = show(gui, "results.histogram")
    assert hist.mode_control.value == "counts"
    previous_ribbon = gui.window.toolbar.ribbon
    ctx.run_command("ui.mode.beginner")
    assert previous_ribbon.isHidden()  # deleteLater 前就不能蓋住新功能區
    assert "4096" not in gui.window.run_label.text()
    assert "4096" in gui.window.run_label.toolTip()
    assert gui.window.docking.canvas_ratio() < 0.55
    assert hist.mode_control.value == "prob"
    hist.refresh()
    ax = hist.figure.figure.axes[0]
    np.testing.assert_allclose(ax.collections[0].get_offsets()[:, 0], [0.5, 0, 0, 0.5])
    assert "取樣估計" in ax.get_title() + ax.get_title(loc="left")
    assert ctx.results.result is result and result.bases["Z"].ideal_counts["11"] == 2048
    ctx.run_command("ui.mode.research")
    assert "4096" in gui.window.run_label.text()
    assert hist.mode_control.value == "counts"
    hist.mode_control._buttons["prob"].click()
    ctx.run_command("ui.mode.beginner")
    hist.mode_control._buttons["counts"].click()
    ctx.run_command("ui.mode.research")
    assert hist.mode_control.value == "prob"
    ctx.run_command("ui.mode.beginner")
    assert hist.mode_control.value == "counts"


def test_beginner_can_reveal_complex_numbers_and_mode_switch_restores_advanced_view(gui, qtbot):
    ctx = gui.ctx
    ctx.run_command("template.load.bell.phi_plus")
    qtbot.waitUntil(
        lambda: ctx.results.statevector_revision == ctx.document.revision, timeout=30000
    )
    ctx.run_command("ui.mode.beginner")
    sv = show(gui, "results.statevector")
    ax = sv.figure.figure.axes[0]
    assert sv.table.isColumnHidden(1) and sv.amplitudes.isVisible()
    np.testing.assert_allclose(heights(ax), [0.5, 0, 0, 0.5], atol=1e-12)
    event = SimpleNamespace(inaxes=ax, xdata=0, ydata=0.6)
    assert sv.bar_tip(event) is None  # 振幅 0.707…，但長條只到 0.5
    event.ydata = 0.4
    assert "0.5000" in sv.bar_tip(event) and "振幅" not in sv.bar_tip(event)
    sv.amplitudes.click()
    assert ctx.settings.get("ui.beginner_amplitudes")
    assert not sv.table.isColumnHidden(1) and "振幅" in sv.bar_tip(event)
    ctx.run_command("view.toggle_amplitudes")
    assert sv.table.isColumnHidden(1)
    ctx.run_command("ui.mode.research")
    sv = show(gui, "results.statevector")
    assert sv.amplitudes.isHidden() and not sv.table.isColumnHidden(1)
    assert heights(sv.figure.figure.axes[0])[0] == pytest.approx(1 / np.sqrt(2))


def test_export_uses_the_same_units_as_the_panels(gui, qtbot, monkeypatch, tmp_path):
    ctx = gui.ctx
    ctx.run_command("template.load.bell.phi_plus")
    ctx.run_command("ui.mode.beginner")
    ctx.run_command("sim.run")
    # 取樣與精確態是兩項獨立的背景工作，完成順序沒有保證。
    qtbot.waitUntil(
        lambda: (
            ctx.result_state() == "valid"
            and ctx.results.statevector_revision == ctx.document.revision
        ),
        timeout=60000,
    )
    rendered = {}
    monkeypatch.setattr(
        export, "save_figure", lambda fig, path, dpi: rendered.update({path.stem: fig.axes[0]})
    )
    options = export.ExportOptions(("hist_z", "statevector"), dpi=60, folder=tmp_path)
    export.export_figures(ctx, options)
    assert rendered["hist_z"].get_ylabel() == ctx.tr("results.mode.prob")
    # 預設會同時輸出理想與含雜訊兩組，分別正規化。
    series = rendered["hist_z"].containers
    assert len(series) == 2
    for bars in series:
        assert sum(bars.datavalues) == pytest.approx(1.0)
    assert rendered["statevector"].get_ylabel() == ctx.tr("results.mode.prob")
    np.testing.assert_allclose(heights(rendered["statevector"]), [0.5, 0, 0, 0.5], atol=1e-12)
    show(gui, "results.histogram").mode_control._buttons["counts"].click()
    export.export_figures(ctx, options)
    for bars in rendered["hist_z"].containers:
        assert sum(bars.datavalues) == ctx.results.result.shots
