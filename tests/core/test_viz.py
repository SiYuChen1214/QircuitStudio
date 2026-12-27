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
from matplotlib.colors import to_hex
from matplotlib.patches import Rectangle
from matplotlib.text import Text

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


@pytest.mark.parametrize("compact", [False, True], ids=["export", "panel"])
@pytest.mark.parametrize(
    ("bits", "count"), [(6, 64), (14, 198), (30, 2), (30, 200), (64, 1), (64, 200)]
)
def test_histogram_keeps_readable_ticks_and_all_bars_on_resize(bits, count, compact) -> None:
    # 用不對稱字串，同時確認刻度位置、首尾結果與 q0 在左的顯示順序。
    counts = {f"{i:0{bits}b}": 1 + (i % 2) for i in range(count)}
    states = sorted(bitorder.display_counts(counts))
    fig = histogram_figure(
        {"理想": counts}, bits, TOKENS, mode="prob", title="Z 基底測量", compact=compact
    )
    canvas = FigureCanvasAgg(fig)
    ax = fig.axes[0]
    for size in [(5.53, 2.07), (12, 5), (3.82, 2.03), (9.67, 2.07)]:
        fig.set_size_inches(*size)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            canvas.draw()
        renderer = canvas.get_renderer()
        ticks = ax.get_xticklabels()
        labels = [tick.get_text().replace("\n", "") for tick in ticks]
        assert labels == [states[i] for i in ax.get_xticks().astype(int)]
        if compact and bits <= 6:
            assert labels[0] == states[0]  # 面板對完整的狀態集合以 2 的冪次為間距
        else:
            assert (labels[0], labels[-1]) == (states[0], states[-1])
        assert len(ax.collections[0].get_paths() if count > 64 else ax.patches) == count
        boxes = [tick.get_window_extent(renderer) for tick in ticks]
        assert all(a.x1 < b.x0 for a, b in itertools.pairwise(boxes))
        assert ax.bbox.height >= 0.30 * fig.bbox.height
        bounds = ax.get_tightbbox(renderer)
        assert fig.bbox.contains(*bounds.min) and fig.bbox.contains(*bounds.max)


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


SCAN_TEXT = {
    "zh_TW": {
        "x": "p1（單位元閘去極化）", "note": "虛線：理想",
        "ideal": "理想", "noisy": "含雜訊", "fidelity": "保真度", "prob": "機率",
    },
    "en": {
        "x": "p1 (single-qubit depolarizing)", "note": "Dashed: ideal",
        "ideal": "Ideal", "noisy": "Noisy", "fidelity": "Fidelity", "prob": "Probability",
    },
}  # fmt: skip


def scan_chart(metric: str, qubits: int = 2, size: tuple[float, float] = (6.0, 3.6), lang="zh_TW"):
    """掃描 p₁ 的曲線圖，文字和「掃描」面板相同。"""
    from qcs.core.sim.scan import ScanAxis, ScanResult
    from qcs.core.viz.scan_plot import scan_figure

    x = np.linspace(0, 0.2, 41)
    result = ScanResult(ScanAxis("noise", "p1", 0.0, 0.2, 41), x, "p1", qubits)
    if metric == "fidelity":
        result.series = {"fidelity": 1 - x}
    elif metric == "expval":
        result.pauli = "ZZ"
        result.series = {"expval_ideal": 1 - 0 * x, "expval": 1 - x}
    else:
        states = [format(i, f"0{qubits}b") for i in range(2**qubits)]
        result.series = {f"{kind}:{s}": x for kind in ("p", "p_ideal") for s in states}
    text = SCAN_TEXT[lang]
    note = text["note"] if metric == "prob" else ""
    figure = scan_figure(
        result, TOKENS, metric, title=note, x_label=text["x"], labels=text, size=size
    )
    draw_without_warnings(figure)
    return figure


def inside(box, figure) -> bool:
    edge = figure.bbox
    return edge.x0 <= box.x0 and box.x1 <= edge.x1 and edge.y0 <= box.y0 and box.y1 <= edge.y1


@pytest.mark.parametrize(
    "lang,size",
    [
        ("zh_TW", (2.14, 2.43)),  # 面板拖到最窄；英文的切換鈕比較長，圖至少有 290 像素寬
        ("en", (2.9, 2.43)),
        *itertools.product(("zh_TW", "en"), [(2.9, 1.5), (4.0, 3.0), (6.0, 3.6)]),
    ],
)
@pytest.mark.parametrize("metric", ["fidelity", "expval", "prob"])
def test_the_curves_of_a_scan_keep_most_of_the_room(metric, lang, size) -> None:
    """「掃描」面板在 1280×720 時，圖只有兩百多像素寬：圖例放在右邊，保真度只剩 26 像素寬，期望值的
    圖例整個跑出圖外。"""
    figure = scan_chart(metric, 2, size, lang)
    ax = figure.axes[0]
    assert ax.bbox.width > 0.55 * figure.bbox.width
    assert ax.bbox.height > 0.35 * figure.bbox.height
    assert header_outside(figure) == [] and header_overlaps(figure) == []
    assert inside(ax.xaxis.label.get_window_extent(), figure)


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
@pytest.mark.parametrize("size", [(2.7, 1.5), (2.7, 2.43), (4.0, 3.0), (6.0, 3.6), (9.0, 4.2)])
@pytest.mark.parametrize("qubits", [3, 4])
def test_eight_or_sixteen_scan_curves_have_their_legend_beside_them(qubits, size, lang) -> None:
    """四個位元有 16 條機率曲線：圖有 600×360 時，圖例仍上下都超出，還把曲線壓扁。"""
    figure = scan_chart("prob", qubits, size, lang)
    canvas, ax = FigureCanvasAgg(figure), figure.axes[0]
    before = ax.bbox.bounds
    canvas.draw()
    assert ax.bbox.bounds == pytest.approx(before)  # 重畫一次（例如切換分頁）大小不變
    legend, label = ax.get_legend().get_window_extent(), ax.xaxis.label.get_window_extent()
    assert len(ax.get_legend().get_texts()) == 2**qubits
    assert inside(legend, figure) and inside(label, figure)
    assert ax.bbox.x1 < legend.x0 and label.y1 <= legend.y0
    assert header_overlaps(figure) == []
    assert ax.bbox.width > 0.25 * figure.bbox.width
    assert ax.bbox.height > 0.45 * figure.bbox.height


def test_dots_summary_stays_over_the_plot_when_there_is_room() -> None:
    """入門模式的圖比面板寬，右側的數字要捲動才看得到。總變差距離排到那邊的話，結尾就會被切掉。"""
    from qcs.core.viz import histogram_dots_figure

    title, summary = "Z-basis measurement · 4,096 shots", "TVD 8.0%  Mitigated: 2.4%"
    counts = {"00": 2048, "11": 2048}
    series = {name: counts for name in ("Ideal", "Noisy", "Mitigated")}
    fig = histogram_dots_figure(series, 2, TOKENS, title=(title, summary), size=(9.0, 1.92))
    FigureCanvasAgg(fig).draw()
    note = next(box for text, box in header_boxes(fig) if summary in text.get_text())
    assert fig.axes[0].bbox.x0 <= note.x0 and note.x1 <= fig.axes[0].bbox.x1


@pytest.mark.parametrize("size", [(5.5, 1.3), (3.0, 1.5), (6.0, 3.6)])
@pytest.mark.parametrize(
    "name,curves",
    [
        ("Subsystem entropy (bits)", ["Subsystem entropy (bits)"]),
        ("Energy", ["E0", "E1", "E2", "E3"]),
        ("Energy", [f"E{i}" for i in range(12)]),
        ("局域觀測量", ["平均磁化 〈Z(t)〉", "能量密度 〈H(t)〉/n"]),
    ],
)
def test_the_curves_of_the_model_panel_show_their_names_in_full(name, curves, size) -> None:
    """「模型」面板的圖只有 140 像素高：直寫的縱軸名稱比圖還高，頭尾被切掉；圖例蓋住一大塊曲線。"""
    from qcs.core.viz.scan_plot import line_figure

    x = np.linspace(0, 2, 9)
    figure = line_figure(x, [x + i for i in range(len(curves))], TOKENS, "g", name, curves)
    figure.set_size_inches(*size)
    draw_without_warnings(figure)
    ax = figure.axes[0]
    legend = ax.get_legend()
    assert name in [text.get_text() for text, _box in header_boxes(figure)]
    assert header_outside(figure) == [] and header_overlaps(figure) == []
    assert (legend is None) is (len(curves) == 1)
    if legend is not None:
        assert [t.get_text() for t in legend.get_texts()] == curves
        assert not ax.bbox.overlaps(legend.get_window_extent())
    assert ax.bbox.height > 0.35 * figure.bbox.height


def test_a_single_scan_curve_needs_no_legend() -> None:
    """保真度只有一條線，縱軸已經寫了是什麼。"""
    assert scan_chart("fidelity").axes[0].get_legend() is None
    assert scan_chart("expval").axes[0].get_legend() is not None


# ── 圖上緣的標題、摘要與圖例 ────────────────────────────
SMALL_PANEL = (5.81, 1.92)  # 1280×720 的主視窗裡，直方圖那張圖的大小（吋）
FIVE_QUBITS = {f"{i:05b}": 100 + i for i in range(32)}


def header_boxes(fig) -> list:
    """圖上緣看得見的字與圖例色塊各占哪裡：標題、摘要、圖例，以及點狀圖右側的欄標題。"""
    ax = fig.axes[0]
    legend = ax.get_legend()
    names = {t.get_text() for t in legend.get_texts()} if legend is not None else set()
    names |= {t.get_text() for t in ax.texts if t.get_fontweight() == "semibold"}
    titles = {ax.get_title(loc) for loc in ("left", "center", "right")} - {""}
    items = [t for t in ax.findobj(Text) if t.get_text() in titles | names and t.get_visible()]
    if legend is not None:
        items += [h for h in legend.legend_handles if isinstance(h, Rectangle)]
    return [(item, item.get_window_extent()) for item in items]


def header_overlaps(fig) -> list[tuple[str, str]]:
    """上緣有哪兩樣東西疊在一起（寫出文字，失敗時看得懂是誰蓋住誰）。"""
    return [
        (str(a), str(b))
        for (a, p), (b, q) in itertools.combinations(header_boxes(fig), 2)
        if p.x0 < q.x1 and q.x0 < p.x1 and p.y0 < q.y1 and q.y0 < p.y1
    ]


def header_outside(fig) -> list[str]:
    """上緣有哪些字或色塊超出圖的邊緣（會被切掉）。"""
    edge = fig.bbox
    return [
        str(item)
        for item, box in header_boxes(fig)
        if box.x0 < edge.x0 or box.x1 > edge.x1 or box.y0 < edge.y0 or box.y1 > edge.y1
    ]


@pytest.mark.parametrize("size", [SMALL_PANEL, (6.0, 4.0)], ids=["small-window", "a4-export"])
@pytest.mark.parametrize(
    "title,labels",
    [
        ("Z 基底測量  ·  總變差距離 8.0%　緩解後：2.4%", ("理想", "含雜訊", "緩解後")),
        ("Z-basis measurement  ·  TVD 8.0%  Mitigated: 2.4%", ("Ideal", "Noisy", "Mitigated")),
    ],
)
def test_bar_title_and_legend_do_not_overlap(size, title, labels) -> None:
    """五個位元、開讀取錯誤緩解：標題帶著總變差距離，圖例有三組。1280×720 的面板疊了約 50～110 像素，
    匯出成 A4 報告的尺寸時英文疊了 80 像素。"""
    series = {name: FIVE_QUBITS for name in labels}
    fig = histogram_figure(series, 5, TOKENS, title=title, size=size)
    canvas = FigureCanvasAgg(fig)
    for _ in range(2):  # 同樣大小重畫一次（例如切換分頁），位置不能跳
        canvas.draw()
        assert header_overlaps(fig) == []


def test_legend_below_the_title_keeps_the_theme_text_colour() -> None:
    """圖例移到標題下方時是在繪製當下重做的：深色主題的字不能變回 matplotlib 預設的黑色。"""
    dark = build_tokens("dark")
    series = dict.fromkeys(("理想", "含雜訊", "緩解後"), FIVE_QUBITS)
    title = "Z 基底測量  ·  總變差距離 8.0%　緩解後：2.4%"
    fig = histogram_figure(series, 5, dark, title=title, size=SMALL_PANEL)
    FigureCanvasAgg(fig).draw()
    texts = fig.axes[0].get_legend().get_texts()
    assert {to_hex(t.get_color()) for t in texts} == {to_hex(dark["color.text"])}


@pytest.mark.parametrize(
    "size,labels",
    [
        ((4.37, 1.93), ("Ideal", "Current noise settings", "Strong depolarizing",
                        "Thermal relaxation (T1/T2)")),
        ((4.44, 2.9), ("基準（雜訊）· 第 12 步", "游標（雜訊）· 第 13 步",
                       "取樣結果（1,000,000 shots，估計值）")),
    ],
)  # fmt: skip
def test_long_bar_legend_wraps_inside_the_figure_without_squeezing_the_bars(size, labels) -> None:
    """比較面板與逐步檢視的圖例比圖還寬：以前會超出圖外，還把長條擠成 16 像素寬。"""
    fig = histogram_figure(dict.fromkeys(labels, COUNTS), 2, TOKENS, title="Z 基底測量", size=size)
    FigureCanvasAgg(fig).draw()
    assert header_overlaps(fig) == []
    assert header_outside(fig) == []
    assert fig.axes[0].get_window_extent().width > 0.7 * fig.bbox.width


def test_bar_legend_goes_back_to_the_title_row_when_there_is_room() -> None:
    """圖例原本就和標題同一列、靠右：放得下時（投影片尺寸的匯出、放大後的面板）維持這樣。"""
    title = "Z 基底測量  ·  總變差距離 8.0%　緩解後：2.4%"
    series = dict.fromkeys(("理想", "含雜訊", "緩解後"), FIVE_QUBITS)
    fig = histogram_figure(series, 5, TOKENS, title=title, size=SMALL_PANEL)
    canvas = FigureCanvasAgg(fig)
    ax = fig.axes[0]

    def same_row() -> bool:
        heading = next(b for t, b in header_boxes(fig) if t.get_text() == title)
        legend = ax.get_legend().get_texts()[0].get_window_extent()
        return legend.y0 < heading.y1 and heading.y0 < legend.y1

    canvas.draw()
    assert not same_row()
    fig.set_size_inches(11.0, 6.2)
    canvas.draw()
    assert same_row() and header_overlaps(fig) == []
    assert ax.get_legend().get_window_extent().x1 == pytest.approx(ax.bbox.x1, abs=3 * fig.dpi / 72)


def test_the_extra_legend_row_leaves_the_bars_almost_as_tall() -> None:
    """面板很矮時繪圖區只剩幾十像素：圖例多占的一列要由上緣的留白吸收，不能從長條扣。"""
    series = dict.fromkeys(("理想", "含雜訊", "緩解後"), FIVE_QUBITS)
    heights = []
    for title in ("Z", "Z 基底測量  ·  總變差距離 8.0%　緩解後：2.4%"):  # 同一列、兩列
        fig = histogram_figure(series, 5, TOKENS, title=title, size=SMALL_PANEL)
        FigureCanvasAgg(fig).draw()
        heights.append(fig.axes[0].get_window_extent().height)
    assert heights[1] > 0.85 * heights[0]


def test_bar_legend_without_a_title_stays_inside_the_figure() -> None:
    fig = histogram_figure({"理想": COUNTS, "含雜訊": COUNTS}, 2, TOKENS, size=(6.0, 3.6))
    FigureCanvasAgg(fig).draw()
    assert header_outside(fig) == []


@pytest.mark.parametrize("qubits,shots", [(2, 4096), (3, 1_000_000)])
@pytest.mark.parametrize(
    "title,summary,labels",
    [
        ("Z 基底測量 · {:,} 次取樣", "總變差距離 8.0%　緩解後：2.4%", ("理想", "含雜訊", "緩解後")),
        ("Z-basis measurement · {:,} shots", "TVD 8.0%  Mitigated: 2.4%",
         ("Ideal", "Noisy", "Mitigated")),
    ],
)  # fmt: skip
def test_dots_title_and_summary_do_not_overlap_in_the_small_window(
    title, summary, labels, qubits, shots
) -> None:
    """兩、三個位元的點狀圖（Bell、GHZ）：右側三欄數字占掉寬度，標題和總變差距離疊了約 40～150 像素。"""
    from qcs.core.viz import histogram_dots_figure

    states = [format(i, f"0{qubits}b") for i in range(2**qubits)]
    counts = {s: shots // 2 if s in (states[0], states[-1]) else 0 for s in states}
    fig = histogram_dots_figure(
        dict.fromkeys(labels, counts), qubits, TOKENS, title=(title.format(shots), summary),
        size=SMALL_PANEL,
    )  # fmt: skip
    FigureCanvasAgg(fig).draw()
    assert header_overlaps(fig) == []
    assert header_outside(fig) == []
    assert summary in fig.axes[0].get_title("left")  # 放不下時省略前面的，總變差距離留到最後


@pytest.mark.parametrize("shots", [4096, 1_000_000])
@pytest.mark.parametrize(
    "width,summary,labels",
    [
        (4.44, "總變差距離 100.0%　緩解後：100.0%", ("理想", "含雜訊", "緩解後")),
        (3.62, "總變差距離 100.0%", ("理想", "含雜訊")),
    ],
)
def test_dots_header_fits_the_narrowest_panel_and_recovers(width, summary, labels, shots) -> None:
    """面板拖到最窄（繁中完整模式，有、沒有讀取錯誤緩解）、文字又最長時也不疊，放大後恢復原狀。"""
    from qcs.core.viz import histogram_dots_figure

    title = f"Z 基底測量 · {shots:,} 次取樣"
    counts = {"00": shots // 2, "11": shots // 2}
    fig = histogram_dots_figure(
        dict.fromkeys(labels, counts), 2, TOKENS, title=(title, summary), size=(width, 1.92)
    )
    canvas = FigureCanvasAgg(fig)
    for _ in range(2):  # 同樣大小重畫一次（例如切換分頁），位置不能跳
        canvas.draw()
        assert header_overlaps(fig) == []
        assert header_outside(fig) == []
        assert shots > 4096 or fig.axes[0].get_title("left") == summary
    fig.set_size_inches(9.0, 4.0)
    canvas.draw()
    assert fig.axes[0].get_title("left") == f"{title} · {summary}"
