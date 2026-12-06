"""布洛赫球原地更新（update_bloch_figure）：結果必須和全新建立的圖逐像素相同。"""

from __future__ import annotations

import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg

from qcs.app.style.tokens import build_tokens
from qcs.core.analysis import bloch_vectors
from qcs.core.viz import BlochOptions, bloch_figure, bloch_relayout, update_bloch_figure

S = 1 / np.sqrt(2)
TOKENS = build_tokens("dark")

STATES = {
    "plus_zero": np.array([S, S, 0, 0], dtype=complex),  # q0 = |+⟩、q1 = |0⟩：都有箭頭
    "bell": np.array([S, 0, 0, S], dtype=complex),  # 兩個位元都是零向量：沒有箭頭
    "one_i": np.array([0, 0, S, 1j * S], dtype=complex),  # q0 = |-i⟩ 方向、q1 = |1⟩
    "partial": np.array([np.cos(0.3), 0, 0, np.sin(0.3)], dtype=complex),  # 混合態：短箭頭
}


def render(fig) -> np.ndarray:
    canvas = FigureCanvasAgg(fig)
    fig.set_size_inches(8, 4)
    bloch_relayout(fig)
    canvas.draw()
    return np.asarray(canvas.buffer_rgba()).copy()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("plus_zero", "one_i"),  # 箭頭換方向
        ("plus_zero", "bell"),  # 有箭頭 → 沒箭頭
        ("bell", "plus_zero"),  # 沒箭頭 → 有箭頭
        ("one_i", "partial"),  # 純態 → 混合態
    ],
)
def test_updating_in_place_draws_exactly_the_same_as_rebuilding(before, after) -> None:
    updated = bloch_figure(bloch_vectors(STATES[before]), TOKENS, view=(25.0, -40.0))
    assert update_bloch_figure(updated, bloch_vectors(STATES[after]), TOKENS)
    fresh = bloch_figure(bloch_vectors(STATES[after]), TOKENS, view=(25.0, -40.0))
    assert np.array_equal(render(updated), render(fresh))


def test_the_hover_data_follows_the_update() -> None:
    fig = bloch_figure(bloch_vectors(STATES["plus_zero"]), TOKENS)
    update_bloch_figure(fig, bloch_vectors(STATES["bell"]), TOKENS)
    assert all(s.info.radius < 1e-9 for s in fig._qcs_bloch)  # 懸停卡片讀的是這份資料
    assert all(s.arrow is None for s in fig._qcs_bloch)


@pytest.mark.parametrize(
    "change",
    ["more_qubits", "options", "theme", "labels"],
)
def test_a_structural_change_is_refused_so_the_caller_rebuilds(change) -> None:
    fig = bloch_figure(bloch_vectors(STATES["plus_zero"]), TOKENS)
    vectors = bloch_vectors(STATES["bell"])
    kwargs: dict = {}
    tokens = TOKENS
    if change == "more_qubits":
        vectors = bloch_vectors(np.array([1, 0, 0, 0, 0, 0, 0, 0], dtype=complex))
    elif change == "options":
        kwargs["options"] = BlochOptions(grid=False)
    elif change == "theme":
        tokens = build_tokens("light")
    else:
        kwargs["labels"] = {"qubit": "Q{k}"}
    assert not update_bloch_figure(fig, vectors, tokens, **kwargs)


def test_the_view_is_kept_when_updating() -> None:
    fig = bloch_figure(bloch_vectors(STATES["plus_zero"]), TOKENS, view=(10.0, 70.0), roll=15.0)
    update_bloch_figure(fig, bloch_vectors(STATES["one_i"]), TOKENS)
    ax = fig._qcs_bloch[0].ax
    assert (ax.elev, ax.azim, ax.roll) == (10.0, 70.0, 15.0)
