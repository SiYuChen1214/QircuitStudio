"""結果圖：中文字型、內容、檔案輸出。"""

from __future__ import annotations

import warnings

import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg

from qcs.app.style.tokens import build_tokens
from qcs.core.viz import histogram_figure, save_figure, statevector_figure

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


def test_statevector_figure_draws_without_warnings() -> None:
    draw_without_warnings(
        statevector_figure(np.array([1, 0, 0, 1]) / np.sqrt(2), TOKENS, title="狀態向量")
    )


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
    states = sorted(set(series["ideal"]) | set(series["noisy"]))
    assert len(ax.get_xticks()) == 8
    assert not ax.texts
    for collection, (label, counts) in zip(ax.collections, series.items(), strict=True):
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
