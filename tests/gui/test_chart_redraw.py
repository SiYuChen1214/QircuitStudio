"""圖表重畫的成本：同樣的字型不要每排一段字就重查一次，動畫中的圖不要每格整張重畫。"""

from __future__ import annotations

import sys

import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.font_manager import fontManager
from matplotlib.ft2font import FT2Font
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

from qcs.app.style.tokens import build_tokens
from qcs.core.viz import (
    bloch_figure,
    bloch_moving_artists,
    histogram_dots_figure,
    histogram_figure,
    set_bloch_arrow,
)
from qcs.gui.docking.splitter_glide import SplitterGlide
from qcs.gui.widgets.mpl_view import FigureView
from tests.gui.test_inspector_polish import ready_panel

pytestmark = pytest.mark.gui

TOKENS = build_tokens("light")
SERIES = {"理想": {"000": 0.5, "111": 0.5}, "含雜訊": {"000": 0.46, "111": 0.45, "001": 0.09}}


def pixels(canvas) -> np.ndarray:
    canvas.draw()
    return np.asarray(canvas.buffer_rgba()).copy()


@pytest.mark.parametrize("make", [histogram_dots_figure, histogram_figure])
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
    view.set_figure(histogram_dots_figure(SERIES, 3, TOKENS, size=(6, 3.4)))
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


# ── 面板滑動時（畫布最大化、換版面比例）：先用原本的圖，停下來才重畫 ─────────
class _Gliding:
    """分割器下半部放一張直方圖。滑動由測試一格一格推進。"""

    def __init__(self, ctx, qtbot, monkeypatch) -> None:
        ctx.settings.set("appearance.motion", "on")
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        qtbot.addWidget(self.splitter)
        self.view = FigureView()
        self.view.set_figure(histogram_dots_figure(SERIES, 3, TOKENS))
        self.splitter.addWidget(QWidget())
        self.splitter.addWidget(self.view)
        self.splitter.resize(620, 700)
        self.splitter.setSizes([450, 250])
        self.splitter.show()
        qtbot.waitExposed(self.splitter)
        self.canvas = self.view.canvas
        self.picture()
        self.drawn: list[int] = []  # 每次整張重畫時，圖的高度（像素）
        draw = type(self.canvas).draw

        def counted(canvas) -> None:
            self.drawn.append(round(canvas.figure.bbox.height))
            draw(canvas)

        monkeypatch.setattr(type(self.canvas), "draw", counted)
        self.glide = SplitterGlide(ctx, self.splitter)

    def picture(self) -> np.ndarray:
        image = self.canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        return np.asarray(image.constBits()).reshape(image.height(), image.width(), 4).copy()

    def slide(self, sizes: list[int], until: float = 1.0) -> None:
        """滑向 sizes，走到 until（1＝走完）為止。"""
        self.glide.to(sizes)
        spring = self.glide._spring
        while spring.running and spring.value < until:
            spring._spring.step(1 / 60)
            spring.changed.emit(spring.value)
            if spring._spring.settled:
                spring._timer.stop()
            if not self.canvas.visibleRegion().isEmpty():  # 看不到的 Qt 不會畫，這裡也不能替它畫
                self.picture()

    def finished(self) -> bool:
        return not self.canvas._ticker.running


@pytest.fixture
def gliding(ctx, qtbot, monkeypatch) -> _Gliding:
    return _Gliding(ctx, qtbot, monkeypatch)


def test_a_gliding_chart_is_drawn_once_when_it_stops(gliding, qtbot) -> None:
    """整張重畫一次約 50 毫秒。以前滑動的每一格都重畫，畫面一秒只剩十幾格。"""
    gliding.slide([200, 500], until=0.9)
    assert gliding.canvas.height() > 400 and gliding.drawn == []
    gliding.slide([200, 500])
    qtbot.waitUntil(gliding.finished, timeout=3000)
    assert gliding.drawn == [gliding.canvas.height()]


def test_a_growing_chart_keeps_its_picture_while_it_glides(gliding) -> None:
    """不拉長、不變空白：原本的圖原樣留在正中間。"""
    before = gliding.picture()
    gliding.slide([200, 500], until=0.6)
    during = gliding.picture()
    room = during.shape[0] - before.shape[0]
    assert room > 80
    np.testing.assert_array_equal(during[room // 2 : room // 2 + before.shape[0]], before)


def test_a_shrinking_chart_stays_whole_while_it_glides(gliding) -> None:
    """面板變矮時整張縮小，不是把橫軸切掉。"""
    before = gliding.picture()
    gliding.slide([600, 100], until=0.6)
    during = gliding.picture()
    assert during.shape[0] < before.shape[0] - 80

    def ink(picture: np.ndarray) -> np.ndarray:
        rows = (picture != picture[0, 0]).any(axis=2).any(axis=1)
        return np.flatnonzero(rows) / len(rows)  # 有東西的列，換算成整張圖的比例

    assert ink(during)[[0, -1]] == pytest.approx(ink(before)[[0, -1]], abs=0.03)


def test_the_chart_ends_up_exactly_as_if_it_had_jumped(gliding, qtbot) -> None:
    gliding.slide([200, 500])
    qtbot.waitUntil(gliding.finished, timeout=3000)
    glided = gliding.picture()
    gliding.canvas.draw()
    np.testing.assert_array_equal(gliding.picture(), glided)


def test_gliding_back_to_the_same_size_draws_nothing(gliding, qtbot) -> None:
    sizes = gliding.splitter.sizes()
    gliding.slide([200, 500], until=0.5)
    gliding.slide(sizes)
    qtbot.waitUntil(gliding.finished, timeout=3000)
    assert gliding.drawn == []


def test_gliding_again_during_the_fade_starts_from_the_new_picture(gliding, qtbot) -> None:
    gliding.slide([200, 500])
    qtbot.waitUntil(lambda: gliding.drawn != [], timeout=3000)
    assert not gliding.finished()  # 照新的大小畫好了，舊圖還在淡出
    big = gliding.canvas._picture().copy()
    gliding.slide([450, 250], until=0.3)
    assert gliding.canvas._still == big


@pytest.mark.parametrize("what", ["hidden", "moved elsewhere"])
def test_a_chart_taken_away_mid_glide_still_gets_its_final_size(gliding, qtbot, what) -> None:
    """滑到一半換了分頁，或 QtAds 重排版面把它移到別的地方：不能停在舊的大小。"""
    gliding.slide([200, 500], until=0.5)
    if what == "hidden":
        gliding.view.hide()
        qtbot.waitUntil(gliding.finished, timeout=3000)  # 看不到就不用一直等
        gliding.slide([200, 500])
        gliding.view.show()
    else:
        other = QWidget()
        qtbot.addWidget(other)
        other.resize(500, 380)
        QVBoxLayout(other).addWidget(gliding.view)
        other.show()
    qtbot.waitUntil(lambda: gliding.drawn != [] and gliding.finished(), timeout=3000)
    assert gliding.drawn[-1] == gliding.canvas.height() == round(gliding.view.figure.bbox.height)


def test_a_chart_squeezed_out_of_sight_does_not_keep_a_timer_running(gliding, qtbot) -> None:
    """「畫布最大化」時結果區只剩一條，圖表整個在可見範圍外、收不到繪圖事件：不能一直等下去。
    滑回來時圖要在，而且大小正確。"""
    panel, sizes = QWidget(), gliding.splitter.sizes()
    chart = gliding.view
    gliding.splitter.replaceWidget(1, panel)  # 和停靠面板一樣：面板比看得到的範圍高，超出的被裁掉
    panel.setMinimumHeight(20)
    chart.setParent(panel)
    chart.setGeometry(0, 40, 600, 200)
    panel.show()
    chart.show()
    gliding.splitter.setSizes(sizes)
    gliding.picture()

    panel.resizeEvent = lambda e: chart.resize(600, max(140, e.size().height() - 40))
    gliding.slide([700, 0])
    assert panel.height() <= 40 and gliding.canvas.visibleRegion().isEmpty()
    qtbot.waitUntil(gliding.finished, timeout=2000)
    gliding.slide([200, 500])
    qtbot.waitUntil(gliding.finished, timeout=3000)
    assert gliding.canvas.height() > 300
    assert gliding.canvas.height() == round(gliding.view.figure.bbox.height)


def test_a_new_canvas_does_not_load_the_math_glyphs_again(qtbot, monkeypatch) -> None:
    """換一張圖就重新解析 |0⟩ 標籤的話，字形會一直堆在字型物件上（issue #73）。"""
    first = shown_spheres(qtbot)
    first.canvas.draw()
    loaded: list[int] = []
    load = FT2Font.load_glyph

    def counted(font, *args, **kwargs):
        if sys._getframe(1).f_code.co_filename.endswith("_mathtext.py"):
            loaded.append(1)
        return load(font, *args, **kwargs)

    monkeypatch.setattr(FT2Font, "load_glyph", counted)
    second = shown_spheres(qtbot)
    second.canvas.draw()
    assert not loaded
