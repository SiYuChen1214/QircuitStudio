"""真的操作模型面板、背景計算、畫布替換和存檔。"""

import pytest

from qcs.app.project import new_project, open_project_from, save_project_to
from qcs.gui.panels.model_panel import ModelPanel, PhysicsJob

pytestmark = pytest.mark.gui


def test_model_panel_can_preview_save_and_reopen(gui, qtbot, tmp_path):
    dock = gui.window.docking.docks["physics.model"]
    gui.window.docking.show_panel("physics.model")
    panel = dock.widget()
    assert isinstance(panel, ModelPanel)
    panel.kind.setCurrentIndex(panel.kind.findData("custom"))
    panel.expr.setText("-Z_0 Z_1 + 0.25 X_0")
    qtbot.waitUntil(lambda: "ZZII" in panel.preview.toPlainText() and gui.ctx.document.dirty)
    assert gui.ctx.document.dirty
    path = save_project_to(gui.ctx, tmp_path / "model")
    new_project(gui.ctx)
    assert panel.kind.currentData() == "transverse"
    open_project_from(gui.ctx, path)
    assert panel.kind.currentData() == "custom"
    assert "XIII" in panel.preview.toPlainText()  # 最左邊是 q0
    panel.expr.setText("X_20")
    qtbot.waitUntil(lambda: "20" in panel.status.text())
    assert not panel.preview.toPlainText()


def test_model_panel_graph_csv_ground_and_undo_trotter(gui, qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(PhysicsJob, "USE_PROCESS", False)
    gui.window.docking.show_panel("physics.model")
    panel = gui.window.docking.docks["physics.model"].widget()
    panel.qubits.setValue(2)
    panel.samples.setValue(3)
    panel.start("ground")
    qtbot.waitUntil(lambda: panel._job is None, timeout=15000)
    assert "能隙" in panel.status.text() or "Gap" in panel.status.text()
    panel.start("scan")
    qtbot.waitUntil(lambda: panel._job is None, timeout=15000)
    assert len(panel._rows) == 4, panel.status.text()
    path = tmp_path / "scan.csv"
    panel.export(path)
    assert path.read_text(encoding="utf-8-sig").splitlines()[0].startswith("h,")
    panel.start("entropy")
    qtbot.waitUntil(lambda: panel._job is None, timeout=15000)
    assert float(panel._rows[1][1]) == 0.0
    panel.method.setCurrentIndex(panel.method.findData("suzuki"))
    panel.start("circuit")
    qtbot.waitUntil(lambda: panel._job is None, timeout=15000)
    assert gui.ctx.document.model.operations
    assert gui.ctx.document.undo() and not gui.ctx.document.model.operations


def test_real_worker_cancel_ignores_queued_result_and_allows_a_new_job(gui, qtbot, monkeypatch):
    from qcs.core.model import CircuitModel
    from qcs.core.sim.worker import WorkerProcess

    launched = []
    original = WorkerProcess.start

    def track(worker):
        original(worker)
        launched.append(worker._proc)

    monkeypatch.setattr(WorkerProcess, "start", track)
    gui.window.docking.show_panel("physics.model")
    panel = gui.window.docking.docks["physics.model"].widget()
    panel.qubits.setValue(10)
    panel.samples.setValue(101)
    panel.levels.setValue(8)
    before = gui.ctx.document.model.snapshot()
    panel.buttons["scan"].click()
    qtbot.waitUntil(lambda: bool(launched) and launched[0].is_alive(), timeout=15000)
    previous = panel._job.version
    panel.buttons["cancel"].click()
    # 模擬工作行程剛好把舊結果送進 GUI 的事件佇列。
    panel._on_result("circuit", previous, CircuitModel(num_qubits=8).snapshot())
    qtbot.waitUntil(lambda: panel._job is None, timeout=15000)
    assert not launched[0].is_alive()
    assert panel.status.text() == gui.ctx.tr("physics.cancelled") and not panel._rows
    assert gui.ctx.document.model.snapshot() == before
    panel.qubits.setValue(2)
    panel.buttons["ground"].click()
    qtbot.waitUntil(lambda: panel._job is None, timeout=30000)
    assert len(launched) == 2 and not launched[-1].is_alive()
    assert "-2.236067" in panel.status.text()


def test_model_inputs_do_not_allow_hidden_or_outdated_actions(gui, qtbot):
    gui.window.docking.show_panel("physics.model")
    panel = gui.window.docking.docks["physics.model"].widget()
    assert not panel.buttons["circuit"].isEnabled()
    panel.kind.setCurrentIndex(panel.kind.findData("custom"))
    assert not panel.buttons["scan"].isEnabled()
    assert panel.j.isHidden() and not panel.expr.isHidden()
    panel.initial.setText("1234")
    panel.buttons["entropy"].click()
    assert panel._job is None and panel.status.text() == gui.ctx.tr("physics.initial_error")
    panel.subsystem.setText("1,1")
    panel.buttons["entropy"].click()
    assert panel._job is None and panel.status.text() == gui.ctx.tr("physics.subsystem_error")
    panel.kind.setCurrentIndex(panel.kind.findData("longitudinal"))
    assert panel.h.value() == pytest.approx(0.7)
    assert not panel.g.isHidden() and panel.expr.isHidden()
