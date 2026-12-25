"""糾纏曲線圖（core/viz/entanglement_plot.py）：游標移動不重畫、點圖找最近的步驟、各主題都畫得出來。"""

from __future__ import annotations

import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg

from qcs.app.builtin import DEFAULT_ACCENT
from qcs.app.style.themes import BUILTIN_THEMES
from qcs.app.style.tokens import build_tokens
from qcs.core.inspector import IDEAL, NOISY, build_timeline
from qcs.core.inspector.entanglement import ENTROPY, NEGATIVITY, entanglement_curve
from qcs.core.model import CircuitModel, NoiseProfile
from qcs.core.viz.entanglement_plot import (
    curve_relayout,
    curve_step_at,
    entanglement_figure,
    set_curve_cursor,
)


def tokens_for(theme_id: str):
    spec = BUILTIN_THEMES[theme_id]
    return build_tokens(spec.mode, DEFAULT_ACCENT, contrast=spec.contrast, surface=spec.surface)


def bell_curves(noisy: bool):
    model = CircuitModel(num_qubits=2)
    for gate, qubits in (("h", (0,)), ("cx", (0, 1))):
        model.operations.append(model.new_operation(gate, qubits))
    noise = NoiseProfile(enabled=True, p1=0.01, p2=0.05, readout=0.03) if noisy else None
    t = build_timeline(model.snapshot(), noise)
    ideal = entanglement_curve(t.iter_states(IDEAL), (0,))
    return ideal, (entanglement_curve(t.iter_states(NOISY), (0,)) if noisy else None)


@pytest.mark.parametrize("theme_id", sorted(BUILTIN_THEMES))
@pytest.mark.parametrize("measure", [ENTROPY, NEGATIVITY])
def test_figure_draws_in_every_theme(theme_id: str, measure: str) -> None:
    ideal, noisy = bell_curves(noisy=True)
    fig = entanglement_figure(
        ideal, noisy, measure, 2, tokens_for(theme_id), cursor=1,
        labels={"ideal": "ideal", "noisy": "noisy", "x": "step", "y": "S", "mixed": "mixed"},
    )  # fmt: skip
    FigureCanvasAgg(fig).draw()
    ax = fig.axes[0]
    labels = ax.get_legend_handles_labels()[1]
    assert (
        "ideal" in labels and "noisy" in labels and "mixed" in labels
    )  # 雜訊態是混態：有空心點的圖例
    assert ax.get_ylim()[1] >= 1.0  # 2 個位元：最大值 1 位元要畫得下


def test_cursor_moves_without_rebuilding_and_can_hide() -> None:
    ideal, _ = bell_curves(noisy=False)
    fig = entanglement_figure(ideal, None, ENTROPY, 2, tokens_for("light"), cursor=0)
    _ax, line, ring, *_ = fig._qcs_curve
    assert list(line.get_xdata()) == [0, 0]
    set_curve_cursor(fig, 2)
    assert list(line.get_xdata()) == [2, 2] and line.get_visible()
    assert np.allclose(ring.get_offsets(), [[2, 1.0]])  # 圓圈在曲線上那一點（Bell 之後 S = 1）
    set_curve_cursor(fig, None)
    assert not line.get_visible() and len(ring.get_offsets()) == 0


def test_click_snaps_to_the_nearest_step() -> None:
    ideal, _ = bell_curves(noisy=False)
    fig = entanglement_figure(ideal, None, ENTROPY, 2, tokens_for("light"))
    assert curve_step_at(fig, 1.4) == 1 and curve_step_at(fig, 1.6) == 2
    assert curve_step_at(fig, -5) == 0 and curve_step_at(fig, 99) == 2
    assert curve_step_at(fig, None) is None and curve_step_at(fig, float("nan")) is None


def test_pure_only_curve_has_no_mixed_legend() -> None:
    ideal, _ = bell_curves(noisy=False)
    fig = entanglement_figure(
        ideal, None, ENTROPY, 2, tokens_for("light"), labels={"ideal": "ideal", "mixed": "mixed"}
    )
    assert "mixed" not in fig.axes[0].get_legend_handles_labels()[1]


# ── 圖很矮的時候 ───────────────────────────────────────
LABELS = {
    "ideal": "理想", "noisy": "含雜訊", "x": "步驟", "y": "S(ρ_A)（位元）", "mixed": "空心點＝混態",
}  # fmt: skip


def drawn_at(width: float, height: float, fig=None):
    """圖畫成這個大小（吋；100 dpi，和螢幕上的畫布一樣）。"""
    if fig is None:
        ideal, noisy = bell_curves(noisy=True)
        fig = entanglement_figure(
            ideal, noisy, ENTROPY, 2, tokens_for("light"), cursor=1, labels=LABELS
        )
    fig.set_size_inches(width, height)
    curve_relayout(fig)
    FigureCanvasAgg(fig).draw()
    return fig


@pytest.mark.parametrize("width", [4.2, 5.3])
def test_a_short_chart_gives_its_height_to_the_curve(width: float) -> None:
    """1280×720 的逐步檢視只看得到約 90 px 高的曲線。軸名稱與三排圖例照放，繪圖區只剩 16 px，
    縱軸名稱還會超出圖外。"""
    fig = drawn_at(width, 0.92)
    ax = fig.axes[0]
    assert ax.bbox.height >= 45
    legend = ax.get_legend().get_window_extent()
    assert legend.y0 >= ax.bbox.y1 - 1  # 不蓋在曲線上
    for box in (legend, ax.get_tightbbox()):
        assert box.x0 >= -1 and box.y0 >= -1
        assert box.x1 <= fig.bbox.x1 + 1 and box.y1 <= fig.bbox.y1 + 1


def test_axis_names_return_when_the_chart_is_tall_again() -> None:
    fig = drawn_at(5.3, 3.0, drawn_at(5.3, 0.92))
    ax = fig.axes[0]
    assert ax.xaxis.label.get_visible() and ax.yaxis.label.get_visible()
    legend = ax.get_legend().get_window_extent()
    assert legend.y1 <= ax.bbox.y1 and legend.height > legend.width / 3  # 回到圖裡，一項一行
