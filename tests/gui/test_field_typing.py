"""在數字欄位裡用鍵盤一個字一個字打：打完的值就是使用者打的那個數字。

欄位和設定是雙向綁定：打一個字就寫進設定，設定改變又把值寫回欄位。寫回去時欄位會重排文字（千分位的
逗號、補零），游標的位置跟著跑掉，下一個字就插錯地方。
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from qcs.gui.panels.experiment_card import ExperimentCard
from qcs.gui.panels.noise_panel import NoisePanel

pytestmark = pytest.mark.gui


def type_over(spin, text: str) -> None:
    """選取欄位裡原本的內容，逐字打進新的數字，再按 Enter。"""
    spin.setFocus()
    spin.selectAll()
    for char in text:
        QTest.keyClicks(spin, char)
    QTest.keyClick(spin, Qt.Key.Key_Return)


@pytest.fixture
def card(themed, qtbot) -> ExperimentCard:
    widget = ExperimentCard(themed.ctx)
    qtbot.addWidget(widget)
    themed.ctx.settings.set("sim.noise_enabled", True)
    widget.advanced.setChecked(True)
    widget.show()
    return widget


@pytest.mark.parametrize("text", ["12345", "200000", "8192", "7"])
def test_shots_typed_digit_by_digit(card, text) -> None:
    type_over(card.shots, text)
    assert card.ctx.settings.get("sim.shots") == int(text)


@pytest.mark.parametrize("key", ["p1", "p2", "readout"])
@pytest.mark.parametrize("text", ["0.015", "0.0125", "0.3"])
def test_noise_strength_typed_digit_by_digit(card, key, text) -> None:
    type_over(card.noise_spins[key], text)
    assert card.ctx.settings.get(f"sim.{key}") == pytest.approx(float(text))


@pytest.mark.parametrize("text", ["0.015", "0.0125", "0.3"])
def test_noise_panel_quick_values_typed_digit_by_digit(themed, qtbot, text) -> None:
    panel = NoisePanel(themed.ctx)
    qtbot.addWidget(panel)
    panel.show()
    type_over(panel.quick_spins["p2"], text)
    assert themed.ctx.settings.get("sim.p2") == pytest.approx(float(text))
