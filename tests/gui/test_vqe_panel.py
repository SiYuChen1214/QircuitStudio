"""面板透過 Windows spawn 收到 VQE 進度，並可取消。"""

import json
import multiprocessing as mp

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QBoxLayout, QFrame, QScrollArea

from qcs.app.physics_model import model_of
from qcs.core.messages import lmsg
from qcs.core.physics.hamiltonian import HamiltonianSpec, transverse_ising
from qcs.core.vqe.ansatz import MAX_VQE_QUBITS
from qcs.core.vqe.solver import VqeRequest, VqeResult, run_vqe
from qcs.gui.metrics import RESULTS_FIGURE_MIN_HEIGHT, VQE_PLOT_MIN_WIDTH
from qcs.gui.panels.vqe import VqeJob, VqePanel
from qcs.gui.widgets.column_scroll import ColumnScroll
from tests.gui.conftest import combo_text_rect, make_gui, themed_context

pytestmark = pytest.mark.gui


def test_vqe_panel_executes_background_worker_and_displays_exact_comparison(gui, qtbot):
    gui.window.docking.show_panel("results.vqe")
    panel = gui.window.docking.docks["results.vqe"].widget()
    assert isinstance(panel, VqePanel)
    panel.kind.setCurrentIndex(panel.kind.findData("hea"))
    panel.qubits.setValue(1)
    panel.depth.setValue(1)
    panel.starts.setValue(1)
    panel.operator.setText("Z")
    panel._start()
    assert panel.job is not None and panel.stop_button.isEnabled()
    qtbot.waitUntil(lambda: panel.job is None, timeout=30_000)
    assert panel.result is not None, panel.note.text()
    assert float(panel.values["energy"].text()) == pytest.approx(-1, abs=1e-8)
    assert float(panel.values["exact"].text()) == -1
    assert abs(float(panel.values["error"].text())) < 1e-8
    assert len(panel._figure.figure.axes[0].lines) == 2
    panel.depth.setValue(2)
    assert panel.result is None and panel._figure.isHidden()
    assert panel.points == [] and panel.bar.value() == 0
    assert all(label.text() == gui.ctx.tr("vqe.na") for label in panel.values.values())


def test_vqe_cancel_preserves_panel_usability(gui, qtbot):
    panel = VqePanel(gui.ctx)
    qtbot.addWidget(panel)
    panel.show()
    children = {child.pid for child in mp.active_children()}
    panel._start()
    assert panel.job is not None
    panel._cancel()
    qtbot.waitUntil(lambda: panel.job is None, timeout=30_000)
    assert panel.result is None
    assert panel.run_button.isEnabled() and not panel.stop_button.isEnabled()
    assert {child.pid for child in mp.active_children()} <= children


def test_project_change_cancels_and_ignores_queued_callbacks(themed, qtbot, monkeypatch):
    ctx, _ = themed
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    store = model_of(ctx)
    assert not panel.project.isEnabled()
    spec = HamiltonianSpec("cluster", 3, g=0.8, periodic=True)
    store.load(spec)
    panel.operator.setText("ZZ")
    panel.qubits.setValue(2)
    panel.project.setChecked(True)
    monkeypatch.setattr(VqeJob, "start", lambda self: None)
    panel._start()
    job = panel.job
    assert job.request.project_spec == spec
    job.progressed.emit(0.1, "1,-2.5")
    assert panel.points
    store.load(HamiltonianSpec(qubits=4))
    assert job.cancelled.is_set()
    assert not panel.points and not panel._plot_timer.isActive()
    job.progressed.emit(0.9, "2,-3")
    job.succeeded.emit(object())
    job.failed.emit(ValueError("stale"))
    job.stopped.emit()
    job.finished.emit()
    assert not panel.points and panel.result is None and panel.job is None
    assert panel.note.text() == ctx.tr("vqe.note")
    assert panel.run_button.isEnabled() and not panel.stop_button.isEnabled()
    store.load(None)
    assert not panel.project.isChecked()
    assert panel.operator.text() == "ZZ" and panel.qubits.value() == 2


def test_project_model_above_the_vqe_limit_is_explained(themed, qtbot):
    """專案的模型最多 256 個位元，VQE 只到 18 個。說明原因，不露出例外類別的名字。"""
    ctx, _ = themed
    model_of(ctx).set(HamiltonianSpec(qubits=40))
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    panel.project.setChecked(True)
    panel._start()
    assert panel.job.request.project_spec.qubits == 40
    qtbot.waitUntil(lambda: panel.job is None, timeout=30_000)
    assert panel.result is None
    assert panel.note.text() == ctx.tr(
        "vqe.failed", reason=lmsg("physics.error.spec", limit=MAX_VQE_QUBITS)
    )


def test_vqe_displays_resolved_difference_when_absolute_energies_round_together(
    themed, qtbot, monkeypatch
):
    from qcs.core.vqe.solver import run_vqe_input

    ctx, _ = themed
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    panel.kind.setCurrentIndex(panel.kind.findData("hva"))
    panel.qubits.setValue(1)
    panel.depth.setValue(1)
    panel.starts.setValue(1)
    panel.operator.setText("1e17*I + Z")
    monkeypatch.setattr(VqeJob, "start", lambda self: None)
    panel._start()
    job = panel.job
    job.succeeded.emit(run_vqe_input(job.request))
    job.finished.emit()
    assert panel.values["energy"].text() == panel.values["exact"].text()
    assert float(panel.values["error"].text()) == 1
    percent = float(panel.values["relative"].text().removesuffix("%"))
    assert percent == pytest.approx(1e-15, abs=0, rel=1e-6)


def test_worker_failure_clears_progress_and_retry_shows_roundtrip_precision(
    themed, qtbot, monkeypatch
):
    ctx, _ = themed
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    monkeypatch.setattr(VqeJob, "start", lambda self: None)
    panel._start()
    job = panel.job
    job.progressed.emit(0.1, "1,-2.5")
    job.failed.emit(ValueError("bad input"))
    job.finished.emit()
    assert panel.job is None and not panel.points and panel.result is None
    assert "bad input" in panel.note.text() and panel.run_button.isEnabled()
    panel._start()
    result = run_vqe(VqeRequest(transverse_ising(4), starts=1, evaluations_per_start=2))
    panel.job.succeeded.emit(result)
    panel.job.finished.emit()
    assert float(panel.values["energy"].text()) == result.energy
    assert float(panel.values["exact"].text()) == result.exact_energy
    assert float(panel.values["error"].text()) == result.energy - result.exact_energy


def test_progress_and_exact_lines_follow_data_colors_not_ui_colors(themed, qtbot):
    from matplotlib.colors import to_hex

    from qcs.core.vqe.solver import VqeResult
    from qcs.gui.theme.engine import tokens_from_settings

    ctx, theme = themed
    panel = VqePanel(ctx)
    qtbot.addWidget(panel)
    panel.points = [(1, -1.0), (2, -1.9)]
    panel.result = VqeResult(-1.9, -2.0, 0.1, 0.05, (), (-1.0, -1.9), 2, 1)
    colors = {"chart.ideal": "#4632bb", "chart.reference": "#2d8199"}
    for accent in ("#f36410", "#a53c5f"):
        ctx.settings.set("appearance.accent", accent)
        theme.tokens = tokens_from_settings(ctx, snippet_tokens=colors)
        panel._theme_changed()
        lines = panel._figure.figure.axes[0].lines
        assert [to_hex(line.get_color()) for line in lines] == list(colors.values())


# ── 版面 ─────────────────────────────────────────────────────
def finish(panel, monkeypatch) -> None:
    """不開背景程序，直接交出結果。數字和實際算出來的一樣長。"""
    monkeypatch.setattr(VqeJob, "start", lambda self: None)
    panel._start()
    job = panel.job
    history = (-1.0, -2.1, -2.2360679774997898)
    job.succeeded.emit(
        VqeResult(
            history[-1],
            -2.23606797749979,
            1.3322676295501878e-15,
            5.95808e-16,
            (),
            history,
            3,
            1,
            energy_difference=-1.3322676295501878e-15,
        )
    )
    job.finished.emit()
    QApplication.processEvents()


def top_of(panel, widget) -> int:
    return widget.mapTo(panel, QPoint(0, 0)).y()


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_energy_plot_is_in_view_in_the_small_window(
    qapp, qtbot, paths, monkeypatch, language
) -> None:
    """設定、數值、圖以前由上往下排，1280×720 時算完了，圖整張在畫面外。"""
    paths.data.mkdir(parents=True, exist_ok=True)
    values = {"ui.language": language}
    paths.settings_file.write_text(json.dumps({"format_version": 1, "values": values}), "utf-8")
    gui = make_gui(qapp, qtbot, paths)
    gui.window.resize(1280, 720)
    QApplication.processEvents()
    assert gui.ctx.run_command("view.show_panel.results.vqe")
    panel = gui.window.docking.docks["results.vqe"].widget()
    qtbot.wait(30)
    assert top_of(panel, panel.note) == top_of(panel, panel._setup)
    assert panel.note.alignment() & Qt.AlignmentFlag.AlignTop
    assert panel.kind.toolTip() == panel.kind.currentText()  # 名稱比選單寬時，提示寫全名
    finish(panel, monkeypatch)
    qtbot.wait(30)
    for widget in (panel._figure, panel.run_button, *panel.values.values()):
        assert widget.visibleRegion().boundingRect() == widget.rect()
    ax = panel._figure.figure.axes[0]
    assert not ax.bbox.overlaps(ax.get_legend().get_window_extent())  # 圖例不蓋住曲線
    assert panel._figure.height() >= RESULTS_FIGURE_MIN_HEIGHT


@pytest.mark.parametrize("font_size", [14, 20])
def test_a_narrow_panel_stacks_the_plot_below_the_options(
    themed, qtbot, monkeypatch, font_size
) -> None:
    themed.ctx.settings.set("appearance.font_size", font_size)
    panel = VqePanel(themed.ctx)
    qtbot.addWidget(panel)
    panel.show()
    finish(panel, monkeypatch)
    widths = []
    monkeypatch.setattr(panel._figure.canvas, "draw", lambda: widths.append(panel._figure.width()))
    options = panel.findChild(QScrollArea, "VqeOptions")
    for width, stacked in ((700, False), (320, True), (700, False)):
        panel.resize(width, 620)
        QApplication.processEvents()
        assert (top_of(panel, panel._figure) > top_of(panel, panel.run_button)) is stacked
        assert panel._figure.height() >= RESULTS_FIGURE_MIN_HEIGHT
        assert options.height() > 4 * panel.qubits.height()  # 設定不能只剩一列
    assert min(widths) >= VQE_PLOT_MIN_WIDTH  # 換排法的途中不能先畫一張擠扁的，會閃一下


@pytest.mark.parametrize("name", ["results.vqe", "physics.model"])
def test_the_scrolling_options_have_no_square_frame(gui, name) -> None:
    """面板已經有圓角外框，裡面再套一個方角的框很突兀，其他面板都沒有。"""
    panel = gui.window.docking.docks[name].widget()
    areas = [a for a in panel.findChildren(QScrollArea) if a.widget() is not None]
    assert areas and all(a.frameShape() == QFrame.Shape.NoFrame for a in areas)


# 面板還沒顯示、沒套樣式時，字型是系統的。另外指定字級，系統字型剛好一樣寬的電腦也測得出來。
@pytest.mark.parametrize("style", ["", "font-size: 40px"])
def test_the_width_kept_for_a_number_is_what_the_longest_one_needs(themed, qtbot, style) -> None:
    """標籤要的寬度是無條件進位的，預留時四捨五入就可能少一個像素。"""
    panel = VqePanel(themed.ctx)
    qtbot.addWidget(panel)
    value = panel.values["error"]
    value.setStyleSheet(style)
    kept = value.sizeHint().width()
    value.setText("-1.3322676295501878e-15")
    assert value.sizeHint().width() == kept


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_options_keep_their_width_when_the_numbers_arrive(
    qapp, qtbot, paths, monkeypatch, language
) -> None:
    """數值從「—」變成十幾位數字：旁邊的欄位不能跟著左右跳。最長的是捨入誤差那麼小的能量差。"""
    with themed_context(qapp, paths, **{"ui.language": language}) as themed:
        panel = VqePanel(themed.ctx)
        qtbot.addWidget(panel)
        panel.resize(553, 300)  # 1280×720 剛打開時的寬度
        panel.show()
        QApplication.processEvents()
        before = panel.run_button.width()
        finish(panel, monkeypatch)
        assert panel.run_button.width() == before
        value = panel.values["error"]
        assert value.width() >= value.fontMetrics().horizontalAdvance(value.text())  # 沒有被切掉
        assert top_of(panel, panel._figure) < top_of(panel, panel.run_button)  # 圖還是在右邊


@pytest.mark.usefixtures("layout_font")
def test_the_ansatz_names_fit_beside_the_plot(themed, qtbot) -> None:
    """1280×720 左右兩欄時，中文的名稱要整個看得到；以前 Windows 上最後的「）」被切掉。"""
    panel = VqePanel(themed.ctx)
    qtbot.addWidget(panel)
    panel.resize(553, 300)
    panel.show()
    QApplication.processEvents()
    assert panel._columns.direction() == QBoxLayout.Direction.LeftToRight
    metrics, room = panel.kind.fontMetrics(), combo_text_rect(panel.kind).width()
    for index in range(panel.kind.count()):
        assert metrics.horizontalAdvance(panel.kind.itemText(index)) <= room


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_options_are_not_cut_off_when_the_font_grows(qapp, qtbot, paths, language) -> None:
    """面板開著時換字級，大小沒變也要重新分左右兩欄；字變大後放不下兩欄就改成上下排。"""
    with themed_context(qapp, paths, **{"ui.language": language}) as themed:
        panel = VqePanel(themed.ctx)
        qtbot.addWidget(panel)
        panel.resize(900, 400)
        panel.show()
        QApplication.processEvents()
        (options,) = panel.findChildren(ColumnScroll)
        before = options.width()
        for font_size in (20, 14):
            themed.ctx.settings.set("appearance.font_size", font_size)
            QApplication.processEvents()
            assert options.widget().width() <= options.viewport().width(), font_size
        assert options.width() == before
        panel.resize(553, 300)
        themed.ctx.settings.set("appearance.font_size", 20)
        QApplication.processEvents()
        assert panel._columns.direction() == QBoxLayout.Direction.TopToBottom


def test_the_thin_progress_bar_shows_no_clipped_text(themed, qtbot) -> None:
    """進度條只有幾像素高，Qt 預設寫的「100%」只露出一點上緣，看起來像髒點。"""
    panel = VqePanel(themed.ctx)
    qtbot.addWidget(panel)
    assert not panel.bar.isTextVisible()
