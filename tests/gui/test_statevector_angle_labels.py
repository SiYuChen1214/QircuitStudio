"""狀態向量圖：長條上方同時標出相位角度（顏色不再是唯一的線索）。"""

from __future__ import annotations

import math

import numpy as np
import pytest

from qcs.app.angles import format_phase
from qcs.core.viz import statevector_figure

pytestmark = pytest.mark.gui


def texts(fig) -> list[str]:
    return [t.get_text() for t in fig.axes[0].texts]


@pytest.fixture
def tokens(themed):
    return themed.theme.tokens


def test_each_visible_bar_gets_its_angle_and_zero_amplitudes_get_none(tokens) -> None:
    vector = np.array([1, 0, 0, np.exp(1j * math.radians(150))]) / math.sqrt(2)
    fig = statevector_figure(vector, tokens, angle_text=lambda p: format_phase(p, "deg"))
    assert texts(fig) == ["0.00°", "150.00°"]  # |01⟩、|10⟩ 振幅是 0：沒有相位，不標


def test_angle_text_follows_the_requested_unit(tokens) -> None:
    vector = np.array([1, 1j]) / math.sqrt(2)
    rad = statevector_figure(vector, tokens, angle_text=lambda p: format_phase(p, "rad"))
    deg = statevector_figure(vector, tokens, angle_text=lambda p: format_phase(p, "deg"))
    assert texts(rad) == ["0.0000π", "0.5000π"]
    assert texts(deg) == ["0.00°", "90.00°"]


def test_no_labels_when_not_asked_or_when_there_are_too_many_bars(tokens) -> None:
    vector = np.array([1, 1j]) / math.sqrt(2)
    assert texts(statevector_figure(vector, tokens)) == []  # 沒給函式：和以前一樣
    many = np.ones(32, dtype=complex) / math.sqrt(32)  # 32 根 > 16：擠在一起不標
    assert (
        texts(statevector_figure(many, tokens, angle_text=lambda p: format_phase(p, "deg"))) == []
    )


def test_there_is_headroom_above_the_tallest_bar_for_the_label(tokens) -> None:
    vector = np.array([1, 0], dtype=complex)  # 一根滿高的長條
    fig = statevector_figure(vector, tokens, angle_text=lambda p: format_phase(p, "deg"))
    assert fig.axes[0].get_ylim()[1] >= 1.2


def test_the_panel_and_the_export_label_angles_in_the_chosen_unit(gui, qtbot, tmp_path) -> None:
    from PySide6.QtWidgets import QApplication

    from qcs.app.edits import AddOperation
    from qcs.gui.export import ExportOptions, export_figures

    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("z", (0,)))  # |10⟩（最左邊是 q0）的相位 π
    dock = gui.window.docking.docks["results.statevector"]
    dock.toggleView(True)
    dock.raise_()
    sv = dock.widget()
    qtbot.waitUntil(lambda: gui.ctx.results.statevector is not None, timeout=30000)
    gui.ctx.settings.set("edit.angle_unit", "deg")
    sv.refresh()
    QApplication.processEvents()
    assert "180.00°" in texts(sv.figure.figure)
    gui.ctx.settings.set("edit.angle_unit", "rad")
    sv.refresh()
    assert "1.0000π" in texts(sv.figure.figure)
    # 匯出：statevector 這張不需要執行結果（精確態）
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision, timeout=30000
    )
    out = tmp_path / "out"
    out.mkdir()
    written = export_figures(gui.ctx, ExportOptions(("statevector",), dpi=60, folder=out))
    assert written[0].is_file()
