"""結果面板的直方圖：控制列和執行狀態同一排，高度留給資料，圖上標不下的數字滑過去就看得到。"""

from __future__ import annotations

from itertools import pairwise
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton, QVBoxLayout, QWidget

from qcs.app.edits import AddQubit
from qcs.core.sim import SimResult
from qcs.core.sim.service import BasisResult
from qcs.gui.panels.results import HistogramPanel
from qcs.gui.widgets import rounded_tip
from tests.gui.conftest import themed_context

pytestmark = pytest.mark.gui

PANEL_WIDTH = 593  # 1280×720 時「全面」工作區的結果面板
STATES = ("running", "valid", "stale")


def counts(n: int, seed: int) -> dict[str, int]:
    """n 個位元、4096 次取樣；每個結果都不一樣，順序弄反就看得出來。"""
    weights = np.random.default_rng(seed).random(2**n) + 0.05
    drawn = np.random.default_rng(seed).multinomial(4096, weights / weights.sum())
    return {format(i, f"0{n}b"): int(c) for i, c in enumerate(drawn)}


def accept(ctx, n: int, *, noisy: bool = True, **extra) -> SimResult:
    """放一份 n 個位元的結果，和目前的電路與設定一致。"""
    while ctx.document.model.num_qubits < n:
        ctx.document.execute(AddQubit())
    QApplication.processEvents()  # 畫布先照新的位元數排好，和實際操作一樣
    bits = extra.get("measure_bits") or n
    bases = {
        basis: BasisResult(
            basis=basis,
            ideal_counts=counts(bits, seed),
            noisy_counts=counts(bits, seed + 10) if noisy else None,
            ideal_parity=1.0,
            noisy_parity=0.8 if noisy else None,
            noisy_odd_probability=0.1 if noisy else None,
        )
        for seed, basis in enumerate("ZX")
    }
    result = SimResult(
        revision=ctx.document.revision,
        num_qubits=n,
        shots=4096,
        seed=42,
        noise_enabled=noisy,
        statevector=None,
        fidelity=None,
        bases=bases,
        config_hash=ctx.current_config_hash(),
        **extra,
    )
    assert ctx.results.accept_result(result, ctx.document.revision)
    return result


def mitigate(ctx) -> None:
    result = ctx.results.result
    ctx.settings.set("sim.mitigate_readout", True)
    result.config_hash = ctx.current_config_hash()
    bases = {b: SimpleNamespace(counts=r.ideal_counts) for b, r in result.bases.items()}
    ctx.results.set_mitigation(SimpleNamespace(result_stamp=result.finished_at, bases=bases))


def put_in_state(ctx, state: str) -> None:
    ctx.results.result.config_hash = "" if state == "stale" else ctx.current_config_hash()
    ctx.results.set_running(state == "running")
    assert ctx.result_state() == state
    QApplication.processEvents()


def shown_panel(ctx, qtbot, width: int = PANEL_WIDTH, height: int = 300) -> HistogramPanel:
    window = QWidget()
    window.setObjectName("CentralArea")
    qtbot.addWidget(window)
    layout = QVBoxLayout(window)
    layout.setContentsMargins(0, 0, 0, 0)
    panel = HistogramPanel(ctx)
    layout.addWidget(panel)
    window.resize(width, height)
    window.show()
    QApplication.processEvents()
    panel.window_kept = window  # 只剩 Python 握著它，沒有人記著就會連面板一起被回收
    return panel


def box(panel, widget) -> QRect:
    return QRect(widget.mapTo(panel, QPoint(0, 0)), widget.size())


def results_zoomed(ctx, zoomed: bool | None) -> None:
    """單獨一個面板沒有版面可問：直接說結果區目前是不是放大的。"""
    ctx.services["results_zoomed"] = lambda _panel_id: zoomed


def left_controls(panel) -> list[QWidget]:
    row = (
        panel.basis_control, panel.mode_control, panel.show_ideal, panel.show_noisy,
        panel.show_mitigated, panel.record.toggle,
    )  # fmt: skip
    return [w for w in row if w.isVisible()]


def state_parts(panel) -> list[QWidget]:
    bar = panel.status_bar
    parts = (bar.icon, bar.spinner, bar.text, bar.rerun)
    return [w for w in parts if w.isVisible() and (not isinstance(w, QLabel) or w.text())]


def text_width(widget) -> int:
    return widget.fontMetrics().horizontalAdvance(widget.text())


def plot(panel):
    """繪圖區（像素）。"""
    panel.figure.canvas.draw()
    return panel.figure.figure.axes[0].bbox


# ── 一排控制列 ──────────────────────────────────────────────
@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("mode", ["research", "beginner"])
@pytest.mark.parametrize("mitigated", [False, True], ids=["plain", "mitigated"])
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_controls_and_the_run_state_share_one_row(
    qapp, qtbot, paths, language, mitigated, mode
) -> None:
    """以前兩排加起來 73 像素。併成一排之後，最窄的視窗、最長的文字也不能互相壓到或被切掉。"""
    width = PANEL_WIDTH if mode == "research" else 947  # 入門工作區只有兩欄，結果面板比較寬
    with themed_context(qapp, paths, **{"ui.language": language, "ui.mode": mode}) as (ctx, _):
        accept(ctx, 2)
        panel = shown_panel(ctx, qtbot, width)
        if mitigated:
            mitigate(ctx)
        for state in STATES:
            put_in_state(ctx, state)
            assert panel.width() == width  # 沒有被內容撐寬
            row = sorted(
                (box(panel, w) for w in [*left_controls(panel), *state_parts(panel), panel.zoom]),
                key=lambda r: r.x(),
            )
            assert all(b.x() > a.right() for a, b in pairwise(row)), state
            middles = {r.center().y() for r in row}
            assert max(middles) - min(middles) <= 1, state
            assert row[0].x() >= 0 and row[-1].right() < panel.width(), state
            assert row[-1] == box(panel, panel.zoom)  # 放大鈕永遠在最右邊
            for check in [w for w in left_controls(panel) if isinstance(w, QCheckBox)]:
                assert check.width() >= check.sizeHint().width()
            for part in state_parts(panel):
                if isinstance(part, QLabel | QPushButton):
                    assert part.contentsRect().width() >= text_width(part), (state, part.text())
            assert panel.status_bar.rerun.isVisible() == (state == "stale")


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("size", [14, 20])
def test_the_state_mark_is_not_cut_off_by_a_wider_font(qapp, qtbot, paths, size) -> None:
    """記號由字型畫，寬度隨字型不同：Windows 的 ⚠ 比轉圈的環寬，格子固定和環一樣寬就會切掉兩側。"""
    with themed_context(qapp, paths, **{"appearance.font_size": size}) as (ctx, _):
        accept(ctx, 2)
        bar = shown_panel(ctx, qtbot, 1600).status_bar  # 夠寬：每種狀態後面都有字
        text_at = []
        for state in STATES:
            put_in_state(ctx, state)
            if state != "running":
                assert bar.icon.contentsRect().width() >= text_width(bar.icon), bar.icon.text()
            assert bar.text.text()
            text_at.append(bar.text.x() - bar.layout().contentsMargins().left())
        assert len(set(text_at)) == 1, text_at  # 三種記號一樣寬，後面的字才不會左右跳


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("mitigated", [False, True], ids=["plain", "mitigated"])
@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_only_the_state_changes_when_the_state_changes(
    qapp, qtbot, paths, language, mitigated
) -> None:
    """按執行、改電路時，旁邊的按鈕和圖都不能動；最擠的時候也一樣。"""
    with themed_context(qapp, paths, **{"ui.language": language}) as (ctx, _):
        accept(ctx, 2)
        panel = shown_panel(ctx, qtbot)
        if mitigated:
            mitigate(ctx)
        seen = []
        for state in (*STATES, "running", "stale", "valid"):
            put_in_state(ctx, state)
            bar = panel.status_bar
            mark = bar.spinner if state == "running" else bar.icon
            still = [*left_controls(panel), panel.zoom, panel.figure]
            seen.append([box(panel, w).getRect() for w in still] + [box(panel, mark).x()])
        assert all(place == seen[0] for place in seen)


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("width", [PANEL_WIDTH, 947, 1300])
def test_the_run_state_sits_at_the_right_end(themed, qtbot, width) -> None:
    """緊跟在勾選框後面會像另一個選項。最常看到的「有效」要貼著右邊，執行時記號也不跳。"""
    ctx = themed.ctx
    accept(ctx, 2)
    panel = shown_panel(ctx, qtbot, width)
    bar = panel.status_bar
    marks = {}
    for state in STATES:
        put_in_state(ctx, state)
        marks[state] = box(panel, bar.spinner if state == "running" else bar.icon).x()
        if state != "running":
            last = bar.rerun if state == "stale" else bar.text
            used = last.width() if state == "stale" else text_width(last)
            assert bar.width() - (last.mapTo(bar, QPoint(0, 0)).x() + used) <= 20, state
    assert marks["running"] == marks["valid"]


@pytest.mark.usefixtures("layout_font")
def test_the_whole_sentence_is_used_when_there_is_room_and_kept_in_the_tip(themed, qtbot) -> None:
    ctx = themed.ctx
    accept(ctx, 2)
    wide = shown_panel(ctx, qtbot, 1100)
    narrow = shown_panel(ctx, qtbot, PANEL_WIDTH)
    for state in STATES:
        put_in_state(ctx, state)
        sentence, short = ctx.tr(f"results.state.{state}"), ctx.tr(f"results.state.{state}.short")
        for panel in (wide, narrow):
            shown = panel.status_bar.text.text()
            assert shown in (sentence, short)
            assert panel.status_bar.toolTip() == ("" if shown == sentence else sentence)
        # 「執行中」只有一瞬間，而且整句比「有效」長：一律用短的，記號才不必移動
        assert wide.status_bar.text.text() == (short if state == "running" else sentence)
    put_in_state(ctx, "stale")
    assert narrow.status_bar.text.text() == ctx.tr("results.state.stale.short")


def test_the_controls_stay_on_the_left_before_the_first_run(themed, qtbot) -> None:
    panel = shown_panel(themed.ctx, qtbot)
    before = [box(panel, w).x() for w in (panel.basis_control, panel.mode_control)]
    accept(themed.ctx, 2)
    QApplication.processEvents()
    assert [box(panel, w).x() for w in (panel.basis_control, panel.mode_control)] == before


# ── 圖 ─────────────────────────────────────────────────────
def test_the_heading_says_which_basis_and_how_many_shots(themed, qtbot) -> None:
    """圖上方不再另外放「取樣結果」「Z 基底」兩個標籤：標題就在旁邊，而且會跟著換。"""
    accept(themed.ctx, 2)
    panel = shown_panel(themed.ctx, qtbot, 900)

    def title() -> str:
        plot(panel)
        return panel.figure.figure.axes[0].get_title(loc="left")

    assert title().startswith("Z 基底測量 · 4,096 次取樣 · 總變差距離 ")
    panel.basis_control._buttons["X"].click()
    assert title().startswith("X 基底測量 · 4,096 次取樣 · ")


@pytest.mark.parametrize("qubits", [2, 4])
def test_classical_bits_say_which_end_is_c0(themed, qtbot, qubits) -> None:
    """電路自己有測量元件時，標籤是古典位元。軸名稱收起來了，順序要另外寫在標題。"""
    accept(themed.ctx, qubits, measure_bits=2)
    panel = shown_panel(themed.ctx, qtbot, 900)
    plot(panel)
    ax = panel.figure.figure.axes[0]
    assert "最左邊是 c0" in ax.get_title(loc="left")
    assert [len(bars) for bars in ax.containers] == [4, 4]
    assert [t.get_text() for t in ax.get_xticklabels()] == ["00", "01", "10", "11"]


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_distance_after_mitigation_is_its_own_part_of_the_heading(
    qapp, qtbot, paths, language
) -> None:
    with themed_context(qapp, paths, **{"ui.language": language}) as (ctx, _):
        accept(ctx, 2)
        panel = shown_panel(ctx, qtbot, 1200)
        mitigate(ctx)
        plot(panel)
        after = ctx.tr("results.difference.mitigated", value="0.0%")
        assert panel.figure.figure.axes[0].get_title(loc="left").endswith(f"% · {after}")


@pytest.mark.usefixtures("layout_font")
@pytest.mark.parametrize("size", [(PANEL_WIDTH, HistogramPanel.MIN_HEIGHT), (947, 300)])
@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_the_last_run_label_does_not_cover_the_chart(themed, qtbot, n, size) -> None:
    """過期時右下角寫「上次執行結果」：不能壓在橫軸的標籤或數字上。"""
    accept(themed.ctx, n)
    panel = shown_panel(themed.ctx, qtbot, *size)
    put_in_state(themed.ctx, "stale")
    ax = plot(panel) and panel.figure.figure.axes[0]
    canvas, ratio = panel.figure.canvas, panel.figure.canvas.devicePixelRatioF()
    badge = panel._stale_badge
    assert badge.isVisible() and badge.contentsRect().width() >= text_width(badge)
    at = badge.mapTo(panel, QPoint(0, 0)) - canvas.mapTo(panel, QPoint(0, 0))
    letters = badge.fontMetrics().tightBoundingRect(badge.text())  # 字真正畫到的範圍
    top = at.y() + badge.height() / 2 - letters.height() / 2
    written = [t for t in (*ax.get_xticklabels(), *ax.get_yticklabels(), *ax.texts) if t.get_text()]
    for text in written:
        extent = text.get_window_extent()
        if extent.x1 / ratio > at.x():
            assert canvas.height() - extent.y0 / ratio <= top, text.get_text()
    assert at.y() + badge.height() <= panel.figure.height()  # 也不超出外框


@pytest.mark.parametrize("n", [2, 3, 4, 5])
def test_the_chart_is_readable_at_the_smallest_height(themed, qtbot, n) -> None:
    accept(themed.ctx, n)
    panel = shown_panel(themed.ctx, qtbot, PANEL_WIDTH, HistogramPanel.MIN_HEIGHT)
    assert panel.height() == HistogramPanel.MIN_HEIGHT
    assert plot(panel).height >= (100 if n <= 3 else 80)


# ── 滑鼠指著長條 ────────────────────────────────────────────
def hover(panel, state: str, value: float | None = None):
    """假裝滑鼠停在某個基底態（介面順序）的長條上。"""
    plot(panel)
    ax = panel.figure.figure.axes[0]
    return SimpleNamespace(inaxes=ax, xdata=int(state, 2), ydata=value or 1e-6, x=0, y=0)


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5])
def test_small_and_large_results_use_grouped_bars_in_both_modes(themed, qtbot, n) -> None:
    """切換單位與基底都維持長條圖。每組依畫面順序排列，q0 在最左邊。"""
    ctx = themed.ctx
    result = accept(ctx, n)
    panel = shown_panel(ctx, qtbot)
    for mode, basis in (("counts", "Z"), ("prob", "X")):
        panel.mode_control._buttons[mode].click()
        panel.basis_control._buttons[basis].click()
        ax = panel.figure.figure.axes[0]
        assert not ax.collections
        assert [bars.get_label() for bars in ax.containers] == [
            ctx.tr("results.ideal"),
            ctx.tr("results.noisy"),
        ]
        data = result.bases[basis]
        for bars, counts in zip(ax.containers, (data.ideal_counts, data.noisy_counts), strict=True):
            assert bars.orientation == "vertical"
            divisor = result.shots if mode == "prob" else 1
            expected = [counts[format(i, f"0{n}b")[::-1]] / divisor for i in range(2**n)]
            np.testing.assert_allclose(bars.datavalues, expected)
        state = "1".ljust(n, "0")
        title, body = panel.bar_tip(hover(panel, state))
        assert title == state and f"{data.ideal_counts[state[::-1]]:,}" in body


def test_pointing_at_a_bar_shows_every_value_it_stands_for(themed, qtbot) -> None:
    """5 個位元有 32 組長條，圖上標不下每一個數字。0b00110 是內部順序，介面上是 01100。"""
    result = accept(themed.ctx, 5)
    ideal, noisy = result.bases["Z"].ideal_counts["00110"], result.bases["Z"].noisy_counts["00110"]
    panel = shown_panel(themed.ctx, qtbot)
    for mode in ("counts", "prob"):
        panel._set_mode(mode)
        title, body = panel.bar_tip(hover(panel, "01100"))
        assert title == "01100"
        assert body.splitlines()[:2] == [
            f"理想：{ideal:,}（{ideal / 4096:.2%}）",
            f"含雜訊：{noisy:,}（{noisy / 4096:.2%}）",
        ]
        assert body.splitlines()[2] == f"變化：{noisy - ideal:+,}".replace("-", "−")
    panel.show_noisy.setChecked(False)  # 沒有畫出來的那一組不列
    _title, body = panel.bar_tip(hover(panel, "01100"))
    assert body.splitlines() == [f"理想：{ideal:,}（{ideal / 4096:.2%}）"]


def test_pointing_away_from_the_bars_shows_nothing(themed, qtbot) -> None:
    accept(themed.ctx, 5)
    panel = shown_panel(themed.ctx, qtbot)
    above = hover(panel, "01100", panel.figure.figure.axes[0].get_ylim()[1])
    assert panel.bar_tip(above) is None
    outside = SimpleNamespace(inaxes=None, xdata=None, ydata=None, x=0, y=0)
    assert panel.bar_tip(outside) is None


def test_the_tip_follows_the_mouse_and_goes_away(themed, qtbot) -> None:
    accept(themed.ctx, 5)
    panel = shown_panel(themed.ctx, qtbot)
    canvas = panel.figure.canvas
    canvas.callbacks.process("motion_notify_event", hover(panel, "01100"))
    assert rounded_tip.tip_visible() and rounded_tip._tip.title_label.text() == "01100"
    canvas.callbacks.process("figure_leave_event", SimpleNamespace())
    assert not rounded_tip.tip_visible()


def test_pointing_at_the_heading_explains_the_distance(themed, qtbot) -> None:
    """總變差距離的說明以前掛在一個永遠隱藏的標籤上，沒有人看得到。"""
    accept(themed.ctx, 5)
    panel = shown_panel(themed.ctx, qtbot, 900)
    plot(panel)
    title = panel.figure.figure.axes[0]._left_title.get_window_extent()
    event = SimpleNamespace(
        inaxes=None,
        xdata=None,
        ydata=None,
        x=(title.x0 + title.x1) / 2,
        y=(title.y0 + title.y1) / 2,
    )
    _title, body = panel.bar_tip(event)
    assert body == themed.ctx.tr("results.difference.tip")


# ── 放大鈕 ──────────────────────────────────────────────────
def test_the_zoom_button_says_which_way_it_goes(themed, qtbot) -> None:
    ctx = themed.ctx
    accept(ctx, 2)
    results_zoomed(ctx, False)
    panel = shown_panel(ctx, qtbot)
    seen = []
    for zoomed, height in ((False, 300), (True, 480), (False, 300)):
        results_zoomed(ctx, zoomed)
        panel.window().resize(PANEL_WIDTH, height)
        qtbot.waitUntil(lambda z=zoomed: panel.zoom_state == z, timeout=2000)
        seen.append(
            (panel.zoom.toolTip(), panel.zoom.accessibleName(), panel.zoom.icon().cacheKey())
        )
    larger, back, again = seen
    assert larger[0] == larger[1] == ctx.tr("results.zoom") and back[0] == ctx.tr("results.unzoom")
    assert larger[2] != back[2] and again[:2] == larger[:2]


def test_the_zoom_button_is_hidden_where_it_would_do_nothing(themed, qtbot) -> None:
    """面板被拖到別的位置（或變成獨立視窗）時，畫布和結果的比例和它無關。"""
    accept(themed.ctx, 2)
    results_zoomed(themed.ctx, None)
    panel = shown_panel(themed.ctx, qtbot)
    qtbot.waitUntil(lambda: not panel.zoom.isVisible(), timeout=2000)


def small_window_with_a_result(gui, qtbot, size=(1280, 720)) -> HistogramPanel:
    gui.window.resize(*size)
    gui.window.show()
    QApplication.processEvents()
    accept(gui.ctx, 2)
    for _ in range(5):
        QApplication.processEvents()
    panel = gui.window.findChild(HistogramPanel)
    assert panel.isVisible()
    return panel


def test_pressing_zoom_gives_the_height_to_the_results_and_back(gui, qtbot) -> None:
    panel = small_window_with_a_result(gui, qtbot, (1500, 900))
    docking = gui.window.docking
    before, height = docking.canvas_ratio(), panel.figure.height()
    panel.zoom.click()
    qtbot.waitUntil(lambda: panel.zoom_state is True, timeout=4000)
    assert docking.canvas_ratio() <= docking.CANVAS_RATIOS["results"] + 0.02
    assert panel.figure.height() >= height + 80
    panel.zoom.click()
    qtbot.waitUntil(lambda: panel.zoom_state is False, timeout=4000)
    assert docking.canvas_ratio() == pytest.approx(before, abs=0.02)
