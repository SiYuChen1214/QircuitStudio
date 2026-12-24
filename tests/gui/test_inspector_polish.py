"""逐步檢視的細節：動畫可打斷、新出現的球淡入、圓角提示框、分頁切換的位置、↺ 重設縮放。"""

from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest
from matplotlib.colors import to_hex
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QFontMetricsF, QMouseEvent
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.step_inspector import READY
from qcs.app.style.contrast import contrast_ratio
from qcs.app.style.tokens import solid_color
from qcs.gui.metrics import (
    INSPECTOR_CURVE_MIN_HEIGHT,
    INSPECTOR_PAGE_MIN_HEIGHT,
    INSPECTOR_SPHERES_MIN_HEIGHT,
)
from qcs.gui.panels.step_inspector import PAGES, StepInspectorPanel
from qcs.gui.widgets import rounded_tip
from tests.gui.conftest import themed_context
from tests.gui.test_histogram_panel import accept

pytestmark = pytest.mark.gui


def ready_panel(gui, qtbot, gates=(("h", (0,)), ("cx", (0, 1)))):
    for gate, qs in gates:
        gui.ctx.document.execute(AddOperation(gate, qs))
    dock = gui.window.docking.docks["results.steps"]
    dock.toggleView(True)
    dock.raise_()
    panel = dock.widget()
    insp = panel.insp
    qtbot.waitUntil(
        lambda: insp.status == READY and insp.timeline.revision == gui.ctx.document.revision,
        timeout=60000,
    )
    QApplication.processEvents()
    return panel


# ── 動畫 ───────────────────────────────────────────────
def test_new_sphere_fades_in_instead_of_popping(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "on")
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(0)
    QApplication.processEvents()
    assert len(panel._springs) == 1  # 初始態：只有一顆球
    panel.insp.set_step(1)  # 出現「前」「後」兩顆
    assert len(panel._springs) == 2
    entering = panel._springs[0]
    assert entering.fade < 0.5 and np.linalg.norm(entering.vector) < 0.5  # 從無到有，不是直接出現
    sphere0 = panel.figure.figure._qcs_bloch[0]
    assert getattr(sphere0.ax, "_qcs_fade", 1.0) < 0.5
    qtbot.waitUntil(lambda: all(s.settled for s in panel._springs), timeout=5000)
    assert getattr(sphere0.ax, "_qcs_fade", 1.0) == pytest.approx(1.0)


def test_stepping_while_the_panel_has_no_height_still_shows_both_spheres(gui, qtbot) -> None:
    """排版面的途中，圖的高度會短暫是 0。這時按下一步，兩顆球的起點會算成無限大，
    之後每一格都是無效的數值，球就不見了。"""
    gui.ctx.settings.set("appearance.motion", "on")
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(0)
    single = panel.figure.figure
    size = single.get_size_inches()
    single.set_size_inches(size[0], 0.0)
    panel._relayout_spheres(single)
    panel.insp.set_step(1)
    pair = panel.figure.figure
    pair.set_size_inches(*size)
    panel._relayout_spheres(pair)
    qtbot.waitUntil(lambda: pair._qcs_split_from is None, timeout=5000)
    for sphere in pair._qcs_bloch:
        x, y, w, h = sphere.ax.get_position(original=True).bounds
        assert 0 <= x < x + w <= 1.001 and 0 <= y < y + h <= 1.001


def test_stepping_again_mid_animation_continues_from_where_the_arrow_is(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "on")
    panel = ready_panel(gui, qtbot)
    insp = panel.insp
    insp.set_step(0)
    QApplication.processEvents()
    insp.set_step(1)
    qtbot.wait(120)  # 動畫跑到一半
    mid = np.array(panel._springs[1].vector)
    assert not panel._springs[1].settled
    insp.set_step(2)  # 打斷
    assert np.array(panel._springs[1].vector) == pytest.approx(mid, abs=1e-9)  # 位置沒跳回起點
    qtbot.waitUntil(lambda: all(s.settled for s in panel._springs), timeout=5000)
    want = insp.pair().right.bloch[0]
    assert panel._springs[1].vector == pytest.approx(want, abs=1e-6)
    assert not panel._spring_timer.isActive()  # 停下來之後計時器也停了


def _phase_page(gui, qtbot, mode: str = "on"):
    """H 之後連放三個 T，停在第一個 T 之後（相位 45°）。

    看 q0 = 1 那一列：它的相對相位就是布洛赫向量的方位角，每過一個 T 兩邊都轉 45°。
    （不能從 H 那一步開始：H 之前這個基底態的振幅是 0，相位沒有定義。）"""
    gui.ctx.settings.set("appearance.motion", mode)
    panel = ready_panel(gui, qtbot, [("h", (0,)), *[("t", (0,))] * 3])
    panel.page_control.set_value("phase")
    panel._page_changed("phase")
    panel.insp.set_step(2)
    panel.phase_table.selectRow(panel._phase_basis.index(1))
    qtbot.waitUntil(lambda: not panel._spring_timer.isActive(), timeout=5000)
    assert panel.dial.shown_after() == pytest.approx(math.radians(45))
    return panel


def test_the_phase_needle_turns_in_step_with_the_bloch_arrow(gui, qtbot) -> None:
    """同一個變化畫在兩個地方：要同時起步、同時到位，每一格都對得起來。"""
    panel = _phase_page(gui, qtbot)
    panel.insp.set_step(3)
    seen = []
    for _ in range(6):
        qtbot.wait(30)
        x, y, _z = panel._springs[1].vector
        arrow, needle = math.degrees(math.atan2(y, x)), math.degrees(panel.dial.shown_after())
        assert needle == pytest.approx(arrow, abs=0.05)
        seen.append(needle)
    assert any(48 < angle < 87 for angle in seen)  # 真的有看到轉到一半的樣子
    qtbot.waitUntil(lambda: not panel._spring_timer.isActive(), timeout=5000)
    assert panel.dial.shown_after() == pytest.approx(math.radians(90))


def test_stepping_again_carries_on_from_the_needles_angle(gui, qtbot) -> None:
    panel = _phase_page(gui, qtbot)
    panel.insp.set_step(3)
    qtbot.wait(100)
    halfway = panel.dial.shown_after()
    assert math.radians(46) < halfway < math.radians(89)
    panel.insp.set_step(4)  # 還沒轉完就按下一步：從現在的角度接著轉，不跳到 90° 再出發
    assert panel.dial.shown_after() == pytest.approx(halfway, abs=1e-9)
    qtbot.waitUntil(lambda: not panel._spring_timer.isActive(), timeout=5000)
    assert panel.dial.shown_after() == pytest.approx(math.radians(135))


def test_the_needle_waits_at_the_end_when_the_panel_is_hidden(gui, qtbot) -> None:
    panel = _phase_page(gui, qtbot)
    panel.insp.set_step(3)
    gui.window.docking.docks["results.steps"].toggleView(False)
    assert not panel._spring_timer.isActive()
    assert panel.dial.shown_after() == pytest.approx(math.radians(90))


def test_the_phase_needle_jumps_when_motion_is_off(gui, qtbot) -> None:
    panel = _phase_page(gui, qtbot, "off")
    panel.insp.set_step(3)
    assert panel.dial.shown_after() == pytest.approx(math.radians(90))
    assert not panel._spring_timer.isActive()


def test_no_animation_when_motion_is_off(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "off")
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(0)
    QApplication.processEvents()
    panel.insp.set_step(1)
    assert all(s.settled for s in panel._springs) and not panel._spring_timer.isActive()
    assert panel._springs[0].fade == 1.0


# ── 版面 ───────────────────────────────────────────────
def test_page_switcher_sits_above_the_table_so_it_cannot_be_clipped(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    assert panel.page_control.parentWidget() is not None
    # 在右欄的內容裡，不在擠滿控制項的那一列
    assert panel.page_control.geometry().top() >= panel.status_label.geometry().bottom() - 1 or (
        panel.page_control.mapTo(panel, panel.page_control.rect().topLeft()).y()
        > panel.mode_control.mapTo(panel, panel.mode_control.rect().topLeft()).y()
    )
    labels = [
        b.text()
        for b in panel.page_control.findChildren(type(panel.page_control._buttons["phase"]))
    ]
    assert "相位" in labels and panel.page_control._buttons["phase"].isEnabled()


def test_metric_name_column_fits_its_text(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(2)
    panel.page_control.set_value("metrics")
    panel._page_changed("metrics")
    QApplication.processEvents()
    table = panel.metrics
    longest = max(
        table.fontMetrics().horizontalAdvance(table.item(r, 0).text())
        for r in range(table.rowCount())
    )
    assert table.columnWidth(0) >= longest  # 指標名稱不會被省略號截斷


def test_the_bloch_vector_takes_one_row_per_component(gui, qtbot) -> None:
    """寫成 (x, y, z) 一長串會把欄位撐到「作用後」「變化」都在畫面外。"""
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(1)  # H：|0⟩ 的 (0, 0, 1) 變成 |+⟩ 的 (1, 0, 0)
    panel._render_page("metrics")
    table = panel.metrics
    rows = [[table.item(r, c).text() for c in range(4)] for r in range(3)]
    assert [name for name, *_ in rows] == [f"布洛赫向量 {axis}（q[0]）" for axis in "xyz"]
    assert [numbers for _, *numbers in rows] == [
        ["0.0000", "1.0000", "1.0000"],
        ["0.0000", "0.0000", "0.0000"],
        ["1.0000", "0.0000", "-1.0000"],
    ]


# 1280×720 的視窗、預設工作區裡，結果區可以用的寬度：依字型是 550～595 px
DOCKED_WIDTH = 550


def test_the_panel_is_not_wider_than_its_area_in_a_small_window(gui, qtbot) -> None:
    """比停靠區寬的部分要左右捲動才看得到，而捲軸是隱藏的：「變化」欄與「最佳化」分頁就像不存在。"""
    gui.window.resize(1280, 720)
    panel = ready_panel(gui, qtbot)
    QApplication.processEvents()
    assert panel.parentWidget().width() >= DOCKED_WIDTH
    assert panel.width() <= panel.parentWidget().width()


def show_page(panel, page: str) -> None:
    panel.page_control.set_value(page)
    panel._page_changed(page)
    for _ in range(4):
        QApplication.processEvents()


def bottom_in(panel, widget) -> int:
    return widget.mapTo(panel, widget.rect().bottomLeft()).y() + 1


@pytest.mark.parametrize(
    ("window", "ratio"),
    [((1280, 720), "balanced"), ((1280, 720), "results"), ((1280, 1100), "results")],
)
def test_both_spheres_stay_in_sight_on_every_page(gui, qtbot, window, ratio) -> None:
    """球只看結果區看得到多高。跟著右邊那一頁的長短走，切到「糾纏」時球會突然變大往下跳；
    固定留一個高度，結果區矮的時候「作用後」那顆球就在畫面外。"""
    gui.window.resize(*window)
    panel = ready_panel(gui, qtbot)
    docking = gui.window.docking
    docking.set_canvas_ratio(docking.CANVAS_RATIOS[ratio])
    seen = {}
    for page in PAGES:
        show_page(panel, page)
        seen[page] = (panel.figure.geometry(), panel.page_control.geometry())
    assert all(geometry == seen["metrics"] for geometry in seen.values()), seen
    area = panel.parentWidget().height()
    top = bottom_in(panel, panel.figure) - panel.figure.height()
    assert top + panel.figure.height() <= max(area, top + INSPECTOR_SPHERES_MIN_HEIGHT)
    if window[1] > 1000:  # 地方夠的時候，球用滿看得到的高度，「回到原本視角」也看得到
        assert 0 <= area - bottom_in(panel, panel.reset_view_button) <= 12


def show_curve(panel, qtbot) -> None:
    show_page(panel, "entangle")
    qtbot.waitUntil(
        lambda: panel.insp.curve_ready() and panel.curve_view.isVisible(), timeout=60000
    )
    qtbot.wait(30)


@pytest.mark.parametrize("window", [(1280, 720), (1280, 1100)])
def test_the_curve_and_the_tables_end_inside_the_visible_part(gui, qtbot, window) -> None:
    """糾纏曲線被「檢查」頁撐到五百多像素高，橫軸在畫面外；表格和機率圖跟左邊「球＋↺」一樣高，
    最後幾列、橫軸的標籤也是。"""
    gui.window.resize(*window)
    panel = ready_panel(gui, qtbot)
    docking = gui.window.docking
    docking.set_canvas_ratio(docking.CANVAS_RATIOS["results"])
    show_curve(panel, qtbot)
    area = panel.parentWidget().height()
    assert bottom_in(panel, panel.curve_view) <= area
    pages = {"metrics": panel.metrics, "prob": panel.prob_view, "phase": panel.phase_table}
    for page, widget in pages.items():
        show_page(panel, page)
        assert bottom_in(panel, widget) <= area, page


def test_charts_keep_a_readable_height_when_there_is_little_room(gui, qtbot) -> None:
    gui.window.resize(1280, 720)
    panel = ready_panel(gui, qtbot)
    docking = gui.window.docking
    docking.set_canvas_ratio(docking.CANVAS_RATIOS["circuit"])
    show_curve(panel, qtbot)
    assert panel.curve_view.height() == INSPECTOR_CURVE_MIN_HEIGHT
    show_page(panel, "prob")
    assert panel.prob_view.height() == INSPECTOR_PAGE_MIN_HEIGHT


def probability_chart(ctx, qtbot, gates=(("x", (0,)), ("h", (1,)))):
    """停靠大小的面板，停在最後一步、打開「機率」頁。"""
    for gate, qubits in gates:
        ctx.document.execute(AddOperation(gate, qubits))
    panel = StepInspectorPanel(ctx)
    qtbot.addWidget(panel)
    panel.resize(DOCKED_WIDTH, 453)
    panel.show()
    qtbot.waitUntil(lambda: panel.insp.status == READY, timeout=60000)
    panel.insp.set_step(len(gates))
    show_page(panel, "prob")
    panel.prob_view.canvas.draw()
    return panel


def test_the_probability_chart_leaves_the_height_to_the_bars(themed, qtbot) -> None:
    """軸名稱和直式的標籤占掉一半的高度，1280×720 時橫軸就在畫面外。"""
    panel = probability_chart(themed.ctx, qtbot)
    ax = panel.prob_view.figure.axes[0]
    assert not ax.get_xlabel() and not ax.get_ylabel()
    assert {label.get_rotation() for label in ax.get_xticklabels()} == {0.0}
    assert ax.bbox.height >= panel.prob_view.canvas.height() - 62


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("pinned", [False, True], ids=["before_after", "pinned"])
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_names_on_the_probability_chart_fit_in_one_row(
    qapp, qtbot, paths, language, pinned
) -> None:
    """固定基準又有取樣結果時圖例最長：第一組的名稱原本被切掉，標題還疊在圖例上。"""
    with themed_context(qapp, paths, **{"ui.language": language}) as (ctx, _):
        panel = probability_chart(ctx, qtbot)
        accept(ctx, 2)
        if pinned:
            panel.insp.pin_base(1)
        show_page(panel, "prob")
        panel.prob_view.canvas.draw()
        ax = panel.prob_view.figure.axes[0]
        names = ax.get_legend()
        assert len(names.get_texts()) == 3
        assert names.get_window_extent().x0 >= 0
        heading = ax._left_title
        assert not heading.get_text() or (
            heading.get_window_extent().x1 < names.get_window_extent().x0
        )
        if language == "zh_TW" and not pinned:  # 最常見的情況：標題放得下就要在
            assert heading.get_text() == ctx.tr("inspect.prob.title")


def test_the_sampled_result_appears_when_a_run_finishes_and_leaves_when_it_is_outdated(
    themed, qtbot
) -> None:
    """停在最後一步按執行：「取樣結果」原本要換一步再換回來才看得到。"""
    ctx = themed.ctx
    panel = probability_chart(ctx, qtbot)

    def names() -> list[str]:
        QApplication.processEvents()
        return [t.get_text() for t in panel.prob_view.figure.axes[0].get_legend().get_texts()]

    assert names() == ["作用前", "作用後"]
    accept(ctx, 2)
    assert len(names()) == 3 and "4,096" in names()[2]
    ctx.settings.set("sim.shots", 512)  # 結果過期：不能再和目前的電路放在一起比
    assert names() == ["作用前", "作用後"]
    ctx.settings.set("sim.shots", 4096)
    assert len(names()) == 3


def test_pointing_at_a_probability_shows_every_value(themed, qtbot) -> None:
    """X 作用在 q0：內部是 01，介面上是 10。之後 H 作用在 q1，兩個結果各一半。"""
    panel = probability_chart(themed.ctx, qtbot)
    ax = panel.prob_view.figure.axes[0]
    at = SimpleNamespace(inaxes=ax, xdata=0b10, ydata=0.01)
    assert panel.prob_tip(at) == ("10", "作用前：1.0000\n作用後：0.5000")
    at.xdata = 0b11
    assert panel.prob_tip(at) == ("11", "作用前：0.0000\n作用後：0.5000")
    at.xdata, at.ydata = 0b11, 0.95  # 長條上方的空白
    assert panel.prob_tip(at) is None
    accept(themed.ctx, 2)  # 有取樣結果時也列出來
    panel._render_page("prob")
    panel.prob_view.canvas.draw()
    at = SimpleNamespace(inaxes=panel.prob_view.figure.axes[0], xdata=0b11, ydata=0.01)
    sampled = themed.ctx.results.result.bases["Z"].ideal_counts["11"] / 4096
    assert (
        panel.prob_tip(at)[1].splitlines()[2] == f"取樣結果（4,096 shots，估計值）：{sampled:.4f}"
    )


def test_a_tip_does_not_outlive_the_chart_it_describes(themed, qtbot) -> None:
    """滑鼠停在長條上時按下一步（或重新執行），提示不能留著上一張圖的數字。"""
    panel = probability_chart(themed.ctx, qtbot)
    ax = panel.prob_view.figure.axes[0]
    x, y = ax.transData.transform((0b10, 0.1)) / panel.prob_view.canvas.devicePixelRatioF()
    canvas = panel.prob_view.canvas
    qtbot.mouseMove(canvas, QPoint(round(x), round(canvas.height() - y)))
    assert rounded_tip.tip_visible() and "0.5000" in rounded_tip._tip.body_label.text()
    panel.insp.set_step(1)
    show_page(panel, "prob")
    assert not rounded_tip.tip_visible() or "0.5000" not in rounded_tip._tip.body_label.text()


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_step_and_the_status_are_both_readable_in_a_small_window(
    themed, qtbot, layout_font, language
) -> None:
    """兩段說明擠在同一行時，1280×720 只剩「第 2…」「斷點…」。"""
    ctx = themed.ctx
    ctx.catalog.load(language)
    for gate, qubits in (("h", (0,)), ("cx", (0, 1))):
        ctx.document.execute(AddOperation(gate, qubits))
    panel = StepInspectorPanel(ctx)
    qtbot.addWidget(panel)
    panel.resize(DOCKED_WIDTH, 453)
    panel.show()
    qtbot.waitUntil(lambda: panel.insp.status == READY, timeout=60000)
    panel.insp.set_step(2)
    QApplication.processEvents()
    step, status = panel.step_label, panel.status_label
    needed = step.fontMetrics().horizontalAdvance(ctx.tr("inspect.step.plain", step=2, total=2))
    assert step.width() >= needed
    spheres = panel.figure.geometry()
    # 有狀態要說明時寫在下一行，兩段都用滿寬度；控制列不變高，球不會跟著跳
    panel.insp.pin_base(1)
    QApplication.processEvents()
    assert status.isVisible() and status.full_text()
    assert status.y() >= step.geometry().bottom()
    assert status.width() == step.width() >= needed
    assert panel.figure.geometry() == spheres


def test_editing_does_not_add_and_remove_a_status_line(gui, qtbot) -> None:
    """「計算中…」每次編輯都出現一下：自己佔一行的話，文字會上下跳一次。"""
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(1)
    before = panel.step_label.geometry()
    gui.ctx.document.execute(AddOperation("x", (0,)))
    assert panel.insp.status != READY  # 正在背景計算
    panel._sync_controls()
    assert gui.ctx.tr("inspect.status.loading") in panel.step_label.full_text()
    assert not panel.status_label.isVisible() and panel.step_label.geometry() == before


def test_the_checks_page_has_room_for_its_rows_in_a_small_window(gui, qtbot) -> None:
    gui.window.resize(1280, 720)
    panel = ready_panel(gui, qtbot)
    gui.ctx.run_command("inspect.toggle_gate_breakpoint")
    show_page(panel, "checks")
    page = panel.checks_page
    for table in (page.bp_table, page.as_table):
        assert table.viewport().height() >= 3 * table.verticalHeader().defaultSectionSize()
    assert page.bp_edit.width() >= 160  # 一個條件（P(|11⟩) > 0.4）看得完整


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_before_after_and_change_all_fit_in_the_default_layout(themed, qtbot, language) -> None:
    ctx = themed.ctx
    ctx.catalog.load(language)
    for gate, qubits in (("h", (0,)), ("cx", (0, 1))):
        ctx.document.execute(AddOperation(gate, qubits))
    panel = StepInspectorPanel(ctx)
    qtbot.addWidget(panel)
    panel.resize(DOCKED_WIDTH, 453)
    panel.show()
    qtbot.waitUntil(lambda: panel.insp.status == READY, timeout=60000)
    assert panel.width() == DOCKED_WIDTH
    for step in range(3):
        panel.insp.set_step(step)
        QApplication.processEvents()
        assert panel.metrics.rowCount() > 8
        assert panel.metrics.horizontalScrollBar().maximum() == 0, step
    assert panel.figure.width() >= 90  # 兩顆球也要看得清楚


def test_numbers_have_equal_width_figures_and_are_right_aligned(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(2)
    panel._render_page("metrics")
    item = panel.metrics.item(3, 2)  # |r| 作用後
    assert item.textAlignment() & Qt.AlignmentFlag.AlignRight
    metrics = QFontMetricsF(panel.metrics.font())
    assert len({round(metrics.horizontalAdvance(digit), 2) for digit in "0123456789"}) == 1
    name = panel.metrics.item(1, 0)
    assert not name.textAlignment() & Qt.AlignmentFlag.AlignRight  # 名稱不靠右


def test_metric_columns_stay_put_while_the_signs_change(gui, qtbot) -> None:
    """逐步播放時正負號一直變：欄寬跟著內容的話，整張表每走一步就左右抖一下。"""
    panel = ready_panel(gui, qtbot)
    panel.page_control.set_value("metrics")
    panel._page_changed("metrics")
    seen = set()
    for step in (0, 1, 2):
        panel.insp.set_step(step)
        panel._render_page("metrics")
        QApplication.processEvents()
        seen.add(tuple(panel.metrics.columnViewportPosition(c) for c in range(4)))
    assert len(seen) == 1


# ── 圓角提示框 ─────────────────────────────────────────
def test_phase_numbers_are_readable_against_the_table(gui, qtbot) -> None:
    """相位色直接當文字色的話，淺色主題的青綠與深色主題的深藍幾乎看不見（對比低到 1.2）。"""
    for q in (0, 1):
        gui.ctx.document.execute(AddOperation("h", (q,)))
    gui.ctx.document.execute(AddOperation("p", (0,), None, ("pi/2",)))
    gui.ctx.document.execute(AddOperation("p", (1,), None, ("pi",)))
    panel = ready_panel(gui, qtbot)
    panel.page_control.set_value("phase")
    panel.page_control.changed.emit("phase")
    panel.insp.set_step(4)
    for theme in ("studio-light", "emerald-dark", "high-contrast-light"):
        gui.ctx.settings.set("appearance.theme", theme)
        QApplication.processEvents()
        tokens = gui.theme.tokens
        table = panel.phase_table
        colors = {table.item(r, 4).foreground().color().name() for r in range(4)}
        assert len(colors) == 4  # 四個不同的相位仍然是四種顏色
        needed = 7.0 if tokens["theme.contrast"] == "high" else 4.5
        background = solid_color(tokens, "glass.fill-strong")
        assert min(contrast_ratio(c, background) for c in colors) >= needed, theme


def test_visible_spheres_follow_a_theme_change(gui, qtbot) -> None:
    """以前要等下一步才換色：淺色換深色之後，球的標題是黑字配黑底。"""
    gui.ctx.settings.set("appearance.theme", "studio-light")
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(1)
    gui.ctx.settings.set("appearance.theme", "studio-dark")
    QApplication.processEvents()
    ink = to_hex(panel.figure.figure._qcs_bloch[0].name.get_color())
    assert contrast_ratio(ink, gui.theme.tokens["color.card"]) >= 4.5


def move_over(table, row: int, column: int):
    index = table.model().index(row, column)
    center = table.visualRect(index).center()
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(center),
        QPointF(table.viewport().mapToGlobal(center)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(table.viewport(), event)


def test_metric_rows_show_a_detailed_rounded_tip_without_window_focus(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(2)
    panel._render_page("metrics")
    table = panel.metrics
    assert table.item(0, 1).toolTip() == ""  # 不用 Qt 內建的方角提示
    move_over(table, 3, 2)  # 「|r|」那一列
    assert rounded_tip.tip_visible()
    tip = rounded_tip._tip
    assert "|r|" in tip.title_label.text()
    body = tip.body_label.text()
    assert len(body) > 80 and "球心" in body  # 寫得夠細
    assert tip.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # 半透明視窗 → 圓角
    assert tip.windowFlags() & Qt.WindowType.ToolTip
    # 離開有說明的格子就收起來
    table.viewport().mapToGlobal(table.viewport().rect().bottomRight())
    QApplication.sendEvent(table.viewport(), QEvent(QEvent.Type.Leave))
    assert not rounded_tip.tip_visible()


def test_every_metric_row_has_an_explanation(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(2)
    panel._render_page("metrics")
    for r in range(panel.metrics.rowCount()):
        for c in range(panel.metrics.columnCount()):
            title, body = panel.metrics.item(r, c).data(Qt.ItemDataRole.UserRole + 1)
            assert title and len(body) > 40, (r, c)


def test_initial_state_tip_explains_why_there_is_no_comparison(gui, qtbot) -> None:
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(0)
    panel._render_page("metrics")
    _title, body = panel.metrics.item(0, 1).data(Qt.ItemDataRole.UserRole + 1)
    assert "沒有可以比較" in body


def test_statevector_bar_and_phase_wheel_use_the_rounded_tip(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("z", (0,)))
    dock = gui.window.docking.docks["results.statevector"]
    dock.toggleView(True)
    dock.raise_()
    sv = dock.widget()
    qtbot.waitUntil(lambda: gui.ctx.results.statevector is not None, timeout=30000)
    sv.refresh()
    fig = sv.figure.figure
    # q0 做 H 然後 Z：|10⟩（最左邊是 q0）是第 3 根長條
    sv._on_bar_hover(SimpleNamespace(inaxes=fig.axes[0], xdata=2, ydata=0.3))
    assert rounded_tip.tip_visible()
    assert "|10⟩" in rounded_tip._tip.title_label.text()
    assert "機率" in rounded_tip._tip.body_label.text()
    sv._on_bar_hover(SimpleNamespace(inaxes=fig.axes[0], xdata=9, ydata=0.1))
    assert not rounded_tip.tip_visible()

    bloch = gui.window.docking.docks["results.bloch"]
    bloch.toggleView(True)
    wheel = bloch.widget().wheel
    center = wheel.width() / 2
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(center + 15, center),
        QPointF(wheel.mapToGlobal(QPointF(center + 15, center).toPoint())),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(wheel, event)
    assert rounded_tip.tip_visible() and "相位" in rounded_tip._tip.body_label.text()
    QApplication.sendEvent(wheel, QEvent(QEvent.Type.Leave))
    assert not rounded_tip.tip_visible()


def test_rounded_tip_stays_inside_the_screen(qapp) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication

    rounded_tip.show_tip("測試" * 60, QPoint(0, 0), None, title="標題")
    tip = rounded_tip._tip
    bounds = QGuiApplication.primaryScreen().availableGeometry()
    for cursor in (QPoint(0, 0), QPoint(bounds.right(), bounds.bottom()), bounds.center()):
        tip.move(tip.place(cursor))
        assert bounds.contains(tip.geometry()), (cursor, tip.geometry(), bounds)
    rounded_tip.hide_tip()


# ── ↺ ────────────────────────────────────────────────
def test_reset_button_also_resets_the_zoom(gui) -> None:
    dock = gui.window.docking.docks["results.bloch"]
    dock.toggleView(True)
    panel = dock.widget()
    s = 2**-0.5
    gui.ctx.results.statevector = np.array([s, 0, 0, s], dtype=complex)
    panel.refresh()  # 要有球，縮放才有東西可縮
    panel.figure.set_zoom(2.0)
    assert panel.figure.zoom() == pytest.approx(2.0)
    panel.reset_button.click()
    assert panel.figure.zoom() == pytest.approx(1.0)
