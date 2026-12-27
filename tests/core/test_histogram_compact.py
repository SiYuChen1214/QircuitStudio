"""結果面板裡的長條圖：標題、圖例併成一排，高度留給資料。

匯出維持完整的長條圖。另外檢查繪圖函式庫仍提供的獨立點狀圖。
"""

from __future__ import annotations

from itertools import pairwise

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg

from qcs.app.style.tokens import build_tokens
from qcs.core.viz import (
    histogram_bar_at,
    histogram_dots_figure,
    histogram_figure,
    histogram_title_at,
)

TOKENS = build_tokens("light")
TITLE = ("Z 基底測量", "4,096 次取樣", "總變差距離 8.0%")
PANEL = (5.92, 2.07)  # 1280×720 時結果面板裡的圖（吋，每吋 100 像素）
TWO = ("理想", "含雜訊")
THREE = ("Ideal", "Noisy", "Mitigated")


def counts(n: int, names=TWO) -> dict[str, dict[str, int]]:
    rng = np.random.default_rng(7)
    states = [format(i, f"0{n}b") for i in range(2**n)]
    return {
        name: dict(zip(states, rng.integers(1, 2100, len(states)).tolist(), strict=True))
        for name in names
    }


def panel_figure(n: int, size=PANEL, names=TWO, **kw):
    kw.setdefault("compact", True)
    fig = histogram_figure(counts(n, names), n, TOKENS, size=size, title=TITLE, **kw)
    FigureCanvasAgg(fig).draw()
    return fig


def box(artist):
    return artist.get_window_extent(artist.get_figure().canvas.get_renderer())


def heading(fig) -> list:
    """標題那一排：左邊的標題、右邊的圖例（長條圖）或欄標題與它們的記號（點狀圖）。"""
    ax = fig.axes[0]
    parts = [
        ax.get_legend(),
        *ax.artists,
        *(t for t in ax.texts if t.get_fontweight() == "semibold"),
    ]
    title = [ax._left_title] if ax.get_title(loc="left") else []
    return sorted((box(a) for a in [*title, *parts] if a is not None), key=lambda b: b.x0)


def shown_states(fig) -> list[str]:
    return [t.get_text() for t in fig.axes[0].get_xticklabels()]


# ── 高度留給資料 ────────────────────────────────────────────────
@pytest.mark.parametrize(("n", "at_least"), [(2, 140), (3, 140), (4, 130), (5, 130)])
def test_the_data_gets_most_of_a_short_panel(n: int, at_least: int) -> None:
    """以前標題、圖例、欄標題、軸名稱各占一排，207 像素高的圖只剩 53～73 像素畫資料。"""
    assert box(panel_figure(n).axes[0]).height >= at_least


@pytest.mark.parametrize("names", [TWO[:1], TWO, THREE], ids=["one", "two", "three"])
@pytest.mark.parametrize("width", [3.4, 4.5, 5.92, 12.0])
@pytest.mark.parametrize("n", [1, 3, 4, 6])
def test_the_heading_is_one_row_and_nothing_touches(n: int, width: float, names) -> None:
    fig = panel_figure(n, (width, 2.07), names)
    row, plot = heading(fig), box(fig.axes[0])
    assert row
    for left, right in pairwise(row):
        assert right.x0 - left.x1 >= 2
    assert row[0].x0 >= 0 and row[-1].x1 <= fig.bbox.width
    assert min(b.y0 for b in row) >= plot.y1  # 不壓到資料
    middles = [(b.y0 + b.y1) / 2 for b in row]
    assert max(middles) - min(middles) <= 4


def test_a_narrow_panel_drops_the_least_important_part_of_the_title_first() -> None:
    def title(width: float) -> str:
        return panel_figure(2, (width, 2.07)).axes[0].get_title(loc="left")

    assert title(7.0) == " · ".join(TITLE)
    seen = [title(width) for width in np.arange(7.0, 3.0, -0.2)]
    allowed = [" · ".join(TITLE[k:]) for k in range(len(TITLE))] + [""]
    assert set(seen) >= {TITLE[-1]} and set(seen) <= set(allowed)
    assert [allowed.index(t) for t in seen] == sorted(allowed.index(t) for t in seen)


@pytest.mark.parametrize("n", [2, 5])
def test_drawing_again_changes_nothing(n: int) -> None:
    """排版不能看上一次的結果：滑鼠移過去重畫一次，圖就跳一下。"""
    fig = panel_figure(n)
    first = np.asarray(fig.canvas.buffer_rgba()).copy()
    fig.canvas.draw()
    np.testing.assert_array_equal(np.asarray(fig.canvas.buffer_rgba()), first)


LONG_NAMES = [  # 逐步檢視：固定基準、含雜訊、最後一步有取樣結果
    ("基準（雜訊）· 第 12 步", "游標（雜訊）· 第 13 步", "取樣結果（1,000,000 shots）"),
    ("Base (noisy) · step 12", "Cursor (noisy) · step 13", "Sampled (1,000,000 shots)"),
]


@pytest.mark.parametrize("names", LONG_NAMES, ids=["zh", "en"])
@pytest.mark.parametrize("width", [3.0, 4.4, 5.92])
def test_a_legend_wider_than_the_panel_wraps(width: float, names) -> None:
    """以前圖例跑出圖外，長條被擠到只剩圖寬的 3%。"""
    fig = panel_figure(4, (width, 1.93), names)
    ax = fig.axes[0]
    legend, plot = box(ax.get_legend()), box(ax)
    assert legend.x0 >= 0 and legend.x1 <= fig.bbox.width
    assert plot.y1 <= legend.y0 and legend.y1 <= fig.bbox.height
    assert plot.width >= 0.7 * fig.bbox.width and plot.height >= 90
    if ax.get_title(loc="left"):
        assert box(ax._left_title).x1 < legend.x0
    first = np.asarray(fig.canvas.buffer_rgba()).copy()
    fig.canvas.draw()  # 重畫一次不能跳
    np.testing.assert_array_equal(np.asarray(fig.canvas.buffer_rgba()), first)


@pytest.mark.parametrize("compact", [True, False], ids=["panel", "export"])
def test_a_name_wider_than_the_figure_is_shortened_in_the_legend(compact: bool) -> None:
    """設定檔的名稱可以很長。以前圖例連色塊都跑到圖外，分不出哪個顏色是哪一份。"""
    name = "期末專題：含雜訊的量子傳態與糾錯碼比較，第二版修正稿（給組員看的）"
    fig = panel_figure(4, (3.86, 1.93), ("理想", "目前的雜訊設定", name), compact=compact)
    legend = fig.axes[0].get_legend()
    assert box(legend).x0 >= 0 and box(legend).x1 <= fig.bbox.width
    *others, shown = (text.get_text() for text in legend.get_texts())
    assert others == ["理想", "目前的雜訊設定"]  # 放得下的不動
    assert "…" in shown and shown[:4] == name[:4] and shown[-4:] == name[-4:]
    assert name in histogram_bar_at(fig, fig.axes[0], 0, 0)[1]  # 滑鼠提示照樣是全名
    fig.set_size_inches(9.0, 1.93)
    fig.canvas.draw()
    assert fig.axes[0].get_legend().get_texts()[2].get_text() == name


def test_two_names_wider_than_the_figure_are_both_shortened() -> None:
    names = [f"期末專題：含雜訊的量子傳態與糾錯碼比較，第二版修正稿（第 {k} 組）" for k in (1, 2)]
    fig = panel_figure(4, (3.0, 1.93), ("理想", *names))
    legend = fig.axes[0].get_legend()
    assert box(legend).x0 >= 0 and box(legend).x1 <= fig.bbox.width
    shown = [text.get_text() for text in legend.get_texts()[1:]]
    assert [text[-5:] for text in shown] == [name[-5:] for name in names]  # 分得出是哪一份


def test_a_wrapped_legend_returns_to_one_row_when_there_is_room() -> None:
    fig = panel_figure(4, (3.0, 1.93), LONG_NAMES[0])
    narrow = box(fig.axes[0].get_legend()).height
    fig.set_size_inches(9.0, 1.93)
    fig.canvas.draw()
    assert box(fig.axes[0].get_legend()).height < 0.6 * narrow
    fresh = panel_figure(4, (9.0, 1.93), LONG_NAMES[0])
    np.testing.assert_array_equal(
        np.asarray(fig.canvas.buffer_rgba()), np.asarray(fresh.canvas.buffer_rgba())
    )


# ── 點狀圖：每一列都讀得到 ───────────────────────────────────────
def dots_figure(n: int, size=PANEL, names=TWO):
    fig = histogram_dots_figure(counts(n, names), n, TOKENS, size=size, title=TITLE)
    FigureCanvasAgg(fig).draw()
    return fig


def test_rows_never_overlap_at_the_smallest_height() -> None:
    ax = dots_figure(3, (5.92, 1.7)).axes[0]
    cells = [box(t) for t in ax.texts if t.get_fontfamily() == ["monospace"]]
    assert len(cells) == 8 * 3
    column = sorted((b for b in cells if abs(b.x1 - cells[0].x1) < 1), key=lambda b: b.y0)
    assert len(column) == 8 and all(b.y0 >= a.y1 - 1 for a, b in pairwise(column))
    pitch = box(ax).height / 8
    points = max(np.sqrt(c.get_sizes()[0]) for c in ax.collections) * 100 / 72
    assert points <= pitch  # 點也不疊到上下兩列


def test_the_marks_in_the_heading_match_the_points() -> None:
    fig = dots_figure(2, names=THREE)
    marks = [a.offsetbox.get_children()[0] for a in fig.axes[0].artists]
    points = fig.axes[0].collections
    assert len(marks) == len(points) == 3
    for mark, point in zip(marks, points, strict=True):
        color = matplotlib.colors.to_rgba(mark.get_color())
        np.testing.assert_allclose(color, point.get_facecolor()[0], atol=1e-6)
    assert [m.get_marker() for m in marks] == ["o", "s", "D"]


# ── 長條圖：橫軸標籤一律水平 ─────────────────────────────────────
@pytest.mark.parametrize("width", [3.4, 5.92, 12.0])
@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 6])
def test_state_labels_are_level_and_apart(n: int, width: float) -> None:
    fig = panel_figure(n, (width, 2.07))
    ax = fig.axes[0]
    labels = [t for t in ax.get_xticklabels() if t.get_visible()]
    assert labels and all(t.get_rotation() == 0 for t in labels)
    placed = [box(t) for t in labels]
    assert all(b.x0 - a.x1 >= 3 for a, b in pairwise(placed))
    assert placed[0].x0 >= 0 and placed[-1].x1 <= fig.bbox.width and placed[0].y0 >= 0
    steps = {int(b, 2) - int(a, 2) for a, b in pairwise(shown_states(fig))}
    assert len(steps) <= 1 and all(step & (step - 1) == 0 for step in steps)  # 每 1、2、4、8…個


def test_four_qubits_label_every_state_and_five_every_fourth() -> None:
    assert shown_states(panel_figure(4)) == [format(i, "04b") for i in range(16)]
    assert shown_states(panel_figure(5)) == [format(i, "05b") for i in range(0, 32, 4)]
    assert len(shown_states(panel_figure(5, (16.0, 2.07)))) == 32  # 夠寬就全部標出來


def test_labels_name_the_bar_above_them() -> None:
    ax = panel_figure(5).axes[0]
    for tick, text in zip(ax.get_xticks(), shown_states(ax.figure), strict=True):
        assert text == format(int(tick), "05b")


@pytest.mark.parametrize("height", [1.2, 2.07, 5.0])
def test_values_on_the_bars_stay_below_the_heading(height: float) -> None:
    data = {"作用前": {"0": 0, "1": 1000}, "作用後": {"0": 1000, "1": 3}}
    fig = histogram_figure(data, 1, TOKENS, size=(4.2, height), title=TITLE[:1], compact=True)
    FigureCanvasAgg(fig).draw()
    values = [box(t) for t in fig.axes[0].texts if t.get_visible()]
    assert len(values) == 3
    assert max(b.y1 for b in values) <= min(b.y0 for b in heading(fig))


def test_a_sampled_subset_of_many_qubits_still_gets_level_labels() -> None:
    rng = np.random.default_rng(3)
    states = sorted({format(i, "011b") for i in rng.integers(0, 2048, 300)})
    data = {"理想": dict.fromkeys(states, 3)}
    fig = histogram_figure(data, 11, TOKENS, size=PANEL, title=TITLE, compact=True)
    FigureCanvasAgg(fig).draw()
    labels = fig.axes[0].get_xticklabels()
    placed = [box(t) for t in labels]
    assert 2 <= len(labels) <= 10 and all(b.x0 - a.x1 >= 3 for a, b in pairwise(placed))
    assert placed[-1].x1 <= fig.bbox.width


# ── 匯出的圖不變；滑鼠指著的長條 ─────────────────────────────────
def test_the_full_figure_keeps_its_title_legend_and_axis_names() -> None:
    fig = panel_figure(5, compact=False)
    ax = fig.axes[0]
    assert ax.get_title(loc="left") == " · ".join(TITLE)
    assert ax.get_legend() is not None and ax.get_xlabel() and ax.get_ylabel()
    assert len(shown_states(fig)) == 32


def test_the_bar_under_the_mouse_gives_its_exact_values() -> None:
    """圖上標不下的數字，滑鼠指著長條就讀得到。0011 是內部順序，介面上是 1100。"""
    data = {"理想": {"0011": 369}, "含雜訊": {"0011": 330, "0100": 41}}
    fig = histogram_figure(data, 4, TOKENS, size=PANEL, compact=True)
    FigureCanvasAgg(fig).draw()
    ax = fig.axes[0]
    assert histogram_bar_at(fig, ax, int("1100", 2) + 0.2, 100) == (
        "1100",
        {"理想": 369, "含雜訊": 330},
    )
    assert histogram_bar_at(fig, ax, int("0010", 2), 41) == ("0010", {"理想": 0, "含雜訊": 41})
    assert histogram_bar_at(fig, ax, int("1100", 2), 400) is None  # 長條上方的空白
    assert histogram_bar_at(fig, ax, int("0010", 2), 55) is not None  # 很矮的長條也要指得到
    for outside in ((None, None, None), (ax, -3.0, 5.0), (ax, 16.4, 5.0), (None, 3.0, 5.0)):
        assert histogram_bar_at(fig, *outside) is None


@pytest.mark.parametrize("n", [2, 5])
def test_the_title_can_be_pointed_at(n: int) -> None:
    fig = panel_figure(n)
    title = box(fig.axes[0]._left_title)
    middle = ((title.x0 + title.x1) / 2, (title.y0 + title.y1) / 2)
    assert histogram_title_at(fig, *middle)
    assert not histogram_title_at(fig, title.x1 + 4, middle[1])
    assert not histogram_title_at(fig, middle[0], title.y0 - 4)
    whole = histogram_figure(counts(n), n, TOKENS, title=TITLE)  # 匯出的圖：沒有這種提示
    assert not histogram_title_at(whole, *middle)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_heading_is_written_in_text_colours_only(theme: str) -> None:
    """系列色的小字在底色上對比只有 3 左右；認得出是哪一組靠記號，不靠字的顏色。"""
    tokens = build_tokens(theme)
    fig = histogram_dots_figure(counts(2), 2, tokens, size=PANEL, title=TITLE)
    ax = fig.axes[0]
    names = [t for t in ax.texts if t.get_fontweight() == "semibold"]
    assert [t.get_text() for t in names] == [*TWO, "變化"]
    assert {t.get_color() for t in names} <= {tokens["color.text"], tokens["color.text-muted"]}
    assert ax._left_title.get_color() in (tokens["color.text"], tokens["color.text-muted"])
