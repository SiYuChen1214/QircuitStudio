"""模型面板階段 10（原階段 12）MPS 介面、邊界防護、提示與 CSV 匯出測試。"""

from __future__ import annotations

import csv
import json

import pytest
from PySide6.QtWidgets import QFileDialog

from qcs.app.physics_model import model_of
from qcs.app.project import new_project, open_project_from, save_project_to
from qcs.app.recovery import RecoveryStore, restore_into
from qcs.gui.panels.model_panel import ModelPanel
from qcs.gui.panels.vqe import VqeJob, VqePanel

pytestmark = pytest.mark.gui


def test_mps_model_survives_save_reopen_recovery_and_return_to_v8(themed, qtbot, tmp_path):
    ctx = themed.ctx
    panel = ModelPanel(ctx)
    qtbot.addWidget(panel)
    panel.qubits.setValue(5)
    original = save_project_to(ctx, tmp_path / "original")
    old_bytes = original.read_bytes()
    panel.method.setCurrentIndex(panel.method.findData("mps"))
    panel.qubits.setValue(100)
    assert ctx.document.dirty
    panel.h.setValue(0.71)
    panel.periodic.setChecked(True)
    spec = model_of(ctx).spec
    assert spec.qubits == 100 and spec.h == 0.71 and spec.periodic
    assert "9" in panel.mps_notice.text()
    recovery = RecoveryStore(tmp_path / "backup")
    recovery.write(ctx)
    new_project(ctx)
    restore_into(ctx, recovery.read())
    assert model_of(ctx).spec == spec and ctx.document.dirty
    saved = save_project_to(ctx, tmp_path / "large")
    assert json.loads(saved.read_text(encoding="utf-8"))["format_version"] == 9
    new_project(ctx)
    panel.method.setCurrentIndex(panel.method.findData("exact"))
    open_project_from(ctx, saved)
    assert model_of(ctx).spec == spec and not ctx.document.dirty
    assert panel.qubits.value() == 100 and panel.h.value() == 0.71
    assert panel.method.currentData() == "mps" and panel.buttons["entropy"].isEnabled()
    assert not panel.buttons["ground"].isEnabled()
    panel.qubits.setValue(16)
    assert "9" not in panel.mps_notice.text()
    small = save_project_to(ctx, tmp_path / "small")
    assert json.loads(small.read_text(encoding="utf-8"))["format_version"] == 8
    assert original.read_bytes() == old_bytes


def test_growing_model_cancels_old_vqe_and_explains_the_limit(themed, qtbot, monkeypatch):
    ctx = themed.ctx
    panel, vqe = ModelPanel(ctx), VqePanel(ctx)
    qtbot.addWidget(panel)
    qtbot.addWidget(vqe)
    panel.qubits.setValue(5)
    vqe.project.setChecked(True)
    monkeypatch.setattr(VqeJob, "start", lambda _job: None)
    vqe._start()
    job = vqe.job
    try:
        assert job.request.project_spec.qubits == 5
        panel.qubits.setValue(100)
        assert job.cancelled.is_set()
        job.succeeded.emit(object())
        assert vqe.result is None
    finally:
        job.finished.emit()
    assert not vqe.project.isEnabled() and not vqe.project.isChecked()
    assert "100" in vqe.project.toolTip() and "18" in vqe.project.toolTip()
    assert vqe.note.text() == vqe.project.toolTip()
    panel.qubits.setValue(18)
    assert vqe.project.isEnabled()
    assert vqe.note.text() == ctx.tr("vqe.note")
    vqe.project.setChecked(True)
    vqe._start()
    try:
        assert vqe.job.request.project_spec.qubits == 18
    finally:
        vqe.job.finished.emit()


def test_model_panel_mps_rows_and_guards(themed, qtbot):
    ctx, _ = themed
    panel = ModelPanel(ctx)
    qtbot.addWidget(panel)
    panel.show()

    # 預設為精確模式：MPS 參數列與限制提示隱藏，子系統列顯示
    assert panel.mps_chi.isHidden()
    assert panel.mps_truncation.isHidden()
    assert panel.mps_notice.isHidden()
    assert not panel.subsystem.isHidden()
    assert panel.mps_notice.property("qcsRole") == "muted"

    # 切換到 MPS 模式：顯示 MPS 參數列與誠實限制提示，停用基態／能階掃描／轉成電路
    panel.method.setCurrentIndex(panel.method.findData("mps"))
    assert not panel.mps_chi.isHidden()
    assert not panel.mps_truncation.isHidden()
    assert not panel.mps_notice.isHidden()
    assert panel.subsystem.isHidden()
    assert not panel.buttons["ground"].isEnabled()
    assert not panel.buttons["scan"].isEnabled()
    assert not panel.buttons["circuit"].isEnabled()
    assert panel.buttons["entropy"].isEnabled()
    assert panel.buttons["entropy"].text() == ctx.tr("physics.action.mps")
    assert panel.buttons["ground"].toolTip() == ctx.tr("physics.mps.disabled.ground")
    assert panel.buttons["circuit"].toolTip() == ctx.tr("physics.mps.disabled.circuit")

    # 設為 n = 100 大系統：MPS 演化仍可執行，其他按鈕保持停用
    panel.qubits.setValue(100)
    assert panel.buttons["entropy"].isEnabled()
    assert not panel.buttons["ground"].isEnabled()
    assert not panel.buttons["circuit"].isEnabled()

    # 切回非 MPS 且 n = 35（超過畫布 30 上限）：停用全部非 MPS 按鈕並顯示上限提示
    panel.qubits.setValue(35)
    panel.method.setCurrentIndex(panel.method.findData("suzuki"))
    assert not panel.buttons["ground"].isEnabled()
    assert not panel.buttons["scan"].isEnabled()
    assert not panel.buttons["circuit"].isEnabled()
    assert not panel.buttons["entropy"].isEnabled()
    assert "30" in panel.buttons["circuit"].toolTip()
    assert not panel.mps_notice.isHidden()


def test_model_panel_runs_mps_and_exports_limitations(gui, qtbot, tmp_path):
    gui.window.docking.show_panel("physics.model")
    panel = gui.window.docking.docks["physics.model"].widget()
    panel.qubits.setValue(4)
    panel.method.setCurrentIndex(panel.method.findData("mps"))
    panel.samples.setValue(3)
    panel.steps.setValue(2)
    panel.mps_chi.setValue(16)
    panel.initial.setText("1000")
    panel.h.setValue(0.375)
    panel.stop.setValue(0.4)

    panel.buttons["entropy"].click()
    qtbot.waitUntil(lambda: panel._job is None, timeout=30000)

    status = panel.status.text()
    assert "MPS" in status
    assert "16" in status
    assert panel.buttons["export"].isEnabled()

    out = tmp_path / "mps_out.csv"
    panel.export(out)
    text = out.read_text(encoding="utf-8")
    assert "# backend=aer_mps" in text
    assert "chi=16" in text
    assert "# limitation:" in text
    with out.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.reader(stream))
    assert {"steps=2", "trotter_order=2", "initial_q0_first=1000"} <= set(rows[0])
    assert {"kind=transverse", "h=0.375", "periodic=false"} <= set(rows[1])
    assert not any(s.startswith(("expression=", "g=")) for s in rows[1])
    assert float(rows[-3][1]) == pytest.approx(0.5)


def test_mps_export_keeps_custom_expression_and_default_initial_state(themed, qtbot, tmp_path):
    from qcs.core.physics.hamiltonian import HamiltonianSpec
    from qcs.core.physics.mps import evolve_mps

    panel = ModelPanel(themed.ctx)
    qtbot.addWidget(panel)
    spec = HamiltonianSpec("custom", 2, expression="-Z_0 + 0.5*X_1")
    model_of(themed.ctx).set(spec)
    panel.method.setCurrentIndex(panel.method.findData("mps"))
    result = evolve_mps(spec, [0.0, 0.1], steps=3)
    panel._on_result("mps", panel._version, result)
    panel._finished()
    panel._redraw()
    path = tmp_path / "custom.csv"
    panel.export(path)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header, model, *_ = csv.reader(stream)
    assert {"steps=3", "initial_q0_first=00"} <= set(header)
    assert model == ["# model", "kind=custom", f"expression={spec.expression}"]


@pytest.mark.parametrize("replace_result", [False, True])
def test_model_change_in_save_dialog_does_not_truncate_existing_csv(
    themed, qtbot, tmp_path, monkeypatch, replace_result
):
    import numpy as np

    panel = ModelPanel(themed.ctx)
    qtbot.addWidget(panel)
    panel._on_result("entropy", panel._version, (np.array([0.0]), np.array([[0.0]])))
    panel._finished()
    assert panel.buttons["export"].isEnabled()
    out = tmp_path / "kept.csv"
    out.write_bytes(b"previous result")

    def choose_path(*_):
        panel.qubits.setValue(panel.qubits.value() + 1)
        if replace_result:
            panel._on_result("entropy", panel._version, (np.array([0.0]), np.array([[1.0]])))
            panel._finished()
        return str(out), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose_path)
    panel.export()
    assert panel.buttons["export"].isEnabled() == replace_result
    assert out.read_bytes() == b"previous result"
    assert panel.status.text() == themed.ctx.tr("physics.export_changed")
