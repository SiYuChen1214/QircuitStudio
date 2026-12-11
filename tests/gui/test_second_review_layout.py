"""第二輪外部檢查回報、經核對確實存在的版面問題（1360×820 視窗）。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QScrollArea

pytestmark = pytest.mark.gui


def shown_window(gui):
    gui.window.resize(1360, 820)
    gui.window.show()
    QApplication.processEvents()
    QApplication.processEvents()
    return gui.window


def test_status_bar_keeps_the_gate_summary_visible(gui) -> None:
    """實測：run_label 吃掉剩餘寬度，閘統計被擠成 0 px，整段看不到。"""
    window = shown_window(gui)
    gui.ctx.run_command("template.load.bell.phi_plus")
    QApplication.processEvents()
    assert window.gates_label.text() and window.gates_label.width() > 0
    assert window.gates_label.width() >= window.gates_label.sizeHint().width() - 2
    assert window.qubits_label.width() > 0 and window.depth_label.width() > 0


def test_a_very_long_gate_summary_is_capped_not_pushing_everything_away(gui) -> None:
    window = shown_window(gui)
    window.gates_label.setText("閘：99（" + "　".join(f"G{i}×{i}" for i in range(40)) + "）")
    QApplication.processEvents()
    assert window.gates_label.width() <= 260


def test_noise_panel_fits_a_365px_wide_dock(gui) -> None:
    """實測：設定檔下拉選單的最小寬度被名稱撐到 252 px，整個面板最小寬度 400 px，右邊被切掉。
    第四份審查要求留出真正的餘裕：英文、寬鬆密度的版本見 test_noise_panel_layout.py。"""
    shown_window(gui)
    dock = gui.window.docking.docks["noise.editor"]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    panel = dock.widget()
    scroll = panel.findChild(QScrollArea)
    assert scroll.widget().minimumSizeHint().width() <= 340
    panel.profiles.addItem("一個名稱非常非常非常非常長的雜訊設定檔")
    assert scroll.widget().minimumSizeHint().width() <= 340


def test_histogram_legend_sits_above_the_axes_not_over_the_bars() -> None:
    import matplotlib

    matplotlib.use("Agg")
    from qcs.app.style.tokens import build_tokens
    from qcs.core.viz.figures import histogram_figure

    series = {
        "理想": {"00": 2048, "11": 2048},
        "含雜訊": {"00": 1900, "11": 1900, "01": 148, "10": 148},
    }
    for height in (1.5, 3.0):
        fig = histogram_figure(series, 2, build_tokens("dark"), title="Z", size=(7.0, height))
        fig.canvas.draw()
        ax = fig.axes[0]
        legend = ax.get_legend()
        assert legend is not None
        assert legend.get_window_extent().y0 >= ax.get_window_extent().y1 - 1  # 在圖的上緣之外
        assert (
            ax.get_title(loc="left") == "Z" and ax.get_title() == ""
        )  # 標題靠左，不和右邊的圖例擠在一起


def test_gate_parameter_text_stays_inside_the_tile(gui) -> None:
    """實測：參數文字（例如 -theta）凸出 40 px 的方塊。依像素寬度省略。"""
    from PySide6.QtWidgets import QGraphicsSimpleTextItem

    from qcs.app.edits import AddOperation, SetVariable
    from qcs.gui.canvas.scene import TILE

    gui.ctx.document.execute(SetVariable("theta", 1.0))
    gui.ctx.document.execute(AddOperation("rx", (0,), None, ("-theta*pi/3",)))
    QApplication.processEvents()
    view = (
        gui.window.docking.docks["circuit.canvas"]
        .widget()
        .findChild(__import__("qcs.gui.canvas.view", fromlist=["CircuitView"]).CircuitView)
    )
    texts = [i for i in view.scene().items() if isinstance(i, QGraphicsSimpleTextItem)]
    small = [t for t in texts if t.boundingRect().width() > 0 and t.text() not in ("RX", "q[0]")]
    elided = [t for t in small if "…" in t.text()]
    assert elided, "參數太長時應該被省略"
    assert all(t.boundingRect().width() <= TILE - 4 + 1 for t in elided)
