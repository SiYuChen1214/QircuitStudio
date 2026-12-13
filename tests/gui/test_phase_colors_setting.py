"""相位配色：跟隨主題（預設）或固定色環。實測：同一個 150° 在 Studio 淺色是紅色，切到 Clay 淺色變成青綠色。"""

from __future__ import annotations

import math

import pytest

from qcs.core.viz import phase_base, phase_color
from qcs.gui.export import export_tokens

pytestmark = pytest.mark.gui

ANGLE = math.radians(150)


def color_at(gui, theme: str, mode: str) -> tuple[float, float, float]:
    gui.ctx.settings.set("appearance.phase_colors", mode)
    gui.ctx.settings.set("appearance.theme", theme)
    return phase_color(ANGLE, phase_base(gui.theme.tokens))


def test_default_follows_the_theme_so_the_same_angle_changes_color(gui) -> None:
    assert gui.ctx.settings.get("appearance.phase_colors") == "theme"
    studio = color_at(gui, "studio-light", "theme")
    claude = color_at(gui, "clay-light", "theme")
    assert studio != claude  # 預設行為不變：相位 0 是主題的強調色


def test_fixed_ring_gives_the_same_color_in_every_theme(gui) -> None:
    colors = {
        theme: color_at(gui, theme, "fixed")
        for theme in (
            "studio-light",
            "studio-dark",
            "clay-light",
            "emerald-dark",
            "mono-dark",
            "paper",
        )
    }
    assert len(set(colors.values())) == 1, colors
    assert gui.theme.tokens["color.phase0"]  # 固定時有值


def test_phase_zero_in_fixed_mode_is_the_fixed_color_not_the_accent(gui) -> None:
    gui.ctx.settings.set("appearance.phase_colors", "fixed")
    gui.ctx.settings.set("appearance.theme", "clay-light")
    tokens = gui.theme.tokens
    assert phase_base(tokens) == tokens["color.phase0"] != tokens["color.accent"]


def test_theme_mode_leaves_phase0_empty_and_uses_the_accent(gui) -> None:
    gui.ctx.settings.set("appearance.phase_colors", "theme")
    assert gui.theme.tokens["color.phase0"] == ""
    assert phase_base(gui.theme.tokens) == gui.theme.tokens["color.accent"]


def test_exported_figures_follow_the_setting_too(gui) -> None:
    gui.ctx.settings.set("appearance.phase_colors", "fixed")
    fixed = export_tokens(gui.ctx, "paper")
    assert phase_base(fixed) == fixed["color.phase0"]
    gui.ctx.settings.set("appearance.phase_colors", "theme")
    assert not export_tokens(gui.ctx, "paper").get("color.phase0")


def test_the_state_vector_bars_and_the_wheel_change_with_the_setting(gui) -> None:
    import numpy as np

    from qcs.core.viz import statevector_figure

    vector = np.array([1, 0, 0, np.exp(1j * ANGLE)]) / math.sqrt(2)
    gui.ctx.settings.set("appearance.phase_colors", "fixed")
    gui.ctx.settings.set("appearance.theme", "studio-light")
    a = statevector_figure(vector, gui.theme.tokens)
    gui.ctx.settings.set("appearance.theme", "clay-light")
    b = statevector_figure(vector, gui.theme.tokens)

    def bar_colors(fig):
        return [tuple(round(c, 4) for c in p.get_facecolor()[:3]) for p in fig.axes[0].patches[:4]]

    assert bar_colors(a) == bar_colors(b)  # 固定色環：換主題顏色不變


def test_dialog_has_the_phase_colors_row_and_reset_restores_the_default(gui, qtbot) -> None:
    from qcs.gui.dialogs.appearance_dialog import AppearanceDialog

    dialog = AppearanceDialog(gui.ctx, gui.window)
    qtbot.addWidget(dialog)
    dialog.phase_colors._buttons["fixed"].click()
    assert gui.ctx.settings.get("appearance.phase_colors") == "theme"
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.phase_colors") == "fixed"
    dialog.reset_all(confirm=False)
    assert gui.ctx.settings.get("appearance.phase_colors") == "fixed"
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.phase_colors") == "theme"
    assert dialog.phase_colors.value == "theme"
