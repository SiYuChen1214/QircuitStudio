"""電路畫布的放置動畫：新閘落下、被擠開的閘滑過去、從閘清單飛到落點。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from qcs.app.edits import AddOperation
from qcs.gui import motion
from qcs.gui.canvas import animation


def view_of(gui, mode: str):
    gui.ctx.settings.set("appearance.motion", mode)
    view = gui.ctx.services["canvas_view"]
    QApplication.processEvents()
    return view


def test_off_places_gates_without_any_motion(gui) -> None:
    view = view_of(gui, "off")
    view.drop_gate("h", 0, 0)
    assert not view.animator.anims and view.animator.flight is None


def test_a_dropped_gate_pops_in_with_a_slight_bounce_and_then_rests(gui, qtbot) -> None:
    view = view_of(gui, "on")
    view.drop_gate("h", 0, 0)
    (op_id,) = view.animator.anims
    anim = view.animator.anims[op_id]
    assert anim.scale.value < 1 and anim.opacity.value < 1  # 略小、透明地浮現
    assert anim.scale.damping < 1.0  # 拖放帶著動量：有一點彈跳
    qtbot.waitUntil(lambda: not view.animator.anims, timeout=4000)
    for item in view.scene_.op_items[op_id]:  # 跑完：回到靜止的樣子
        assert item.scale() == 1.0 and item.opacity() == 1.0


def test_a_clicked_gate_does_not_bounce(gui) -> None:
    view = view_of(gui, "on")
    view.animator.note_add("click")  # 沒有來源位置：只有浮現，沒有飛行
    gui.ctx.document.execute(AddOperation("h", (0,)))
    (anim,) = view.animator.anims.values()
    assert anim.scale.damping == 1.0  # 點擊沒有動量：不過衝


def test_gates_that_get_pushed_aside_slide_from_where_they_were(gui, qtbot) -> None:
    view = view_of(gui, "on")
    gui.ctx.document.execute(AddOperation("h", (0,)))
    qtbot.waitUntil(lambda: not view.animator.anims, timeout=4000)
    old_id = gui.ctx.document.model.operations[0].id
    view.drop_gate("x", 0, 0)  # 放在同一欄：原本的 H 被擠到右邊
    slide = view.animator.anims[old_id]
    assert slide.dx.value < 0  # 從左邊（舊位置）滑過來，不是瞬間跳過去
    assert slide.opacity.value == 1.0  # 原本就在的閘不淡入
    qtbot.waitUntil(lambda: not view.animator.anims, timeout=4000)


def test_big_circuits_skip_sliding_but_keep_the_drop(gui, monkeypatch, qtbot) -> None:
    view = view_of(gui, "on")
    monkeypatch.setattr(animation, "MAX_SLIDES", 0)
    gui.ctx.document.execute(AddOperation("h", (0,)))
    qtbot.waitUntil(lambda: not view.animator.anims, timeout=4000)
    old_id = gui.ctx.document.model.operations[0].id
    view.drop_gate("x", 0, 0)
    assert old_id not in view.animator.anims  # 太大：不滑
    assert len(view.animator.anims) == 1  # 但新閘還是會浮現


def test_reduced_motion_is_only_a_fade(gui) -> None:
    view = view_of(gui, "reduced")
    view.drop_gate("h", 0, 0)
    (anim,) = view.animator.anims.values()
    assert anim.scale.value == 1.0 and anim.opacity.value < 1


def test_clicking_a_palette_gate_flies_from_the_button_to_its_spot(gui, qtbot) -> None:
    view = view_of(gui, "on")
    gui.window.docking.docks["circuit"].toggleView(
        True
    ) if "circuit" in gui.window.docking.docks else None
    QApplication.processEvents()
    if not view.isVisible():
        view.show()
        QApplication.processEvents()
    view.animator.note_add("click", view.window().mapToGlobal(QPoint(10, 10)))
    gui.ctx.document.execute(AddOperation("h", (0,)))
    flight = view.animator.flight
    assert flight is not None  # 有一個飛行中的閘蓋在視窗上
    (anim,) = view.animator.anims.values()
    assert anim.hidden  # 飛到之前，真正的閘先不顯示
    qtbot.waitUntil(lambda: view.animator.flight is None, timeout=5000)
    qtbot.waitUntil(lambda: not view.animator.anims, timeout=4000)


def test_flying_gate_has_no_wire_lines_on_its_sides(gui) -> None:
    view = view_of(gui, "on")
    view.animator.note_add("click", view.window().mapToGlobal(QPoint(10, 10)))
    gui.ctx.document.execute(AddOperation("id", (0,)))
    flight = view.animator.flight
    assert flight is not None
    image = flight["tile"].pixmap().toImage()
    middle = image.height() // 2
    assert image.pixelColor(image.width() // 2, middle).alpha() > 0
    assert image.pixelColor(1, middle).alpha() == 0
    assert image.pixelColor(image.width() - 2, middle).alpha() == 0


def _launch(gui, view, offset: QPoint) -> dict:
    """加一個閘，讓它從落點旁邊 offset 的地方飛過來；時間由測試推進。"""
    animator = view.animator
    gui.ctx.document.execute(AddOperation("h", (0,)))
    animator.ticker.stop()
    (op_id,) = animator.anims
    rect = view.scene_.op_items[op_id][0].sceneBoundingRect()
    spot = view.viewport().mapToGlobal(view.mapFromScene(rect.center()))
    assert animator._start_flight(op_id, spot + offset, motion.profile(gui.ctx))
    return animator.flight


@pytest.mark.parametrize(
    ("distance", "seconds"), [(100, 0.33), (450, 0.40), (900, 0.475), (2500, 0.475)]
)
def test_a_longer_flight_takes_a_little_longer(gui, distance, seconds) -> None:
    """近的 0.3 秒、遠的 0.45 秒左右：以前遠近都用同一段時間，遠的太快、近的太慢。"""
    view = view_of(gui, "on")
    flight = _launch(gui, view, QPoint(distance, 0))
    elapsed, dt = 0.0, 1 / 480
    while abs(flight["x"].value - flight["x"].target) > 0.01 * distance:
        view.animator._tick(dt)
        elapsed += dt
        assert elapsed < 2
    assert elapsed == pytest.approx(seconds, abs=0.03)


def test_a_flying_gate_can_sit_between_two_pixels(qapp) -> None:
    """快到落點時很慢：只能停在整數像素上的話，會一格一格地抖。"""
    host = QWidget()
    host.resize(60, 40)
    gate = QPixmap(10, 10)
    gate.fill(QColor("red"))
    tile = animation._FlightTile(host, gate)
    tile.show()

    def row() -> list[int]:
        image = QImage(host.size(), QImage.Format.Format_RGB32)
        image.fill(QColor("black"))
        host.render(image, QPoint(), QRect(), QWidget.RenderFlag.DrawChildren)
        return [image.pixelColor(x, 15).red() for x in range(18, 33)]

    tile.place(20.0, 10.0)
    assert row() == [0] * 2 + [255] * 10 + [0] * 3  # 整數位置：原圖，一點都不糊
    tile.place(20.5, 10.0)
    between = row()
    assert 100 < between[2] < 155 and 100 < between[12] < 155  # 兩端各占半格
    assert min(between[3:12]) > 250


@pytest.mark.parametrize("how", ["zoom", "scroll"])
def test_moving_the_canvas_puts_a_flying_gate_down_at_once(gui, how) -> None:
    """落點是起飛時量的。畫布縮放或捲動之後再飛過去，會停在錯的位置，然後真正的閘在別處冒出來。"""
    view = view_of(gui, "off")
    for _ in range(40):
        gui.ctx.document.execute(AddOperation("x", (1,)))
    view = view_of(gui, "on")
    animator = view.animator
    flight = _launch(gui, view, QPoint(300, 0))
    assert animator.flight is flight and flight["tile"].isVisible()
    if how == "zoom":
        view.set_zoom(1.3)
    else:
        view.horizontalScrollBar().setValue(20)
    assert animator.flight is None and not flight["tile"].isVisible()
    assert all(item.opacity() == 1.0 for item in view.scene_.op_items[flight["op"]])


def test_the_flying_gate_lands_exactly_where_the_real_one_takes_over(gui, qtbot) -> None:
    view = view_of(gui, "on")
    qtbot.waitUntil(lambda: not motion._transition_active(gui.window), timeout=4000)
    view.set_zoom(1.15)  # 落點不在整數座標上
    flight = _launch(gui, view, QPoint(-300, 90))
    window, tile = view.window(), flight["tile"]
    while not (abs(flight["x"].value - flight["x"].target) < 0.3 and flight["x"].velocity < 5):
        view.animator._tick(1 / 120)
    flight["x"].snap()
    flight["y"].snap()
    tile.place(flight["x"].value, flight["y"].value)
    area = tile.geometry()
    before = window.grab(area).toImage()
    view.animator._tick(0.0)
    assert view.animator.flight is None
    QApplication.processEvents()
    after = window.grab(area).toImage()
    worst = max(
        abs(before.pixelColor(x, y).getRgb()[c] - after.pixelColor(x, y).getRgb()[c])
        for x in range(before.width())
        for y in range(before.height())
        for c in range(3)
    )
    assert worst <= 24, worst  # 只有邊緣反鋸齒的些微差別，看不出換手


def test_a_new_edit_midway_continues_from_the_current_position(gui) -> None:
    view = view_of(gui, "on")
    gui.ctx.document.execute(AddOperation("h", (0,)))
    old_id = gui.ctx.document.model.operations[0].id
    view.drop_gate("x", 0, 0)
    view.animator._tick(0.05)
    seen = view.animator.anims[old_id].dx.value
    view.drop_gate("z", 0, 0)  # 連放：不能從頭來
    after = view.animator.anims[old_id].dx.value
    assert seen != 0 and after != 0  # 位置接著走，沒有被歸零


def test_the_palette_click_path_hands_its_button_to_the_canvas(gui, qtbot) -> None:
    """真正的入口：閘清單 _append → 加閘。確認 note_add 有被呼叫、而且閘清單的點擊不會出錯。"""
    view = view_of(gui, "on")
    dock = gui.window.docking.docks["gates.palette"]
    dock.toggleView(True)
    QApplication.processEvents()
    palette = dock.widget()
    palette._append("h")
    assert gui.ctx.document.model.operations  # 閘真的加進去了
    assert view.animator.anims  # 而且有動作
    qtbot.waitUntil(lambda: not view.animator.anims and view.animator.flight is None, timeout=5000)


def test_wire_end_keeps_a_fixed_gap_on_resize_zoom_and_scroll(gui) -> None:
    from PySide6.QtCore import QPointF, Qt

    from qcs.gui.canvas.view import WIRE_RIGHT_INSET

    view = gui.ctx.services["canvas_view"]
    original_width = view.width()
    for size, zoom in ((900, 0.4), (800, 1), (300, 2.4), (200, 3)):
        view.resize(size, view.height())
        view.set_zoom(zoom)
        QApplication.processEvents()
        bar = view.horizontalScrollBar()
        for scroll in (bar.minimum(), bar.maximum() // 2, bar.maximum()):
            bar.setValue(scroll)
            QApplication.processEvents()
            ends = {
                view.viewportTransform().map(QPointF(wire.line().x2(), 0)).x()
                for wire in view.scene_._wires
            }
            inset = view.width() - view.viewport().geometry().x() - WIRE_RIGHT_INSET
            left = view.viewportTransform().map(view.scene_._wires[0].line().p1()).x()
            # An extremely narrow viewport can end before the wire starts.
            right = max(inset, left)
            assert all(w.pen().capStyle() == Qt.PenCapStyle.FlatCap for w in view.scene_._wires)
            assert len(ends) == 1
            assert abs(ends.pop() - right) < 1e-6
    assert view.horizontalScrollBar().maximum() > 0
    view.resize(original_width, view.height())


def test_step_glow_keeps_the_wire_gutter_and_recovers_its_real_marker(ctx, qtbot) -> None:
    from PySide6.QtCore import Qt

    from qcs.gui.canvas.view import WIRE_RIGHT_INSET, CircuitView

    ctx.settings.set("appearance.motion", "off")
    for _ in range(5):
        ctx.document.execute(AddOperation("h", (0,)))
    view = CircuitView(ctx)
    qtbot.addWidget(view)
    view.resize(320, 250)
    view.show()
    QApplication.processEvents()
    bar = view.horizontalScrollBar()
    bar.setValue(0)
    view.set_step_marker(4)
    scene = view.scene_
    marker_x = scene._step_marker.line().x1()

    def check(clipped: bool) -> None:
        assert scene._step_marker.line().x1() == marker_x
        cap = Qt.PenCapStyle.FlatCap if clipped else Qt.PenCapStyle.RoundCap
        for wire, glow in zip(scene._wires, scene._step_extras, strict=True):
            assert glow.isVisible()
            assert glow.line().x2() == min(marker_x, wire.line().x2())
            assert glow.pen().capStyle() == cap

    check(True)
    bar.setValue(bar.maximum() // 2)
    check(False)
    bar.setValue(0)
    check(True)
    # 端點雖在留白外面，圓頭仍會多畫半個線寬。
    view.resize(int(marker_x) + WIRE_RIGHT_INSET + 1, 250)
    check(True)
    view.resize(540, 250)
    check(False)
    view.set_zoom(2)
    bar.setValue(0)
    check(True)
    view.resize(150, 250)
    bar.setValue(0)
    assert all(not glow.isVisible() for glow in scene._step_extras)
    view.set_zoom(1)
    view.resize(540, 250)
    bar.setValue(0)
    check(False)
    view.set_step_marker(None)
    assert not scene._step_extras


def test_stretching_wires_survives_a_scene_that_was_just_cleared(gui) -> None:
    """重畫（scene.clear）刪掉舊的線時，視窗大小事件可能剛好進來：不能用到已刪掉的線而當機。"""
    view = gui.ctx.services["canvas_view"]
    stale = list(view.scene_._wires)
    assert stale
    view.scene_.clear()  # 線被刪掉了，但清單還拿著（舊的實作會在這裡之後當機）
    view.scene_._wires = stale
    view._fit_wires()  # 不能丟 RuntimeError
    view.rebuild()
    view.resize(view.width() + 50, view.height())
    QApplication.processEvents()


def test_step_marker_survives_scene_clear_during_panel_update(gui, monkeypatch) -> None:
    """重建期間逐步面板可能更新標線；舊的 Qt 圖形已被 clear 刪掉。"""
    view = gui.ctx.services["canvas_view"]
    scene = view.scene_
    view.set_step_marker(0)
    original_clear = scene.clear

    def clear_and_update_marker() -> None:
        original_clear()
        view.set_step_marker(None)

    monkeypatch.setattr(scene, "clear", clear_and_update_marker)
    view.rebuild()
    assert scene._step_marker is None


def test_step_marker_ignores_a_deleted_qt_item(gui) -> None:
    view = gui.ctx.services["canvas_view"]
    view.set_step_marker(0)
    view.scene_.clear()
    view.set_step_marker(None)
    assert view.scene_._step_marker is None


def test_step_panel_can_open_with_motion_and_canvas_rebuild(gui) -> None:
    gui.ctx.settings.set("appearance.motion", "on")
    view = gui.ctx.services["canvas_view"]
    dock = gui.window.docking.docks["results.steps"]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    view.rebuild()
    QApplication.processEvents()
    assert dock.widget().isVisible()
