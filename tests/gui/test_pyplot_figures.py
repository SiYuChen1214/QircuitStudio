"""Qiskit 樣式的電路圖畫完不能留下隱藏的 Qt 視窗（以前每畫一次多一個，記憶體一直漲）。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.gui.export import render_circuit_qiskit

pytestmark = pytest.mark.gui


def top_level_windows() -> int:
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()
    return sum(type(w).__module__.startswith("matplotlib") for w in QApplication.topLevelWidgets())


def test_exporting_the_qiskit_diagram_leaves_no_window(gui, tmp_path) -> None:
    import matplotlib.pyplot as plt

    gui.ctx.document.execute(AddOperation("h", (0,)))
    before = top_level_windows()
    for _ in range(3):
        render_circuit_qiskit(gui.ctx, tmp_path / "circuit.png", 100)
    assert top_level_windows() == before
    assert plt.get_fignums() == []


def test_redrawing_the_transpiled_figure_leaves_no_window(gui) -> None:
    from qiskit import QuantumCircuit

    dock = gui.window.docking.docks["results.transpile"]
    dock.toggleView(True)
    panel = dock.widget()
    circuit = QuantumCircuit(2)
    circuit.h(0)
    circuit.cx(0, 1)
    before = top_level_windows()
    for _ in range(3):
        assert not panel._mpl_pixmap(circuit).isNull()
    assert top_level_windows() == before
