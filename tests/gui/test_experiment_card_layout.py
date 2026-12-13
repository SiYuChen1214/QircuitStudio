"""實驗設定在窄欄時換行；寬度恢復後回到左右兩欄。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QScrollArea

from qcs.gui.panels.experiment_card import ExperimentCard

pytestmark = pytest.mark.gui


@pytest.mark.parametrize(
    "language,size,width",
    [("zh_TW", 14, 256), ("zh_TW", 20, 256), ("zh_TW", 20, 365), ("en", 14, 365), ("en", 20, 365)],
)
def test_experiment_fields_and_messages_fit_after_resizing(
    themed, qtbot, language, size, width
) -> None:
    ctx, _theme = themed
    ctx.catalog.load(language)
    ctx.settings.set("appearance.motion", "off")
    ctx.settings.set("appearance.theme", "clay-light")
    ctx.settings.set("appearance.font_size", size)
    ctx.settings.set("appearance.density", "comfortable" if size == 20 else "standard")
    ctx.settings.set("sim.noise_enabled", True)
    card = ExperimentCard(ctx)
    qtbot.addWidget(card)
    card.advanced.setChecked(True)
    card.show()
    area = card.findChild(QScrollArea, "ExperimentScroll")
    fields = (
        card.basis,
        card.both,
        card.shots,
        card.seed,
        card.random_seed,
        card.noise,
        card.advanced,
        *card.noise_spins.values(),
    )
    for panel_width in (width, 780, width):
        card.resize(panel_width, 240)
        QApplication.processEvents()
        assert area.horizontalScrollBar().maximum() == 0
        assert area.verticalScrollBar().maximum() > 0
        for field in fields:
            assert field.isVisible() and field.width() >= field.minimumSizeHint().width()
            assert 0 <= field.x() <= field.geometry().right() < area.viewport().width()
        assert card.noise.width() >= card.noise.sizeHint().width()
        assert card.noise_hint.height() >= card.noise_hint.heightForWidth(card.noise_hint.width())
        if panel_width == 780:
            assert card.seed.x() > card._form.labelForField(card.seed).geometry().right()

    ctx.results.set_running(True)
    QApplication.processEvents()
    ctx.results.set_running(False)
    ctx.results.set_message("status.result_discarded")
    QApplication.processEvents()
    assert area.horizontalScrollBar().maximum() == 0
    assert card.noise_hint.height() >= card.noise_hint.heightForWidth(card.noise_hint.width())
    assert card.stage.height() >= card.stage.heightForWidth(card.stage.width())
    area.ensureWidgetVisible(card.stage)
    assert area.verticalScrollBar().value() > 0


def test_experiment_allows_scrolling_if_a_single_control_cannot_fit(themed, qtbot) -> None:
    ctx, _theme = themed
    ctx.catalog.load("en")
    card = ExperimentCard(ctx)
    qtbot.addWidget(card)
    card.show()
    card.resize(card.random_seed.minimumSizeHint().width() - 10, 220)
    QApplication.processEvents()
    area = card.findChild(QScrollArea, "ExperimentScroll")
    assert area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    bar = area.horizontalScrollBar()
    assert bar.maximum() > 0
    bar.setValue(bar.maximum())
    assert card.random_seed.geometry().right() - bar.value() < area.viewport().width()
