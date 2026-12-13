"""實驗面板只在執行時顯示進度條；停止後仍保留有內容的狀態訊息。"""

from __future__ import annotations

import pytest

from qcs.gui.panels.experiment_card import ExperimentCard

pytestmark = pytest.mark.gui


def test_experiment_progress_follows_the_run_not_the_percentage(themed, qtbot) -> None:
    ctx, _theme = themed
    ctx.settings.set("sim.noise_enabled", True)
    card = ExperimentCard(ctx)
    qtbot.addWidget(card)
    card.advanced.setChecked(True)
    card.show()
    assert card.noise_hint.isVisible()
    assert not card.progress.isVisible()
    assert not card.stage.isVisible()

    results = ctx.results
    results.set_running(True)
    assert card.progress.isVisible() and card.progress.value() == 0
    assert card.stage.isVisible() and card.stage.text() == ctx.tr("experiment.running")
    results.set_progress(0.625, "ideal.Z")
    assert card.progress.value() == 625
    assert card.stage.text() == ctx.tr("stage.ideal", basis="Z")

    results.set_running(False)
    assert not card.progress.isVisible()
    assert not card.stage.isVisible()
    results.set_message("status.result_discarded")
    assert not card.progress.isVisible()
    assert card.stage.isVisible() and card.stage.text() == ctx.tr("status.result_discarded")
    results.set_message(None)
    assert not card.stage.isVisible()
