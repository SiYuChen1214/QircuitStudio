"""布洛赫球面板：版面、顯示開關、視角預設、懸停資訊、重設按鈕、相位色環。"""

from __future__ import annotations

import json
import math
import types

import numpy as np
import pytest
from PySide6.QtCore import Qt

from qcs.core.viz import BLOCH_DEFAULT_VIEW, bloch_view
from qcs.gui.commands.palette import rank_commands
from qcs.gui.panels.results import BlochPanel
from qcs.gui.widgets.mpl_view import FigureView
from tests.core.test_bloch import _overlaps, _text_boxes

pytestmark = pytest.mark.gui

S = 1 / np.sqrt(2)
BELL = np.array([S, 0, 0, S], dtype=complex)
PLUS_ZERO = np.array([S, S, 0, 0], dtype=complex)  # q0 = |+>，q1 = |0>
PARTIAL = np.array([np.cos(0.3), 0, 0, np.sin(0.3)], dtype=complex)


@pytest.fixture(name="panel")
def standalone_bloch_panel(themed, qtbot) -> BlochPanel:
    """只測圖和滑鼠互動時，單獨建立實際面板。命令與停駐行為仍走主視窗。"""
    themed.ctx.settings.set("appearance.motion", "off")
    panel = BlochPanel(themed.ctx)
    qtbot.addWidget(panel)
    panel.resize(900, 540)
    panel.show()
    return panel


def set_state(panel: BlochPanel, statevector) -> None:
    panel.ctx.results.statevector = statevector
    panel.refresh()
    panel.figure.figure.set_size_inches(8, 4)  # 夠大：θ φ 與 |r| 都顯示，不會被自動收起
    fire_resize(panel)


def bloch_panel(gui, statevector) -> BlochPanel:
    panel = gui.window.docking.docks["results.bloch"].widget()
    set_state(panel, statevector)
    return panel


def axes_of(panel):
    return panel.figure.figure.axes


def fire_resize(panel) -> None:
    """送出和視窗縮放一樣的 matplotlib 事件（圖的大小要先自己改好）。"""
    from matplotlib.backend_bases import ResizeEvent

    ResizeEvent("resize_event", panel.figure.canvas)._process()


def views(panel) -> set[tuple[float, float]]:
    return {(round(ax.elev, 6), round(ax.azim, 6)) for ax in axes_of(panel)}


# ── 原有：重設按鈕與色環 ─────────────────────────────────
def test_bloch_panel_has_reset_and_wheel_and_reset_restores_view(gui, qtbot) -> None:
    panel = gui.window.docking.docks["results.bloch"].widget()
    assert panel.wheel is not None and panel.reset_button is not None
    gui.ctx.results.statevector = np.array([1, 0], dtype=complex)
    panel.refresh()
    ax = panel.figure.figure.axes[0]
    ax.view_init(elev=10, azim=10)
    panel.reset_button.click()
    assert (ax.elev, ax.azim) == FigureView.DEFAULT_VIEW == BLOCH_DEFAULT_VIEW


# ── 版面：名稱、|r|、θ φ，文字用翻譯 ─────────────────
def test_each_sphere_has_header_and_footer_in_chinese(panel) -> None:
    set_state(panel, PLUS_ZERO)
    q0, q1 = panel.figure.figure._qcs_bloch
    assert (q0.name.get_text(), q1.name.get_text()) == ("q[0]", "q[1]")
    assert q0.radius.get_text() == "|r| = 1.000"
    assert q0.theta.get_text() == "θ = 90.0°" and q0.phi.get_text() == "φ = 0.0°"
    assert (
        q1.theta.get_text() == "θ = 0.0°" and q1.phi.get_text() == "φ = —"
    )  # |0> 在極點：沒有方位角


def test_bell_state_spheres_are_maximally_mixed(panel) -> None:
    """糾纏態：整體是純態，但每個位元單獨看是 I/2，向量在球心、沒有箭頭、純度 1/2。"""
    set_state(panel, BELL)
    for k, sphere in enumerate(panel.figure.figure._qcs_bloch):
        assert sphere.info.radius == pytest.approx(0.0, abs=1e-12)
        assert sphere.radius.get_text() == "|r| = 0.000"
        assert sphere.theta.get_text() == "θ = —" and sphere.phi.get_text() == "φ = —"
        ax = axes_of(panel)[k]
        assert not [c for c in ax.collections if c.get_zorder() == 8]  # 沒有箭頭


def test_partially_entangled_state_is_inside_the_sphere(panel) -> None:
    set_state(panel, PARTIAL)
    for sphere in panel.figure.figure._qcs_bloch:
        assert 0.0 < sphere.info.radius < 1.0 and 0.5 < sphere.info.purity < 1.0


def test_text_never_overlaps_in_the_real_panel_after_resizing(gui) -> None:
    """原本最明顯的問題：|1⟩ 與底部文字重疊。面板縮放後要重新排版。"""
    panel = bloch_panel(gui, np.kron(PLUS_ZERO, [1, 0]).astype(complex))  # 3 個位元
    fig = panel.figure.figure
    for w, h in [(8, 4), (6.4, 1.6), (5, 5), (10, 2), (4, 3)]:
        fig.set_size_inches(w, h)
        fire_resize(panel)  # 和視窗縮放時 matplotlib 做的一樣
        boxes = _text_boxes(fig)
        width, height = fig.get_size_inches() * fig.dpi
        assert all(
            b.x0 >= -1 and b.y0 >= -1 and b.x1 <= width + 1 and b.y1 <= height + 1
            for _t, b in boxes
        ), (w, h)
        assert not [
            (a[0], b[0])
            for i, a in enumerate(boxes)
            for b in boxes[i + 1 :]
            if _overlaps(a[1], b[1])
        ], (w, h)


# ── 顯示開關 ─────────────────────────────────────────────
def test_all_display_options_are_on_by_default(panel) -> None:
    set_state(panel, PLUS_ZERO)
    opts = panel.options()
    assert (opts.grid, opts.axes, opts.labels, opts.values) == (True, True, True, True)
    assert all(a.isChecked() for a in panel.display_actions.values())


@pytest.mark.parametrize("name", ["grid", "axes", "labels", "values"])
def test_toggle_command_flips_the_setting_menu_and_figure(gui, name: str) -> None:
    panel = bloch_panel(gui, PLUS_ZERO)
    assert gui.ctx.run_command(f"bloch.toggle_{name}")
    assert gui.ctx.settings.get(f"bloch.show_{name}") is False
    assert not panel.display_actions[name].isChecked()
    assert getattr(panel.figure.figure._qcs_bloch_options, name) is False
    gui.ctx.run_command(f"bloch.toggle_{name}")
    assert (
        gui.ctx.settings.get(f"bloch.show_{name}") is True
        and panel.display_actions[name].isChecked()
    )


def test_each_option_really_changes_what_is_drawn(gui) -> None:
    panel = bloch_panel(gui, PLUS_ZERO)
    ax = axes_of(panel)[0]
    with_all = (len(ax._qcs_depth), len(ax.lines), len(ax.texts))
    gui.ctx.settings.set("bloch.show_grid", False)
    ax = axes_of(panel)[0]
    assert len(ax._qcs_depth) == with_all[0] - 1  # 少了經緯線，三個大圓還在
    gui.ctx.settings.set("bloch.show_axes", False)
    assert len(axes_of(panel)[0].lines) < with_all[1]
    gui.ctx.settings.set("bloch.show_labels", False)
    assert not axes_of(panel)[0].texts
    gui.ctx.settings.set("bloch.show_values", False)
    sphere = panel.figure.figure._qcs_bloch[0]
    fire_resize(panel)
    assert not sphere.theta.get_visible() and not sphere.phi.get_visible()
    assert sphere.name.get_visible()  # 名稱與 |r| 永遠在


def test_clicking_a_menu_item_runs_the_command(gui) -> None:
    panel = bloch_panel(gui, PLUS_ZERO)
    panel.display_actions["grid"].trigger()
    assert gui.ctx.settings.get("bloch.show_grid") is False


def test_display_choices_are_saved(gui) -> None:
    bloch_panel(gui, PLUS_ZERO)
    gui.ctx.run_command("bloch.toggle_values")
    saved = json.loads(gui.ctx.paths.settings_file.read_text(encoding="utf-8"))["values"]
    assert saved["bloch.show_values"] is False


# ── 視角 ─────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("name", "expected"),
    [("standard", (30.0, -60.0)), ("x", (0.0, 0.0)), ("y", (0.0, 90.0)), ("z", (90.0, -90.0))],
)
def test_view_commands_turn_all_spheres_to_the_same_preset(gui, name, expected) -> None:
    panel = bloch_panel(gui, PLUS_ZERO)
    assert gui.ctx.run_command(f"bloch.view.{name}")
    assert views(panel) == {expected}  # 兩顆球的視角完全一致
    assert panel.view_combo.currentData() == name


def test_view_combo_picks_a_preset(gui) -> None:
    panel = bloch_panel(gui, PLUS_ZERO)
    panel.view_combo.setCurrentIndex(panel.view_combo.findData("z"))
    assert views(panel) == {(90.0, -90.0)}


def test_view_survives_circuit_updates_and_display_changes(gui) -> None:
    """改電路、改顯示選項都不能讓球轉回預設視角（原本每次更新都會重設）。"""
    panel = bloch_panel(gui, PLUS_ZERO)
    gui.ctx.run_command("bloch.view.y")
    panel.refresh()
    assert views(panel) == {(0.0, 90.0)}
    gui.ctx.results.statevector = BELL  # 電路改了，球重畫
    panel.refresh()
    assert views(panel) == {(0.0, 90.0)}
    gui.ctx.settings.set("bloch.show_grid", False)
    assert views(panel) == {(0.0, 90.0)}


def test_reset_button_goes_back_to_the_standard_view(gui) -> None:
    panel = bloch_panel(gui, PLUS_ZERO)
    gui.ctx.run_command("bloch.view.z")
    panel.reset_button.click()
    assert views(panel) == {BLOCH_DEFAULT_VIEW} and panel.view_combo.currentData() == "standard"


def _mouse(panel, kind: str, x: float, y: float, key: str | None = None) -> None:
    from matplotlib.backend_bases import MouseEvent

    pressed = frozenset({1}) if kind == "motion_notify_event" else None
    MouseEvent(kind, panel.figure.canvas, x, y, button=1, buttons=pressed, key=key)._process()


def sphere_geometry(panel, index: int = 0):
    from qcs.gui.widgets.mpl_view import sphere_on_screen

    panel.figure.canvas.draw()  # 要先畫過一次，3D 座標軸才有投影矩陣
    return sphere_on_screen(axes_of(panel)[index])


def mouse_drag(panel, start, delta, steps: int = 8) -> None:
    """用真的 matplotlib 滑鼠事件拖曳：start 是畫面像素（y 向上），delta 是總位移。"""
    _mouse(panel, "button_press_event", *start)
    for i in range(1, steps + 1):
        x, y = start[0] + delta[0] * i / steps, start[1] + delta[1] * i / steps
        _mouse(panel, "motion_notify_event", x, y)
    _mouse(panel, "button_release_event", start[0] + delta[0], start[1] + delta[1])


def mouse_drag_from_sphere(
    panel, fx: float, fy: float, dx: float, dy: float, index: int = 0, steps: int = 8
):
    """從第 index 顆球的 (fx, fy) 處開始拖（以球半徑為單位，(0, 0) 是球心），回傳球半徑。"""
    (cx, cy), radius = sphere_geometry(panel, index)
    mouse_drag(panel, (cx + fx * radius, cy + fy * radius), (dx, dy), steps)
    return radius


def mouse_drag_along_rim(panel, turns: float = 0.5, steps: int = 12) -> None:
    """按住 Shift，在第一顆球的邊緣沿著圓周拖曳：這種拖法是繞著視線方向翻滾。"""
    (cx, cy), radius = sphere_geometry(panel)

    def at(fraction: float) -> tuple[float, float]:
        angle = 2 * math.pi * turns * fraction
        return cx + 0.95 * radius * math.cos(angle), cy + 0.95 * radius * math.sin(angle)

    _mouse(panel, "button_press_event", *at(0), key="shift")
    for i in range(1, steps + 1):
        _mouse(panel, "motion_notify_event", *at(i / steps), key="shift")
    _mouse(panel, "button_release_event", *at(1), key="shift")


def rolls(panel) -> list[float]:
    return [round(float(ax.roll), 6) for ax in axes_of(panel)]


def test_dragging_one_sphere_rotates_all_and_is_remembered(panel) -> None:
    set_state(panel, PLUS_ZERO)
    mouse_drag_from_sphere(panel, 0.0, 0.0, 30, 20)
    (view,) = views(panel)  # 兩顆球同一個視角
    assert view != BLOCH_DEFAULT_VIEW
    panel._on_released(None)
    assert panel.view_combo.currentData() == "custom"  # 不是任何預設
    panel.refresh()
    assert views(panel) == {view}  # 重畫之後視角還在


def test_dragging_the_second_sphere_also_rotates_all(panel) -> None:
    set_state(panel, PLUS_ZERO)
    mouse_drag_from_sphere(panel, 0.0, 0.0, -25, 10, index=1)
    assert len(views(panel)) == 1 and views(panel) != {BLOCH_DEFAULT_VIEW}


def full_view(panel) -> tuple[float, float, float]:
    ax = axes_of(panel)[0]
    return float(ax.elev), float(ax.azim), float(ax.roll)


def turn_between(v1, v2) -> float:
    """兩個視角之間差多少度（繞某一條軸轉的總角度）。"""
    from mpl_toolkits.mplot3d.axes3d import _Quaternion

    q1 = _Quaternion.from_cardan_angles(*np.deg2rad(v1))
    q2 = _Quaternion.from_cardan_angles(*np.deg2rad(v2))
    relative = q2 * _Quaternion(q1.scalar, -q1.vector)
    return math.degrees(2 * math.acos(min(1.0, abs(relative.scalar))))


def facing_point_on_screen(panel, view=None):
    """球面上「原本正對你」的那一點，在畫面上的位置（像素）。球跟著滑鼠轉，它就會跟著滑鼠移動。"""
    from mpl_toolkits.mplot3d import proj3d

    ax = axes_of(panel)[0]
    elev, azim = math.radians(ax.elev), math.radians(ax.azim)
    point = np.array(
        [math.cos(elev) * math.cos(azim), math.cos(elev) * math.sin(azim), math.sin(elev)]
    )
    return point, lambda: np.array(
        ax.transData.transform(
            [c[0] for c in proj3d.proj_transform(*point.reshape(3, 1), ax.get_proj())[:2]]
        )
    )


START_VIEWS = [(30.0, -60.0, 0.0), (0.0, 0.0, 0.0), (90.0, -90.0, 0.0), (20.0, 100.0, 35.0)]


@pytest.mark.parametrize("start", START_VIEWS)
def test_same_drag_distance_turns_the_same_angle_in_every_direction(panel, start) -> None:
    """回歸：內建的軌跡球依「抓球的位置」改變轉速（0.3～1.7 度／像素）。現在每像素轉的角度固定，
    不管往哪個方向拖、從球的哪裡抓、現在轉到什麼視角。"""
    set_state(panel, PLUS_ZERO)
    _center, radius = sphere_geometry(panel)
    expected = math.degrees(1 / radius) * 40  # 球上的點跟著滑鼠走：拖 40 像素轉 40/半徑 弧度
    # 抓球的位置包含邊緣（0.9）與球外面的空白處（1.3）：回歸，邊緣曾經是另一種轉法，往徑向拖幾乎不轉
    grabs = [(0, 0), (0.5, 0), (-0.5, 0), (0, 0.5), (0, -0.5), (0.4, 0.4)]
    grabs += [(0.9, 0), (-0.9, 0), (0, 0.9), (0, -0.9), (1.3, 0), (0, -1.3), (-0.95, 0.4)]
    for fx, fy in grabs:
        for dx, dy in [(40, 0), (-40, 0), (0, 40), (0, -40), (28.28, 28.28), (-28.28, 28.28)]:
            panel.figure.set_view(*start)
            mouse_drag_from_sphere(panel, fx, fy, dx, dy)
            assert turn_between(start, full_view(panel)) == pytest.approx(expected, rel=0.03), (
                start,
                fx,
                fy,
                dx,
                dy,
            )


@pytest.mark.parametrize("start", START_VIEWS)
def test_the_sphere_follows_the_mouse_from_any_view(panel, start) -> None:
    """往右拖，球面正對你的那一點就往右移；往上拖就往上移（任何起始視角、翻滾過也一樣）。"""
    set_state(panel, PLUS_ZERO)
    for (dx, dy), (sx, sy) in [
        ((30, 0), (1, 0)),
        ((-30, 0), (-1, 0)),
        ((0, 30), (0, 1)),
        ((0, -30), (0, -1)),
    ]:
        panel.figure.set_view(*start)
        panel.figure.canvas.draw()
        _point, where = facing_point_on_screen(panel)
        before = where()
        mouse_drag_from_sphere(panel, 0, 0, dx, dy)
        after = where()
        move = after - before
        assert move[0] * sx + move[1] * sy > 0.9 * np.linalg.norm(move), (start, dx, dy, move)
        assert abs(move[0] * sy - move[1] * sx) < 0.1 * np.linalg.norm(move), (start, dx, dy, move)


def test_the_sphere_can_be_turned_all_the_way_around_any_axis(panel) -> None:
    """回歸：轉盤式（z 軸固定直立、轉到兩極就停）讓球「只能繞某一條軸轉」。現在往同一個方向一直拖，
    球就一直轉：拖半圈（π×半徑）剛好轉 180 度，不會停在 90 度。"""
    set_state(panel, PLUS_ZERO)
    _center, radius = sphere_geometry(panel)
    for dx, dy in [(math.pi * radius, 0), (0, math.pi * radius), (0, -math.pi * radius)]:
        panel.figure.set_view(*BLOCH_DEFAULT_VIEW)
        start = full_view(panel)
        mouse_drag_from_sphere(panel, 0, 0, dx, dy, steps=40)
        assert turn_between(start, full_view(panel)) == pytest.approx(180.0, abs=6.0), (dx, dy)


def test_turning_in_two_directions_reaches_orientations_a_turntable_cannot(panel) -> None:
    """先左右再上下再左右：球會歪（翻滾不為 0）。轉盤式永遠是 0，代表它少了一個自由度。"""
    set_state(panel, PLUS_ZERO)
    for dx, dy in [(80, 0), (0, 70), (90, 0), (0, -50), (-60, 0), (0, 80)]:
        mouse_drag_from_sphere(panel, 0.1, 0.1, dx, dy)
    assert abs(full_view(panel)[2]) > 1.0


def test_matplotlibs_own_mouse_handling_is_off(panel) -> None:
    """旋轉、縮放都只由 FigureView 處理（所有球同步）；內建的軌跡球、縮放、平移是每個軸各做各的，
    不能同時作用（否則會重複轉、兩顆球變得不一樣大）。"""
    set_state(panel, PLUS_ZERO)
    for ax in axes_of(panel):
        assert ax._rotate_btn == [] and ax._zoom_btn == [] and ax._pan_btn == []


def test_zoom_is_shared_by_every_sphere_and_survives_a_redraw(panel) -> None:
    """滾輪（或右鍵拖曳）縮放：所有球同一個倍率；重畫（改電路）之後不會縮回預設。"""
    from qcs.core.viz import BLOCH_ZOOM_RANGE

    set_state(panel, PLUS_ZERO)
    view = panel.figure

    def sizes() -> set[float]:
        return {round(float(ax._box_aspect[0]), 6) for ax in axes_of(panel)}

    assert len(axes_of(panel)) >= 2 and len(sizes()) == 1
    default = next(iter(sizes()))
    view.set_zoom(2.0)
    assert view.zoom() == 2.0 and len(sizes()) == 1
    assert next(iter(sizes())) == pytest.approx(default * 2.0, rel=1e-3)  # 每顆球都放大兩倍
    view.set_zoom(99.0)
    assert view.zoom() == BLOCH_ZOOM_RANGE[1]  # 倍率有上限
    view.set_zoom(0.001)
    assert view.zoom() == BLOCH_ZOOM_RANGE[0]
    view.set_zoom(1.5)
    panel.refresh()  # 重畫：新的圖帶著同樣的倍率
    assert view.zoom() == 1.5 and len(sizes()) == 1
    assert next(iter(sizes())) == pytest.approx(default * 1.5, rel=1e-3)
    view.reset_view()
    assert view.zoom() == 1.0 and next(iter(sizes())) == pytest.approx(default, rel=1e-3)


def test_sphere_on_screen_matches_the_drawn_sphere(panel) -> None:
    from qcs.gui.widgets.mpl_view import sphere_on_screen

    set_state(panel, PLUS_ZERO)
    center, radius = sphere_geometry(panel)
    box = axes_of(panel)[0].get_window_extent()
    assert box.x0 < center[0] < box.x1 and box.y0 < center[1] < box.y1
    assert 0.3 * min(box.width, box.height) < radius < 0.5 * min(box.width, box.height)
    for view in [(0.0, 0.0), (90.0, -90.0), (-45.0, 120.0)]:  # 球的輪廓是正圓：換視角半徑不變
        panel.figure.set_view(*view)
        assert sphere_on_screen(axes_of(panel)[0])[1] == pytest.approx(radius, rel=1e-6)


def test_dragging_around_the_view_axis_rolls_every_sphere(panel) -> None:
    """回歸：同步視角時把翻滾角（roll）洗成 0，繞著視線方向的拖曳就轉不動。"""
    set_state(panel, PLUS_ZERO)
    assert rolls(panel) == [0.0, 0.0]
    mouse_drag_along_rim(panel, turns=0.25)  # 滑鼠繞球心逆時針 90 度
    first, second = rolls(panel)
    # 球跟著逆時針轉 90 度（滑鼠座標會被取整數像素，所以容許 2 度的誤差）
    assert first == second and first == pytest.approx(90.0, abs=2.0)
    assert views(panel) == {BLOCH_DEFAULT_VIEW}  # 只翻滾，仰角與方位角沒動


def test_roll_survives_a_redraw_and_is_shown_as_custom(panel) -> None:
    set_state(panel, PLUS_ZERO)
    mouse_drag_along_rim(panel, turns=0.25)
    rolled = rolls(panel)
    panel._on_released(None)
    assert panel.view_combo.currentData() == "custom"  # 仰角、方位角是預設、但翻滾過
    panel.refresh()  # 改電路、改顯示選項都會重畫：翻滾角不能被重設
    assert rolls(panel) == rolled and views(panel) == {BLOCH_DEFAULT_VIEW}


def test_presets_and_reset_clear_the_roll(gui) -> None:
    panel = bloch_panel(gui, PLUS_ZERO)
    mouse_drag_along_rim(panel)
    assert rolls(panel) != [0.0, 0.0]
    gui.ctx.run_command("bloch.view.y")
    assert rolls(panel) == [0.0, 0.0] and panel.view_combo.currentData() == "y"
    mouse_drag_along_rim(panel)
    panel.reset_button.click()
    assert rolls(panel) == [0.0, 0.0] and views(panel) == {BLOCH_DEFAULT_VIEW}
    panel.refresh()
    assert rolls(panel) == [0.0, 0.0]


def test_a_rolled_view_is_not_reported_as_a_preset(panel) -> None:
    """仰角、方位角剛好等於預設、但翻滾過，下拉選單要顯示「自訂」。"""
    set_state(panel, PLUS_ZERO)
    for ax in axes_of(panel):
        ax.view_init(elev=BLOCH_DEFAULT_VIEW[0], azim=BLOCH_DEFAULT_VIEW[1], roll=45)
    panel._on_released(None)
    assert panel.view_combo.currentData() == "custom"


def test_moving_the_mouse_without_a_drag_does_not_rotate_or_redraw(panel, monkeypatch) -> None:
    from matplotlib.backend_bases import MouseEvent

    set_state(panel, PLUS_ZERO)
    (cx, cy), _r = sphere_geometry(panel)
    calls: list[int] = []
    monkeypatch.setattr(panel.figure.canvas, "draw_idle", lambda: calls.append(1))
    for x in (cx, cx + 10, cx + 20):  # 沒按住：只是移動
        MouseEvent("motion_notify_event", panel.figure.canvas, x, cy)._process()
    assert not calls and views(panel) == {BLOCH_DEFAULT_VIEW}


def test_only_the_left_button_rotates(panel) -> None:
    from matplotlib.backend_bases import MouseEvent

    set_state(panel, PLUS_ZERO)
    (cx, cy), _r = sphere_geometry(panel)
    canvas = panel.figure.canvas
    MouseEvent("button_press_event", canvas, cx, cy, button=3)._process()  # 右鍵
    MouseEvent("motion_notify_event", canvas, cx + 30, cy, button=3, buttons={3})._process()
    assert views(panel) == {BLOCH_DEFAULT_VIEW} and rolls(panel) == [0.0, 0.0]


def test_back_of_the_sphere_is_fainter_than_the_front_and_follows_the_view(gui) -> None:
    panel = bloch_panel(gui, PLUS_ZERO)
    ax = axes_of(panel)[0]
    equator = [d for d in ax._qcs_depth if d[2][0] == 0.9][-1][0]  # 赤道（大圓裡的最後一個集合）

    def alphas() -> np.ndarray:
        return np.asarray(equator.get_colors())[:, 3]

    front, back = alphas().max(), alphas().min()
    assert front == pytest.approx(0.9) and back == pytest.approx(
        0.3
    )  # 面向使用者的最清楚、背面最淡
    before = alphas().copy()
    gui.ctx.run_command("bloch.view.z")  # 從正上方看：赤道整圈都在「側面」，深淺分布一定不同
    assert not np.allclose(alphas(), before)


def test_default_view_is_the_same_for_every_sphere(panel) -> None:
    set_state(panel, np.kron(PLUS_ZERO, [1, 0]).astype(complex))
    assert len(axes_of(panel)) == 3 and views(panel) == {BLOCH_DEFAULT_VIEW}
    assert bloch_view(panel.figure.figure) == BLOCH_DEFAULT_VIEW


# ── 懸停：資訊卡 ─────────────────────────────────────────
def hover(panel, index: int | None, button=None, settle: bool = True) -> None:
    """滑鼠移到第 index 顆球（None＝球外面）。settle：直接當作已經停滿等待時間，不用真的等。"""
    ax = axes_of(panel)[index] if index is not None else None
    panel._on_hover(types.SimpleNamespace(inaxes=ax, button=button))
    if settle and panel._tip_timer.isActive():
        panel._tip_timer.stop()
        panel._show_tip()


def test_hover_card_for_a_pure_state_only_adds_what_is_not_already_visible(panel) -> None:
    """|r| 在球上方、θ φ 在球下方已經看得到，卡片不重複，只補完整座標與純度。"""
    set_state(panel, PLUS_ZERO)
    card = panel.hover_card(0)
    assert (card.title, card.kind, card.kind_text) == ("q[0]", "pure", "純態")
    assert card.cells == (("X", "+1.000"), ("Y", "+0.000"), ("Z", "+0.000"))
    assert card.rows == (("純度 Tr(ρ²)", "1.000"),)


def test_hover_card_for_entangled_states(panel) -> None:
    set_state(panel, BELL)
    card = panel.hover_card(0)
    assert (card.kind, card.kind_text) == ("max_mixed", "最大混合態")
    assert card.rows == (("純度 Tr(ρ²)", "0.500"),)
    assert all(value == "+0.000" for _axis, value in card.cells)
    set_state(panel, PARTIAL)
    assert (panel.hover_card(0).kind, panel.hover_card(0).kind_text) == ("mixed", "混合態")


def test_hover_card_fills_in_what_the_figure_has_hidden(gui) -> None:
    """數值被關掉（或面板太小自動收起）時，卡片把 θ φ（與 |r|）補回來，資訊不會憑空消失。"""
    panel = bloch_panel(gui, PLUS_ZERO)
    gui.ctx.settings.set("bloch.show_values", False)  # 下方的 θ φ 關掉
    panel.figure.figure.set_size_inches(8, 4)
    fire_resize(panel)
    card = panel.hover_card(0)
    assert ("θ / φ", "90.0° / 0.0°") in card.rows and card.rows[0][0] == "純度 Tr(ρ²)"
    assert all(label != "Bloch 長度" for label, _v in card.rows)  # |r| 還在球上方，不補
    panel.figure.figure.set_size_inches(1.0, 1.0)  # 小到連 |r| 也收起來（字縮到六成還放不下）
    fire_resize(panel)
    labels = [label for label, _v in panel.hover_card(1).rows]
    assert labels[0] == "Bloch 長度" and "θ / φ" in labels
    assert dict(panel.hover_card(1).rows)["θ / φ"] == "0.0° / —"


def test_hovering_shows_the_card_and_leaving_hides_it(panel) -> None:
    set_state(panel, PLUS_ZERO)
    hover(panel, 1)
    tip = panel.tip
    assert tip.isVisible() and tip.title.text() == "q[1]" and tip.badge.text() == "純態"
    assert [v.text() for _a, v in tip.cell_labels] == ["+0.000", "+0.000", "+1.000"]
    assert [a.text() for a, _v in tip.cell_labels] == ["X", "Y", "Z"]
    assert [(a.text(), v.text()) for a, v in tip.row_labels] == [("純度 Tr(ρ²)", "1.000")]
    hover(panel, 0)  # 移到另一顆球：卡片換成那一顆的
    assert tip.title.text() == "q[0]" and tip.cell_labels[0][1].text() == "+1.000"
    hover(panel, None)  # 移到球外面
    assert not tip.isVisible()


def test_the_card_fades_in_instead_of_popping_up(gui, qtbot) -> None:
    panel = bloch_panel(gui, PLUS_ZERO)
    gui.ctx.settings.set("appearance.motion", "on")
    hover(panel, 1)
    tip = panel.tip
    assert tip.isVisible() and tip.graphicsEffect() is not None  # 正在淡入
    qtbot.waitUntil(lambda: tip.graphicsEffect() is None, timeout=2000)  # 靜止就不留效果
    hover(panel, 0)
    hover(panel, None)  # 淡入到一半就移走
    assert not tip.isVisible() and tip.graphicsEffect() is None
    gui.ctx.settings.set("appearance.motion", "off")
    hover(panel, 1)
    assert tip.isVisible() and tip.graphicsEffect() is None  # 關：直接出現


def test_card_only_appears_after_hovering_for_a_moment(panel) -> None:
    from qcs.gui.panels.results import BLOCH_TIP_DELAY_MS

    set_state(panel, PLUS_ZERO)
    assert BLOCH_TIP_DELAY_MS == 400 and panel._tip_timer.interval() == 400
    hover(panel, 0, settle=False)
    assert panel._tip_timer.isActive() and not panel.tip.isVisible()  # 剛移上去：還在等
    hover(panel, None, settle=False)  # 還沒停滿就移走
    assert not panel._tip_timer.isActive()
    panel._show_tip()  # 就算計時器的訊號晚到，也不能跳出來
    assert not panel.tip.isVisible()


def test_moving_over_the_sphere_keeps_restarting_the_wait(panel, qtbot) -> None:
    """在球上左右移動不會跳出卡片：每動一下就重新計時，要停住才算懸停。"""
    set_state(panel, PLUS_ZERO)
    timer = panel._tip_timer
    # 看計時器剩多少，不看「幾毫秒後有沒有跳出來」：電腦忙的時候一次等待可能超過整段計時
    timer.setTimerType(Qt.TimerType.PreciseTimer)  # 預設的粗略計時器會把剩餘時間取整
    timer.setInterval(60_000)
    hover(panel, 0, settle=False)
    for _ in range(3):
        qtbot.waitUntil(lambda: timer.remainingTime() < 59_980)  # 已經等了一會
        hover(panel, 0, settle=False)
        assert timer.remainingTime() > 59_980 and not panel.tip.isVisible()
    timer.setInterval(1)
    hover(panel, 0, settle=False)
    qtbot.waitUntil(panel.tip.isVisible, timeout=2000)  # 停住之後才出現
    assert panel.tip.title.text() == "q[0]"


def test_card_stays_put_while_moving_inside_the_same_sphere(panel) -> None:
    set_state(panel, PLUS_ZERO)
    hover(panel, 0)
    position = panel.tip.pos()
    hover(panel, 0, settle=False)  # 在同一顆球裡移動
    assert panel.tip.isVisible() and not panel._tip_timer.isActive() and panel.tip.pos() == position
    hover(panel, 1, settle=False)  # 移到另一顆球：先收起來，再等一次
    assert not panel.tip.isVisible() and panel._tip_timer.isActive()


def test_pressing_the_mouse_or_scrolling_cancels_a_pending_card(panel) -> None:
    from matplotlib.backend_bases import MouseEvent

    set_state(panel, PLUS_ZERO)
    canvas = panel.figure.canvas
    for kind in ("button_press_event", "scroll_event"):
        hover(panel, 0, settle=False)
        assert panel._tip_timer.isActive()
        MouseEvent(kind, canvas, 10, 10, button=1)._process()
        assert not panel._tip_timer.isActive() and not panel.tip.isVisible()


def test_card_is_hidden_while_dragging_and_when_the_panel_is_hidden(gui) -> None:
    from PySide6.QtGui import QHideEvent

    panel = bloch_panel(gui, PLUS_ZERO)
    hover(panel, 0)
    hover(panel, 0, button=1)  # 正在拖曳旋轉
    assert not panel.tip.isVisible()
    hover(panel, 0)
    assert panel.tip.isVisible()
    panel.hideEvent(QHideEvent())  # 面板被切走或關掉
    assert not panel.tip.isVisible()


@pytest.mark.parametrize("theme_id", ["light", "dark", "paper", "high-contrast-dark"])
def test_card_paints_its_own_opaque_background_in_every_theme(gui, theme_id: str) -> None:
    """半透明的頂層視窗，Qt 不會畫樣式表的背景（曾經因此卡片只有字浮在畫面上）。

    所以底色是卡片自己畫的，要讀目前主題的 color.card，而且不透明。
    """
    gui.ctx.settings.set("appearance.theme", theme_id)
    panel = bloch_panel(gui, PLUS_ZERO)
    hover(panel, 0)
    image = panel.tip.grab().toImage()
    scale = image.devicePixelRatio()
    # 左邊緣內側、垂直置中：在圓角之外、也沒有任何子元件
    pixel = image.pixelColor(round(4 * scale), image.height() // 2)
    assert pixel.alpha() == 255, pixel
    assert pixel.name() == gui.theme.tokens["color.card"], (theme_id, pixel.name())
    corner = image.pixelColor(0, 0)  # 圓角最外面：要是透明的，才看得到圓角
    assert corner.alpha() == 0


def test_card_never_takes_the_mouse_or_focus(panel) -> None:
    """卡片浮在球上面，不能吃掉滑鼠事件，否則拖曳旋轉與懸停都會壞掉。"""
    from PySide6.QtCore import Qt

    set_state(panel, PLUS_ZERO)
    tip = panel.tip
    assert tip.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    assert tip.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert tip.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus


def test_card_badge_color_follows_the_state_and_the_theme(gui) -> None:
    from PySide6.QtGui import QPalette

    panel = bloch_panel(gui, np.kron(PLUS_ZERO, [1, 0]).astype(complex))
    colors = {}
    for kind, vec in (("pure", PLUS_ZERO), ("mixed", PARTIAL), ("max_mixed", BELL)):
        panel = bloch_panel(gui, vec)
        hover(panel, 0)
        assert panel.tip.badge.property("qcsKind") == kind
        colors[kind] = panel.tip.badge.palette().color(QPalette.ColorRole.WindowText).name()
    t = gui.theme.tokens
    assert colors["pure"] == t["color.success"] and colors["mixed"] == t["color.warning"]
    assert colors["max_mixed"] == t["color.text-muted"]


# ── 卡片的位置：只放在被指到的那一欄，不蓋住別顆球 ─────────
def column_rects(n: int, width: int = 900, height: int = 450):
    from PySide6.QtCore import QRect

    col = width // n
    return [QRect(k * col, 0, col, height) for k in range(n)]


@pytest.mark.parametrize("n", [2, 3, 4])
def test_card_stays_inside_its_own_column_wherever_the_mouse_is(n: int) -> None:
    from PySide6.QtCore import QPoint, QRect, QSize

    from qcs.gui.widgets.bloch_tip import place_tip

    size = QSize(170, 118)
    bounds = QRect(0, 0, 1920, 1080)
    columns = column_rects(n)
    assert all(c.width() >= size.width() for c in columns)
    for k, column in enumerate(columns):
        for x in range(column.left(), column.right() + 1, 11):
            for y in (5, 80, 220, 330, 440):
                rect = QRect(place_tip(size, column, QPoint(x, y), bounds), size)
                assert column.left() <= rect.left() and rect.right() <= column.right(), (k, x, y)
                assert not any(rect.intersects(other) for j, other in enumerate(columns) if j != k)
                assert not rect.contains(QPoint(x, y))  # 不蓋住滑鼠正在指的位置


def test_card_goes_above_the_mouse_when_there_is_no_room_below() -> None:
    from PySide6.QtCore import QPoint, QRect, QSize

    from qcs.gui.widgets.bloch_tip import place_tip

    size = QSize(170, 118)
    bounds = QRect(0, 0, 1920, 1080)
    column = QRect(0, 0, 300, 1080)
    below = place_tip(size, column, QPoint(150, 300), bounds)
    above = place_tip(size, column, QPoint(150, 1060), bounds)
    assert below.y() > 300 and above.y() + size.height() < 1060


def test_card_is_kept_inside_the_screen() -> None:
    from PySide6.QtCore import QPoint, QRect, QSize

    from qcs.gui.widgets.bloch_tip import place_tip

    size = QSize(170, 118)
    bounds = QRect(0, 0, 1920, 1080)
    for cursor in (QPoint(0, 0), QPoint(1919, 1079), QPoint(1919, 0), QPoint(0, 1079)):
        column = QRect(max(cursor.x() - 100, 0), 0, 200, 1080)
        rect = QRect(place_tip(size, column, cursor, bounds), size)
        assert bounds.contains(rect), (cursor, rect)


def test_card_in_a_column_narrower_than_itself_is_centered_on_it() -> None:
    """球很多、面板很窄時，欄位比卡片窄：置中在那一欄（難免稍微蓋到鄰居，但不會偏向某一邊）。"""
    from PySide6.QtCore import QPoint, QRect, QSize

    from qcs.gui.widgets.bloch_tip import place_tip

    size = QSize(170, 118)
    column = QRect(400, 0, 100, 300)
    rect = QRect(place_tip(size, column, QPoint(480, 100), QRect(0, 0, 1920, 1080)), size)
    assert abs(rect.center().x() - column.center().x()) <= 1


def test_card_in_the_real_panel_does_not_cover_the_other_spheres(gui) -> None:
    from PySide6.QtCore import QPoint, QRect

    panel = bloch_panel(gui, np.kron(PLUS_ZERO, [1, 0]).astype(complex))  # 三顆球
    canvas = panel.figure.canvas
    canvas.setFixedSize(900, 450)
    panel.figure.figure.set_size_inches(9, 4.5)
    fire_resize(panel)
    columns = [panel.column_rect(i) for i in range(3)]
    panel.tip.setFixedSize(190, 106)  # 離屏環境沒有字型，量不到真實大小；真實平台約 190×106
    assert all(c.width() >= panel.tip.width() for c in columns)
    bounds = QRect(-5000, -5000, 20000, 20000)
    for i, column in enumerate(columns):
        for fx in (0.05, 0.5, 0.95):  # 滑鼠在這顆球的左、中、右
            cursor = QPoint(column.left() + int(fx * column.width()), column.top() + 200)
            panel.tip.show_at(panel.hover_card(i), column, cursor, bounds)
            rect = panel.tip.frameGeometry()
            others = [c for j, c in enumerate(columns) if j != i]
            assert not any(rect.intersects(o) for o in others), (i, fx, rect, others)
            assert panel.tip.title.text() == f"q[{i}]"


# ── 命令 ─────────────────────────────────────────────────
def test_bloch_commands_are_in_the_palette(gui) -> None:
    ids = {c.id for c in rank_commands(gui.ctx, "布洛赫球")}
    assert {f"bloch.view.{v}" for v in ("standard", "x", "y", "z")} <= ids
    assert {f"bloch.toggle_{n}" for n in ("grid", "axes", "labels", "values")} <= ids
    assert "bloch.view.x" in [c.id for c in rank_commands(gui.ctx, "沿 X")]


def test_view_command_without_a_panel_does_nothing_and_does_not_crash(gui) -> None:
    gui.ctx.services["window"] = None
    assert gui.ctx.run_command("bloch.view.x")


def test_dragging_near_the_edge_is_not_a_different_mode(panel) -> None:
    """回歸：在球邊緣（或球外面的空白處）按下去往徑向拖，曾經幾乎不轉（因為那裡是「翻滾模式」）。
    不按 Shift，不管從哪裡開始，往右拖都是同一種轉法：方位角與仰角變化相同、翻滾不變。"""
    set_state(panel, PLUS_ZERO)
    results = []
    for fx, fy in [(0, 0), (0.95, 0), (-1.2, 0), (0, 1.2)]:
        panel.figure.set_view(*BLOCH_DEFAULT_VIEW)
        mouse_drag_from_sphere(panel, fx, fy, 40, 0)
        results.append(full_view(panel))
    for result in results:
        assert result == pytest.approx(results[0], abs=1e-6)


def test_only_shift_drag_rolls(panel) -> None:
    set_state(panel, PLUS_ZERO)
    (cx, cy), radius = sphere_geometry(panel)
    # 沿切線方向（繞球心）拖：沒按 Shift 是一般旋轉，按住 Shift 才是純翻滾
    start = (cx + radius * 0.95, cy)
    mouse_drag(panel, start, (0, 0.25 * radius))
    free = full_view(panel)
    panel.figure.set_view(*BLOCH_DEFAULT_VIEW)
    mouse_drag_along_rim(panel, turns=0.1)
    rolled = full_view(panel)
    assert abs(rolled[0] - BLOCH_DEFAULT_VIEW[0]) < 1e-6 and abs(rolled[2]) > 5  # 只翻滾
    assert abs(free[0] - BLOCH_DEFAULT_VIEW[0]) > 1e-3  # 一般旋轉：仰角、方位角都動
