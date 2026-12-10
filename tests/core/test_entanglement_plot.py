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
