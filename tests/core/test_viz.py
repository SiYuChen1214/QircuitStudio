"""結果圖：中文字型、內容、檔案輸出。"""

from __future__ import annotations

import itertools
import os
import subprocess
import sys
import warnings
from pathlib import Path

import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg

from qcs.app.style.tokens import build_tokens
from qcs.core import bitorder, messages
from qcs.core.viz import histogram_figure, save_figure, statevector_figure

ROOT = Path(__file__).resolve().parents[2]
TOKENS = build_tokens("light")
COUNTS = {"00": 1852, "11": 1917, "01": 160, "10": 167}


def draw_without_warnings(fig) -> None:
    """繪製時若有字型缺字（中文變方框），matplotlib 會發出 UserWarning；這裡把它當成錯誤。"""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        FigureCanvasAgg(fig).draw()


def test_histogram_with_chinese_labels_draws_without_missing_glyph_warnings() -> None:
    fig = histogram_figure(
        {"理想": {"00": 2048, "11": 2048}, "含雜訊": COUNTS},
        2,
        TOKENS,
        title="Z 基底測量",
        ylabel_counts="計數",
    )
    draw_without_warnings(fig)


LOOK = """
import sys
sys.path.insert(0, {root!r})
from qcs.app.style.tokens import build_tokens
from qcs.core.viz import histogram_figure
fig = histogram_figure({{"理想": {{"00": 3, "11": 5}}}}, 2, build_tokens("light"))
ax = fig.axes[0]
ax.figure.canvas.draw()
tick = ax.yaxis.get_major_ticks()[0]
print(fig.dpi, ax.spines["left"].get_linewidth(), tick.label1.get_fontsize(), tick.tick1line.get_markersize())
"""


def test_charts_ignore_the_matplotlib_settings_of_the_computer(tmp_path) -> None:
    """很多人為了自己的論文圖改過 matplotlibrc（解析度、字級、線寬），程式裡的圖不能跟著變。"""
    mine, plain = tmp_path / "mine.rc", tmp_path / "plain.rc"
    mine.write_text(
        "figure.dpi: 200\nfont.size: 22\naxes.linewidth: 6\nytick.major.size: 20\n", "utf-8"
    )
    plain.write_text("", "utf-8")
    script = LOOK.format(root=str(ROOT))
    looks = [
        subprocess.run(
            [sys.executable, "-c", script],
            env={**os.environ, "MATPLOTLIBRC": str(rc), "PYTHONIOENCODING": "utf-8"},
            cwd=tmp_path,  # 目前資料夾裡的 matplotlibrc 會優先：這裡沒有
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        ).stdout
        for rc in (plain, mine)
    ]
    assert looks[0].startswith("100.0 ")
    assert looks[1] == looks[0]


def test_statevector_figure_draws_without_warnings() -> None:
    draw_without_warnings(
        statevector_figure(np.array([1, 0, 0, 1]) / np.sqrt(2), TOKENS, title="狀態向量")
    )


@pytest.mark.parametrize("n", [7, 14])
def test_short_statevector_keeps_bars_and_readable_basis_labels_on_resize(n) -> None:
    fig = statevector_figure(np.ones(2**n) / np.sqrt(2**n), TOKENS, title="理想狀態向量（測量前）")
    canvas = FigureCanvasAgg(fig)
    ax = fig.axes[0]
    for size in [(3.82, 1.28), (12, 4), (7.26, 1.28)]:
        fig.set_size_inches(*size)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            canvas.draw()
        renderer = canvas.get_renderer()
        ticks = ax.get_xticklabels()
        assert 2 <= len(ticks) <= 64 and len(ax.patches) == 64
        assert [t.get_text() for t in ticks] == [f"{i:0{n}b}" for i in ax.get_xticks().astype(int)]
        assert [t.get_text() for t in (ticks[0], ticks[-1])] == [f"{0:0{n}b}", f"{63:0{n}b}"]
        boxes = [t.get_window_extent(renderer) for t in ticks]
        assert all(a.x1 < b.x0 for a, b in itertools.pairwise(boxes))
        assert fig.bbox.contains(*ax.get_tightbbox(renderer).min)
        assert fig.bbox.contains(*ax.get_tightbbox(renderer).max)
        assert fig._qcs_amplitudes[0].tolist() == list(range(64))
        assert 0 < ax.get_ylim()[1] < 2 / np.sqrt(2**n)
        if size[1] == 4:
            assert ax.title.get_visible() and len(ticks) > 32


@pytest.mark.parametrize("size", [(12.7, 2.65), (6.0, 4.0), (5.0, 3.2), (11.0, 6.2)])
def test_phase_wheel_label_fits_inside_the_ring_for_wide_and_short_figures(size) -> None:
    """面板又寬又矮時，色環以前縮成幾十像素，中間的「相位」比洞還大、蓋在圓環上。"""
    fig = statevector_figure(np.array([1, 0, 0, 1]) / np.sqrt(2), TOKENS, size=size)
    FigureCanvasAgg(fig).draw()
    wheel = fig.axes[1]
    label = next(t for t in wheel.texts if t.get_text() == "相位")
    box = label.get_window_extent()
    ring = wheel.get_window_extent()
    hole_radius = 0.6 * min(ring.width, ring.height) / 2  # 圓環內徑（半徑 0.6／1）
    assert max(box.width, box.height) / 2 < hole_radius, (size, box.width, hole_radius)
    assert ring.width > 50  # 色環至少有一定大小（以前面板又寬又矮時只剩約 38 像素）


def test_histogram_shows_all_basis_states_and_bar_labels() -> None:
    fig = histogram_figure({"含雜訊": COUNTS}, 2, TOKENS, mode="counts")
    ax = fig.axes[0]
    assert [t.get_text() for t in ax.get_xticklabels()] == ["00", "01", "10", "11"]
    labels = {t.get_text() for t in ax.texts}
    assert labels == {"1852", "1917", "160", "167"}  # 長條上標數值


def visible_value_labels(fig) -> list:
    return [t for t in fig.axes[0].texts if t.get_visible()]


def labels_overlap(fig) -> bool:
    renderer = fig.canvas.get_renderer()
    boxes = [t.get_window_extent(renderer) for t in visible_value_labels(fig)]
    return any(
        b.x0 < a.x1 and a.x0 < b.x1 and b.y0 < a.y1 and a.y0 < b.y1
        for i, a in enumerate(boxes)
        for b in boxes[i + 1 :]
    )


def test_crowded_value_labels_shrink_or_hide_instead_of_overlapping() -> None:
    """逐步檢視最後一步有三組長條並排（作用前、作用後、取樣結果），窄的時候數字會互相蓋住
    （使用者回報的「0.500.500.508」）。繪製時擠不下就縮小一號、還是擠就不畫；放大後數字回來。"""
    series = {
        "前": {"00": 0.5, "01": 0.5},
        "後": {"00": 0.5, "11": 0.5},
        "取樣": {"00": 0.508, "11": 0.492},
    }
    fig = histogram_figure(series, 2, TOKENS, mode="prob", size=(9.5, 5.6), title="t")
    canvas = FigureCanvasAgg(fig)
    canvas.draw()
    labels = visible_value_labels(fig)
    assert len(labels) == 6 and {t.get_fontsize() for t in labels} == {8.5}  # 寬的時候照常
    for width, height in [(7.0, 4.0), (6.3, 3.7), (5.5, 3.4), (4.0, 3.0)]:
        fig.set_size_inches(width, height)
        canvas.draw()
        assert not labels_overlap(fig), (width, height)
    assert visible_value_labels(fig) == []  # 很窄：整組不畫，不會只剩幾個
    fig.set_size_inches(9.5, 5.6)
    canvas.draw()
    assert len(visible_value_labels(fig)) == 6  # 放大後回來


@pytest.mark.parametrize("n,probabilities", [(2, False), (4, False), (14, True)])
def test_english_axes_fit_short_and_narrow_views(n, probabilities) -> None:
    previous = messages.language()
    try:
        messages.set_language("en")
        fig = statevector_figure(
            np.ones(2**n) / np.sqrt(2**n),
            TOKENS,
            title="Ideal state vector (before measurement)",
            probabilities=probabilities,
        )
    finally:
        messages.set_language(previous)
    canvas = FigureCanvasAgg(fig)
    for size in [(7.4, 1.28), (3.2, 1.9), (5, 3.2)]:
        fig.set_size_inches(*size)
        canvas.draw()
        renderer = canvas.get_renderer()
        ax = fig.axes[0]
        bounds = ax.get_tightbbox(renderer)
        assert fig.bbox.contains(*bounds.min) and fig.bbox.contains(*bounds.max)
        boxes = [t.get_window_extent(renderer) for t in ax.get_xticklabels()]
        assert all(a.x1 < b.x0 for a, b in itertools.pairwise(boxes))


def test_phase_values_hide_in_a_short_panel_and_return_after_resize() -> None:
    fig = statevector_figure(
        np.ones(16, dtype=complex) / 4, TOKENS, angle_text=lambda _phase: "0.0000π"
    )
    canvas = FigureCanvasAgg(fig)
    for width, count in [(4, 0), (15, 16), (4, 0)]:
        fig.set_size_inches(width, 3)
        canvas.draw()
        assert len(visible_value_labels(fig)) == count
        assert not labels_overlap(fig)


def test_large_statevector_keeps_largest_amplitudes_and_breaks_ties_by_index() -> None:
    vec = np.ones(128, dtype=complex)
    vec[-1] = 2j
    vec /= np.linalg.norm(vec)
    ax = statevector_figure(vec, TOKENS).axes[0]
    expected = [*range(63), 127]
    assert [t.get_text() for t in ax.get_xticklabels()] == [f"{i:07b}" for i in expected]
    assert [bar.get_height() for bar in ax.patches] == pytest.approx(np.abs(vec[expected]))
    assert ax.patches[-1].get_facecolor() != ax.patches[0].get_facecolor()
    assert "64" in ax.get_xlabel() and "128" in ax.get_xlabel()


@pytest.mark.parametrize("mode", ["counts", "prob"])
def test_dense_histogram_preserves_each_series_and_outcome(mode: str) -> None:
    series = {
        "ideal": {f"{i:011b}": i + 1 for i in range(0, 1024, 2)},
        "noisy": {f"{i:011b}": 4 for i in range(513, 1024)},
    }
    ax = histogram_figure(series, 11, TOKENS, mode=mode).axes[0]
    # 計數是 Qiskit 慣例；橫軸是介面順序（最左邊是 q0）
    shown = {name: bitorder.display_counts(c) for name, c in series.items()}
    states = sorted(set(shown["ideal"]) | set(shown["noisy"]))
    assert len(ax.get_xticks()) == 8
    assert not ax.texts
    for collection, (label, counts) in zip(ax.collections, shown.items(), strict=True):
        assert collection.get_label() == label
        heights = [p.vertices[:, 1].max() for p in collection.get_paths()]
        total = sum(counts.values()) if mode == "prob" else 1
        np.testing.assert_allclose(heights, [counts.get(s, 0) / total for s in states])
    assert [tick.get_text() for tick in ax.get_xticklabels()] == [
        states[int(i)] for i in ax.get_xticks()
    ]


def test_probability_mode_normalizes_by_shots() -> None:
    fig = histogram_figure({"含雜訊": COUNTS}, 2, TOKENS, mode="prob")
    heights = sorted(p.get_height() for p in fig.axes[0].patches)
    assert sum(heights) == pytest.approx(1.0)
    assert fig.axes[0].get_ylim()[1] >= max(heights)


@pytest.mark.parametrize("suffix", [".png", ".svg", ".pdf"])
def test_save_figure_formats(tmp_path, suffix) -> None:
    path = tmp_path / f"h{suffix}"
    save_figure(histogram_figure({"x": COUNTS}, 2, TOKENS), path, dpi=100)
    assert path.stat().st_size > 500


def test_save_figure_rejects_unknown_format(tmp_path) -> None:
    with pytest.raises(ValueError, match="不支援的格式"):
        save_figure(histogram_figure({"x": COUNTS}, 2, TOKENS), tmp_path / "h.bmp")


def test_paper_theme_figure_is_light_even_for_dark_ui() -> None:
    dark = build_tokens("dark")
    fig = histogram_figure({"x": COUNTS}, 2, dark)
    assert fig.get_facecolor()[:3] != (1.0, 1.0, 1.0)  # 深色權杖畫出來是深色
    paper = histogram_figure({"x": COUNTS}, 2, build_tokens("light"))
    assert sum(paper.get_facecolor()[:3]) > 2.5


def test_dots_figure_one_row_per_state_with_delta_text() -> None:
    from qcs.core.viz import histogram_dots_figure

    ideal = {"00": 50, "11": 50}
    noisy = {"00": 40, "01": 10, "11": 50}
    ax = histogram_dots_figure({"理想": ideal, "含雜訊": noisy}, 2, TOKENS).axes[0]
    assert [t.get_text() for t in ax.get_yticklabels()] == ["00", "01", "10", "11"]
    notes = [t.get_text() for t in ax.texts]
    assert "−10" in notes and "+10" in notes  # 00：50 → 40 少了 10；01：0 → 10 多了 10
    assert {"理想", "含雜訊", "變化"} <= set(notes)  # 三欄都有標題
    big = histogram_dots_figure({"理想": {"0": 4096}}, 1, TOKENS).axes[0]
    assert "4,096" in [t.get_text() for t in big.texts]  # 千分位
    assert ax.get_xlim()[0] < 0  # 左邊留出半個圓點的空間


def test_series_colors_and_markers_follow_identity_not_position() -> None:
    """關掉「理想」只留「含雜訊」時，含雜訊仍用自己的顏色與點形（不會變成理想的）。"""
    from qcs.core.viz import histogram_dots_figure

    both = histogram_dots_figure({"理想": {"0": 5}, "含雜訊": {"0": 4}}, 1, TOKENS).axes[0]
    only = histogram_dots_figure({"含雜訊": {"0": 4}}, 1, TOKENS, slots=[1]).axes[0]
    assert (
        only.collections[0].get_facecolor().tolist()
        == both.collections[-1].get_facecolor().tolist()
    )
    assert only.collections[0].get_paths()[0].vertices.tolist() == (
        both.collections[-1].get_paths()[0].vertices.tolist()
    )


def test_tiny_probabilities_do_not_read_as_zero() -> None:
    from qcs.core.viz.figures import _fmt_prob

    assert _fmt_prob(0.0) == "0.000" and _fmt_prob(0.0002) == "<0.001"
    assert _fmt_prob(0.0123) == "0.012"


def test_every_probability_curve_of_a_scan_looks_different() -> None:
    """三、四個位元有 8、16 條機率曲線，主題只有四種曲線色：同色的線要用標記分開，圖例才對得起來。"""
    from qcs.core.sim.scan import ScanAxis, ScanResult
    from qcs.core.viz.scan_plot import scan_figure

    x = np.linspace(0, 1, 21)
    states = [format(i, "04b") for i in range(16)]
    axis = ScanAxis("parameter", "theta", 0.0, 1.0, 21)
    result = ScanResult(axis, x, "theta", 4)
    result.series = {f"{kind}:{s}": x for kind in ("p", "p_ideal") for s in states}
    figure = scan_figure(result, build_tokens("dark"), "prob")
    noisy = [line for line in figure.axes[0].lines if line.get_linestyle() == "-"]
    assert len(noisy) == 16
    assert len({(line.get_color(), line.get_marker()) for line in noisy}) == 16
    names = [text.get_text() for text in figure.axes[0].get_legend().get_texts()]
    assert names == [f"|{s}〉" for s in states]
