"""蘋果形式的滑桿：按下去立刻放大、吸到刻度彈一下、動態關閉時也能用、所有可拉動的條共用同一套畫法。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt

from qcs.gui.widgets.apple_slider import PRESS_GROW, AppleSlider
from qcs.gui.widgets.hue_orbit import HueOrbit
from qcs.gui.widgets.notch_slider import NotchSlider
from qcs.gui.widgets.step_track import StepTrack

pytestmark = pytest.mark.gui


def motion(gui, mode: str) -> None:
    gui.ctx.settings.set("appearance.motion", mode)


def make(gui, qtbot, cls=AppleSlider, **kw):
    slider = cls(gui.ctx, **kw)
    qtbot.addWidget(slider)
    if cls is not NotchSlider:  # 刻度滑桿自己有 0～2000 的範圍
        slider.setRange(0, 10)
    slider.resize(300, slider.height())
    slider.show()
    return slider


def point(slider: AppleSlider, fraction: float) -> QPoint:
    return QPoint(round(slider.x_of_fraction(fraction)), slider.height() // 2)


def test_pressing_enlarges_the_thumb_at_once_and_releasing_shrinks_it(gui, qtbot) -> None:
    motion(gui, "off")  # 動態關閉：沒有過渡，但按下去仍然放大
    slider = make(gui, qtbot)
    assert slider.thumb_scale() == pytest.approx(1.0)
    qtbot.mousePress(slider, Qt.MouseButton.LeftButton, pos=point(slider, 0.5))
    assert slider.is_pressed()
    assert slider.thumb_scale() == pytest.approx(1.0 + PRESS_GROW)
    qtbot.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=point(slider, 0.5))
    assert not slider.is_pressed()
    assert slider.thumb_scale() == pytest.approx(1.0)


def test_the_thumb_follows_the_pointer_one_to_one(gui, qtbot) -> None:
    slider = make(gui, qtbot)
    qtbot.mousePress(slider, Qt.MouseButton.LeftButton, pos=point(slider, 0.0))
    assert slider.value() == 0
    for fraction in (0.3, 0.6, 1.0):
        qtbot.mouseMove(slider, point(slider, fraction))
        assert slider.value() == round(fraction * 10)
    qtbot.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=point(slider, 1.0))


def test_the_thumb_is_a_big_capsule_and_the_track_is_thin(gui, qtbot) -> None:
    from qcs.gui.widgets.apple_slider import THUMB_R, THUMB_W, TRACK_H

    slider = make(gui, qtbot)
    assert TRACK_H <= 4 and THUMB_R * 2 == 18 and THUMB_W == 26
    assert THUMB_W > THUMB_R * 2 * 1.4  # 膠囊形：明顯比高寬
    assert slider.height() >= THUMB_R * 2  # 圓鈕放大也不會被切掉
    left, right = slider.track_span()
    assert left >= THUMB_W / 2 and slider.width() - right >= THUMB_W / 2  # 膠囊貼邊也不會被切掉


def test_snapping_onto_a_notch_kicks_the_thumb_only_while_dragging_in(gui, qtbot) -> None:
    motion(gui, "on")
    slider = make(gui, qtbot, NotchSlider, low=0.0, high=1.0, notch=0.25)
    kicks: list[int] = []
    original = slider.kick
    slider.kick = lambda: (kicks.append(1), original())[1]  # type: ignore[method-assign]
    slider.set_value_float(0.5)  # 程式設定到刻度上：不彈
    assert kicks == []
    qtbot.mousePress(slider, Qt.MouseButton.LeftButton, pos=point(slider, 0.1))
    n = len(kicks)
    qtbot.mouseMove(slider, point(slider, 0.74))  # 走進 0.75 的吸附範圍
    assert len(kicks) > n
    qtbot.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=point(slider, 0.74))


def test_a_notch_slider_marks_its_notches_on_the_track(gui, qtbot) -> None:
    slider = make(gui, qtbot, NotchSlider, low=0.0, high=1.0, notch=0.25, major_every=2)
    marks = slider.mark_fractions()
    assert [round(f, 3) for f, _ in marks] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert [major for _, major in marks] == [True, False, True, False, True]


def test_a_dense_step_track_draws_only_some_marks_and_keeps_the_ends(gui, qtbot) -> None:
    track = make(gui, qtbot, StepTrack)
    track.setRange(0, 200)  # 300 px 排不下 201 個圓點
    marks = track.mark_fractions()
    assert len(marks) == 201
    majors = [i for i, (_f, major) in enumerate(marks) if major]
    assert len(majors) < 60 and majors[0] == 0


def test_the_step_track_and_notch_slider_share_the_apple_painting(gui, qtbot) -> None:
    assert issubclass(StepTrack, AppleSlider) and issubclass(NotchSlider, AppleSlider)
    assert make(gui, qtbot, StepTrack).objectName() == "InspectSlider"
    assert make(gui, qtbot, NotchSlider).objectName() == "NotchSlider"


def test_the_hue_orbit_handle_enlarges_when_pressed(gui, qtbot) -> None:
    motion(gui, "off")
    orbit = HueOrbit("#b48cff", gui.ctx)
    qtbot.addWidget(orbit)
    orbit.show()
    assert orbit.thumb_scale() == pytest.approx(1.0)
    pos = orbit._handle_pos().toPoint()
    qtbot.mousePress(orbit, Qt.MouseButton.LeftButton, pos=pos)
    assert orbit.thumb_scale() == pytest.approx(1.0 + PRESS_GROW)
    qtbot.mouseRelease(orbit, Qt.MouseButton.LeftButton, pos=pos)
    assert orbit.thumb_scale() == pytest.approx(1.0)


def test_the_appearance_radius_slider_is_an_apple_slider(gui, qtbot) -> None:
    from qcs.gui.dialogs.appearance_dialog import AppearanceDialog

    dialog = AppearanceDialog(gui.ctx, gui.window)
    qtbot.addWidget(dialog)
    assert isinstance(dialog.radius, AppleSlider)
    assert not dialog.radius.isEnabled()
    dialog.radius_follow_theme.setChecked(False)
    dialog.radius.setValue(6)
    assert gui.ctx.settings.get("appearance.radius") != 6
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.radius") == 6


def test_progress_bars_are_as_thin_as_the_slider_track() -> None:
    from pathlib import Path

    import qcs.gui.theme as theme_pkg

    qss = (Path(theme_pkg.__file__).parent / "base.qss.tpl").read_text(encoding="utf-8")
    block = qss[qss.index("QProgressBar {") :].split("\n}")[0]
    assert "max-height: {{slider.track}}px" in block
    # 權杖的值要和滑桿自己畫的軌道一樣粗
    from qcs.app.style.tokens import build_tokens
    from qcs.gui.widgets.apple_slider import TRACK_H

    assert build_tokens("dark")["slider.track"] == TRACK_H
