"""圖表重畫的成本：同樣的字型不要每排一段字就重查一次，動畫中的圖不要每格整張重畫。"""

from __future__ import annotations

from functools import partial

import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.font_manager import fontManager

from qcs.app.style.tokens import build_tokens
from qcs.core.viz import (
    bloch_figure,
    bloch_moving_artists,
    histogram_dots_figure,
    histogram_figure,
    set_bloch_arrow,
)
from qcs.gui.widgets.mpl_view import FigureView
from tests.gui.test_inspector_polish import ready_panel

pytestmark = pytest.mark.gui

TOKENS = build_tokens("light")
SERIES = {"理想": {"000": 0.5, "111": 0.5}, "含雜訊": {"000": 0.46, "111": 0.45, "001": 0.09}}


def pixels(canvas) -> np.ndarray:
    canvas.draw()
    return np.asarray(canvas.buffer_rgba()).copy()


@pytest.mark.parametrize("make", [partial(histogram_dots_figure, legend=True), histogram_figure])
def test_the_chart_canvas_draws_exactly_what_matplotlib_draws(qtbot, make) -> None:
    def figure():
        fig = make(SERIES, 3, TOKENS, title="Z 基底", size=(6, 3.4))
        fig.patch.set_alpha(0)
        for ax in fig.axes:
            ax.patch.set_alpha(0)
        return fig

    view = FigureView()
    qtbot.addWidget(view)
    view.set_figure(figure())
    view.figure.set_size_inches(6, 3.4)
    plain = pixels(FigureCanvasAgg(figure()))
    np.testing.assert_array_equal(pixels(view.canvas), plain)


def test_redrawing_a_chart_does_not_look_up_the_same_font_for_every_label(qtbot, monkeypatch):
    view = FigureView()
    qtbot.addWidget(view)
    view.set_figure(histogram_dots_figure(SERIES, 3, TOKENS, size=(6, 3.4), legend=True))
    view.canvas.draw()
    looked_up = []
    find = fontManager._find_fonts_by_props
    monkeypatch.setattr(
        fontManager, "_find_fonts_by_props", lambda *a, **k: looked_up.append(a) or find(*a, **k)
    )
    view.canvas.draw()
    texts = sum(1 for ax in view.figure.axes for _ in ax.texts)
    assert texts > 5
    assert len(looked_up) <= 3 * texts  # 畫字本身要用字型；排版時每段字不必再各查好幾次


# ── 動畫中的箭頭：只重畫會動的東西 ─────────────────────────
def shown_spheres(qtbot) -> FigureView:
    view = FigureView()
    qtbot.addWidget(view)
    view.resize(620, 360)
    view.set_figure(bloch_figure([(0, 0, 1), (0.6, 0, 0.8)], TOKENS))
    view.show()
    qtbot.waitExposed(view)
    return view


def point_arrow(view: FigureView, angle: float) -> None:
    set_bloch_arrow(view.figure, 0, (np.sin(angle), 0.2, np.cos(angle)))


def moving_frame(view: FigureView, angle: float) -> np.ndarray:
    point_arrow(view, angle)
    view.canvas.draw_moving(lambda: bloch_moving_artists(view.figure))
    return np.asarray(view.canvas.buffer_rgba()).copy()


def test_every_frame_of_a_moving_arrow_looks_like_a_full_redraw(qtbot) -> None:
    view = shown_spheres(qtbot)
    angles = (0.0, 0.4, 1.1, 2.5)
    frames = [moving_frame(view, angle) for angle in angles]
    for angle, frame in zip(angles, frames, strict=True):
        point_arrow(view, angle)
        np.testing.assert_array_equal(frame, pixels(view.canvas))


def test_moving_an_arrow_draws_the_spheres_only_once(qtbot, monkeypatch) -> None:
    view = shown_spheres(qtbot)
    body = view.figure.axes[0].collections[0]
    drawn = []
    draw = body.draw
    monkeypatch.setattr(body, "draw", lambda renderer: drawn.append(1) or draw(renderer))
    for angle in (0.1, 0.2, 0.3, 0.4, 0.5):
        moving_frame(view, angle)
    assert len(drawn) == 1


# 放大而不是縮小：很小的圖，球頂的 |0⟩ 會碰到上面的 |r| 文字，兩者先後不同，反鋸齒會差幾個像素
@pytest.mark.parametrize(
    "change", [lambda view: view.set_view(10.0, 80.0), lambda view: view.resize(760, 460)]
)
def test_a_change_during_the_animation_is_not_hidden_by_the_old_backdrop(qtbot, change) -> None:
    view = shown_spheres(qtbot)
    moving_frame(view, 0.3)
    change(view)
    moving_frame(view, 0.6)
    qtbot.wait(30)  # 排定的完整重畫
    frame = moving_frame(view, 0.9)
    np.testing.assert_array_equal(frame, pixels(view.canvas))


def test_a_canvas_squeezed_flat_skips_the_frame_instead_of_failing(qtbot) -> None:
    """面板被壓到最扁時，畫布還算看得見、高度卻是 0，而動畫的計時器照樣會來要下一格。"""
    view = shown_spheres(qtbot)
    moving_frame(view, 0.3)
    size = view.canvas.size()
    view.canvas.resize(size.width(), 0)
    qtbot.wait(30)  # 改大小時排定的重畫，Matplotlib 自己會略過；出錯的是之後的每一格
    point_arrow(view, 0.6)
    view.canvas.draw_moving(lambda: bloch_moving_artists(view.figure))
    view.canvas.resize(size)
    qtbot.wait(30)
    frame = moving_frame(view, 0.9)
    np.testing.assert_array_equal(frame, pixels(view.canvas))


def test_the_arrow_animation_redraws_the_spheres_only_at_both_ends(gui, qtbot, monkeypatch):
    gui.ctx.settings.set("appearance.motion", "on")
    panel = ready_panel(gui, qtbot)
    panel.insp.set_step(1)
    qtbot.waitUntil(lambda: not panel._spring_timer.isActive(), timeout=5000)
    qtbot.wait(30)
    fig, full, ticks = panel.figure.figure, [], []
    draw = fig.draw
    monkeypatch.setattr(fig, "draw", lambda renderer: full.append(1) or draw(renderer))
    panel._spring_timer.timeout.connect(lambda: ticks.append(1))
    panel.insp.set_step(2)
    qtbot.waitUntil(lambda: bool(ticks) and not panel._spring_timer.isActive(), timeout=5000)
    qtbot.wait(30)
    assert panel.figure.figure is fig
    assert len(ticks) >= 5
    assert len(full) <= 2
