"""模型面板階段 10（原階段 12）MPS 介面、邊界防護、提示與 CSV 匯出測試。"""

from __future__ import annotations

import pytest

from qcs.gui.panels.model_panel import ModelPanel

pytestmark = pytest.mark.gui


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


def test_the_panel_says_that_a_large_model_is_not_saved(themed, qtbot):
    """專案檔最多存 16 個位元。不說的話，存檔再打開才會發現模型不見了。"""
    ctx, _theme = themed
    panel = ModelPanel(ctx)
    qtbot.addWidget(panel)
    panel.show()
    warning = ctx.tr("physics.limit.unsaved", limit=16)
    panel.qubits.setValue(17)
    assert panel.mps_notice.isVisible() and warning in panel.mps_notice.text()
    panel.qubits.setValue(16)
    panel.method.setCurrentIndex(panel.method.findData("mps"))
    assert panel.mps_notice.isVisible() and warning not in panel.mps_notice.text()


def test_model_panel_runs_mps_and_exports_limitations(gui, qtbot, tmp_path):
    gui.window.docking.show_panel("physics.model")
    panel = gui.window.docking.docks["physics.model"].widget()
    panel.qubits.setValue(4)
    panel.method.setCurrentIndex(panel.method.findData("mps"))
    panel.samples.setValue(3)
    panel.steps.setValue(2)
    panel.mps_chi.setValue(16)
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
