"""相位顏色：相位 0 是主題的強調色，其他相位沿色相環轉；圖與色環用同一個函式。"""

from __future__ import annotations

import colorsys
import math

import pytest
from matplotlib.colors import to_rgb

from qcs.core.viz import phase_color

ACCENT = "#b794f6"


def hue(rgb) -> float:
    return colorsys.rgb_to_hls(*rgb)[0]


def test_phase_zero_is_exactly_the_accent() -> None:
    assert phase_color(0.0, ACCENT) == pytest.approx(to_rgb(ACCENT), abs=1e-9)


def test_phase_is_periodic() -> None:
    assert phase_color(2 * math.pi, ACCENT) == pytest.approx(phase_color(0.0, ACCENT), abs=1e-9)
    assert phase_color(-math.pi, ACCENT) == pytest.approx(phase_color(math.pi, ACCENT), abs=1e-9)


def test_hue_advances_with_the_phase_and_lightness_stays() -> None:
    h0 = hue(phase_color(0.0, ACCENT))
    for phase, fraction in [(math.pi / 2, 0.25), (math.pi, 0.5), (3 * math.pi / 2, 0.75)]:
        color = phase_color(phase, ACCENT)
        assert (hue(color) - h0) % 1.0 == pytest.approx(fraction, abs=1e-6)
        assert colorsys.rgb_to_hls(*color)[1] == pytest.approx(
            colorsys.rgb_to_hls(*to_rgb(ACCENT))[1], abs=1e-6
        )  # 亮度不變：每個相位同樣清楚，不會有一個相位特別暗


def test_opposite_phases_look_different() -> None:
    assert phase_color(0.0, ACCENT) != pytest.approx(phase_color(math.pi, ACCENT), abs=0.1)


def test_a_grey_accent_still_shows_phase() -> None:
    """高對比主題的強調色是灰（白）色：只轉色相看不出差別，要換成有顏色的。"""
    colours = {tuple(round(c, 2) for c in phase_color(p, "#ffffff")) for p in (0.0, 2.0, 4.0)}
    assert len(colours) == 3
