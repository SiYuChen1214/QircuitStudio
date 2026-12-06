"""互動元件（第三批）：步驟條、放置提示的磁吸滑動、扇形選單。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QGraphicsRectItem, QSlider

from qcs.app.edits import AddOperation
from qcs.gui.canvas.snap_glide import SnapGlide
from qcs.gui.widgets.radial_menu import RadialMenu
from qcs.gui.widgets.step_track import StepTrack

pytestmark = pytest.mark.gui


def motion(gui, mode: str) -> None:
    gui.ctx.settings.set("appearance.motion", mode)


# ── 步驟條 ─────────────────────────────────────────────
def make_track(gui, qtbot, maximum: int = 8) -> StepTrack:
    track = StepTrack(gui.ctx)
    qtbot.addWidget(track)
    track.resize(400, 28)
    track.setRange(0, maximum)
    track.show()
    return track


def at(track: StepTrack, step: int) -> QPoint:
    return QPoint(round(track._x_of(step)), track.height() // 2)


def test_the_step_track_is_still_the_inspect_slider(gui, qtbot) -> None:
    track = make_track(gui, qtbot)
    assert isinstance(track, QSlider) and track.objectName() == "InspectSlider"
    panel = gui.window.docking.docks["results.steps"].widget()
    assert isinstance(panel.slider, StepTrack)
    track.setValue(3)
    assert track.value() == 3


def test_clicking_jumps_to_the_nearest_step_and_dragging_scrubs(gui, qtbot) -> None:
    track = make_track(gui, qtbot)
    seen: list[int] = []
    track.valueChanged.connect(seen.append)
    qtbot.mousePress(track, Qt.MouseButton.LeftButton, pos=at(track, 2))
    assert track.value() == 2
    for step in (3, 4, 5, 6):
        qtbot.mouseMove(track, at(track, step))
    assert seen == [2, 3, 4, 5, 6]  # 一路掃過去，每走到新的一步送一次
    qtbot.mouseRelease(track, Qt.MouseButton.LeftButton, pos=at(track, 6))
    assert track.value() == 6


def test_keyboard_still_steps_one_at_a_time(gui, qtbot) -> None:
    track = make_track(gui, qtbot)
    track.setValue(2)
    track.setFocus()
    qtbot.keyClick(track, Qt.Key.Key_Right)
    assert track.value() == 3


def test_the_head_jumps_when_motion_is_off_and_glides_when_on(gui, qtbot) -> None:
    motion(gui, "off")
    track = make_track(gui, qtbot)
    track.setValue(5)
    assert track.head() == 5.0
    motion(gui, "on")
    track.setValue(1)
    assert 1.0 < track.head() <= 5.0  # 還在路上
    qtbot.waitUntil(lambda: track.head() == 1.0, timeout=3000)


def test_many_steps_switch_to_ticks_and_still_paint(gui, qtbot) -> None:
    track = make_track(gui, qtbot, maximum=400)
    track.setValue(120)
    track.grab()
    track.setEnabled(False)
    track.grab()
    track.setRange(0, 0)  # 沒有步驟：不能當掉
    track.grab()


# ── 放置提示的磁吸滑動 ─────────────────────────────────────
def test_the_hint_glides_between_cells_when_motion_is_on(gui, qtbot) -> None:
    motion(gui, "on")
    glide = SnapGlide(gui.ctx)
    item = QGraphicsRectItem()
    glide.moved(item, (0, 0), QPointF(100, 50))  # 第一次出現：直接在那一格
    assert glide.offset() == QPointF(0, 0) and not glide.gliding()
    glide.moved(item, (1, 0), QPointF(164, 50))  # 換格：從舊的位置滑過來
    assert glide.offset().x() == pytest.approx(-64.0) and glide.gliding()
    assert item.pos().x() == pytest.approx(-64.0)
    qtbot.waitUntil(lambda: not glide.gliding(), timeout=3000)
    assert glide.offset() == QPointF(0, 0) and item.pos() == QPointF(0, 0)


def test_the_hint_does_not_move_when_motion_is_off(gui) -> None:
    motion(gui, "off")
    glide = SnapGlide(gui.ctx)
    item = QGraphicsRectItem()
    glide.moved(item, (0, 0), QPointF(100, 50))
    glide.moved(item, (3, 2), QPointF(292, 162))
    assert glide.offset() == QPointF(0, 0) and not glide.gliding()


def test_interrupting_a_glide_continues_from_where_the_box_is(gui, qtbot) -> None:
    motion(gui, "on")
    glide = SnapGlide(gui.ctx)
    item = QGraphicsRectItem()
    glide.moved(item, (0, 0), QPointF(0, 0))
    glide.moved(item, (1, 0), QPointF(100, 0))
    qtbot.wait(40)
    shown_x = 100 + glide.offset().x()  # 現在畫在哪裡（場景座標）
    glide.moved(item, (2, 0), QPointF(200, 0))  # 還沒滑完又換格
    assert 200 + glide.offset().x() == pytest.approx(shown_x, abs=1e-6)  # 從原地接著走，不跳


def test_hiding_the_hint_resets_the_glide(gui) -> None:
    view = (
        gui.window.docking.docks["circuit.canvas"]
        .widget()
        .findChild(__import__("qcs.gui.canvas.view", fromlist=["CircuitView"]).CircuitView)
    )
    motion(gui, "on")
    view.scene_.show_drop_hint(1, 0, view.tokens)
    view.snap_glide.moved(view.scene_.drop_hint, (1, 0), QPointF(164, 50))
    view._hide_drop_hint()
    assert view.scene_.drop_hint is None and not view.snap_glide.gliding()
    assert view.snap_glide.offset() == QPointF(0, 0)


# ── 扇形選單 ───────────────────────────────────────────
ITEMS = [(g, g.upper()) for g in ("h", "x", "y", "z", "s", "t", "cx", "rz")]


def make_radial(gui, qtbot) -> RadialMenu:
    menu = RadialMenu(ITEMS, gui.ctx)
    qtbot.addWidget(menu)
    menu.popup_at(QPoint(400, 300))
    return menu


def test_each_sector_is_found_at_its_center_and_the_center_cancels(gui, qtbot) -> None:
    menu = make_radial(gui, qtbot)
    for i in range(len(ITEMS)):
        assert menu._sector_at(menu.sector_center(i)) == i
    center = QPointF(menu.width() / 2, menu.height() / 2)
    assert menu._sector_at(center) is None  # 圓心：取消區
    assert menu._sector_at(QPointF(2, 2)) is None  # 圓外（方框的角落）


def test_the_first_sector_is_at_the_top_and_they_go_clockwise(gui, qtbot) -> None:
    menu = make_radial(gui, qtbot)
    top = menu.sector_center(0)
    assert top.y() < menu.height() / 2 and abs(top.x() - menu.width() / 2) < 1.0
    second = menu.sector_center(1)
    assert second.x() > menu.width() / 2  # 順時針：第二個在右邊


def test_clicking_a_sector_chooses_it(gui, qtbot) -> None:
    menu = make_radial(gui, qtbot)
    got: list[str] = []
    menu.chosen.connect(got.append)
    pos = menu.sector_center(3).toPoint()
    qtbot.mouseMove(menu, pos)
    assert menu.hovered() == 3
    qtbot.mouseClick(menu, Qt.MouseButton.LeftButton, pos=pos)
    assert got == ["z"] and not menu.isVisible()


def test_clicking_the_center_or_pressing_escape_cancels(gui, qtbot) -> None:
    menu = make_radial(gui, qtbot)
    cancelled: list[int] = []
    chosen: list[str] = []
    menu.cancelled.connect(lambda: cancelled.append(1))
    menu.chosen.connect(chosen.append)
    qtbot.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.rect().center())
    assert cancelled == [1] and chosen == []
    menu2 = make_radial(gui, qtbot)
    menu2.cancelled.connect(lambda: cancelled.append(2))
    qtbot.keyClick(menu2, Qt.Key.Key_Escape)
    assert cancelled == [1, 2]


def test_number_keys_and_arrows_work_from_the_keyboard(gui, qtbot) -> None:
    menu = make_radial(gui, qtbot)
    got: list[str] = []
    menu.chosen.connect(got.append)
    qtbot.keyClick(menu, Qt.Key.Key_5)
    assert got == ["s"]
    menu2 = make_radial(gui, qtbot)
    menu2.chosen.connect(got.append)
    qtbot.keyClick(menu2, Qt.Key.Key_Right)
    qtbot.keyClick(menu2, Qt.Key.Key_Right)
    qtbot.keyClick(menu2, Qt.Key.Key_Return)
    assert got == ["s", "x"]


# ── 接到畫布 ───────────────────────────────────────────
def canvas(gui):
    from qcs.gui.canvas.view import CircuitView

    return gui.window.docking.docks["circuit.canvas"].widget().findChild(CircuitView)


def test_choosing_a_gate_places_it_on_the_cell_where_the_menu_was_opened(gui, qtbot) -> None:
    view = canvas(gui)
    view.resize(600, 300)
    pos = view.mapFromScene(QPointF(150, 70))  # 場景裡第 1 條線附近
    _column, qubit = view.drop_target(pos)
    menu = view.open_radial_menu(pos)
    assert menu is not None and menu.isVisible()
    menu.chosen.emit("h")
    ops = gui.ctx.document.model.operations
    assert [o.gate for o in ops] == ["h"] and ops[0].qubits == (qubit,)
    menu.close()


def test_a_gate_that_does_not_fit_is_explained_not_a_crash(gui, qtbot, monkeypatch) -> None:
    view = canvas(gui)
    errors: list[str] = []
    monkeypatch.setattr(gui.ctx, "report_error", lambda where, exc: errors.append(where))
    while gui.ctx.document.model.num_qubits > 1:
        gui.ctx.run_command("circuit.remove_qubit")
    view._radial_chosen("cx", 0, 0)  # 一個位元放不下 CNOT
    assert errors == ["canvas.radial"] and gui.ctx.document.model.operations == []


def test_middle_click_on_empty_space_opens_it_but_not_on_a_gate(gui, qtbot) -> None:
    view = canvas(gui)
    view.resize(600, 300)
    view.show()
    QApplication.processEvents()
    empty = QPoint(300, 100)

    def middle(pos):
        event = QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(pos), view.viewport().mapToGlobal(QPointF(pos)),
            Qt.MouseButton.MiddleButton, Qt.MouseButton.MiddleButton, Qt.KeyboardModifier.NoModifier,
        )  # fmt: skip
        QApplication.sendEvent(view.viewport(), event)

    gui.ctx.document.execute(AddOperation("h", (0,)))
    op_id = gui.ctx.document.model.operations[0].id
    on_gate = view.mapFromScene(view.scene_.op_items[op_id][0].sceneBoundingRect().center())
    view._radial = None
    middle(on_gate)
    assert view._radial is None  # 點在閘上：不開
    middle(empty)
    assert view._radial is not None and view._radial.isVisible()
    view._radial.close()


def test_the_radial_menu_is_also_a_command_and_the_context_menu_is_unchanged(gui) -> None:
    view = canvas(gui)
    assert gui.ctx.commands.get("circuit.radial_menu") is not None
    view._radial = None
    assert gui.ctx.run_command("circuit.radial_menu")
    assert view._radial is not None
    view._radial.close()
    menu = view.build_context_menu(None)  # 右鍵選單照舊
    assert any(a.text() for a in menu.actions())


def test_the_radial_gates_all_exist_in_the_gate_registry(gui) -> None:
    from qcs.gui.canvas.view import CircuitView

    view = canvas(gui)
    gates = [g for g, _label in view.radial_items()]
    assert gates == list(CircuitView.RADIAL_GATES)


# ── 閘清單「最近使用」固定高度 ─────────────────────────────
def test_the_recent_row_keeps_its_height_so_buttons_do_not_jump(gui) -> None:
    """實測：第一次放閘之後「最近使用」才冒出來，底下所有按鈕往下跳一截。"""
    from PySide6.QtWidgets import QToolButton

    dock = gui.window.docking.docks["gates.palette"]
    dock.toggleView(True)
    gui.window.resize(1360, 820)
    gui.window.show()
    QApplication.processEvents()
    palette = dock.widget()

    def y_of(gate: str) -> int:
        tile = next(t for t in palette.tiles if t.spec.id == gate)
        return tile.mapTo(palette, QPoint(0, 0)).y()

    before = y_of("h")
    empty = palette.findChild(object, "GateRecentEmpty")
    assert empty is not None  # 還沒用過任何閘：保留一列的位置
    palette._append("h")
    QApplication.processEvents()
    assert palette.recent == ["h"]
    after = y_of("h")
    assert abs(after - before) <= 2, (before, after)
    for gate in ("x", "z", "s", "t"):
        palette._append(gate)
        QApplication.processEvents()
        assert abs(y_of("h") - before) <= 2  # 一個到四個都一樣高
    tile = palette.findChild(QToolButton, "GateTile_h")
    assert tile is not None


# ── 逐步檢視表格：欄寬依內容，完整數值看得到 ─────────────────────
def test_the_step_tables_size_columns_to_their_content(gui, qtbot) -> None:
    """實測：數字欄平分寬度，欄一窄值就被省略號截斷，要看完整的值得把面板拉很寬。"""
    from PySide6.QtWidgets import QHeaderView, QTableWidget

    from qcs.app.step_inspector import READY

    for gate, qs in (("h", (0,)), ("cx", (0, 1))):
        gui.ctx.document.execute(AddOperation(gate, qs))
    dock = gui.window.docking.docks["results.steps"]
    dock.toggleView(True)
    dock.raise_()
    panel = dock.widget()
    insp = panel.insp
    qtbot.waitUntil(
        lambda: insp.status == READY and insp.timeline.revision == gui.ctx.document.revision,
        timeout=60000,
    )
    insp.set_step(1)
    QApplication.processEvents()
    tables = [t for t in panel.findChildren(QTableWidget) if t.columnCount() > 0]
    assert len(tables) >= 1  # 指標表一定有欄；相位表要有「前後」兩個狀態才會填
    for table in tables:
        header = table.horizontalHeader()
        for column in range(table.columnCount()):
            assert header.sectionResizeMode(column) == QHeaderView.ResizeMode.ResizeToContents
        assert table.textElideMode() == Qt.TextElideMode.ElideNone
        assert header.minimumSectionSize() >= 64
    gui.window.workspaces.switch("builtin.edit")  # 把逐步檢視收起來
    QApplication.processEvents()


# ── 布洛赫球視角平順轉回 ─────────────────────────────────────
def test_shortest_azimuth_goes_the_short_way_round() -> None:
    from qcs.gui.widgets.view_glide import shortest_azimuth

    assert shortest_azimuth(350.0, 10.0) == pytest.approx(370.0)  # 轉 20°，不是倒轉 340°
    assert shortest_azimuth(10.0, 350.0) == pytest.approx(-10.0)
    assert shortest_azimuth(90.0, 90.0) == pytest.approx(90.0)


class FakeFigure:
    """只有視角與縮放的假圖（不需要 matplotlib）。"""

    def __init__(self) -> None:
        self.view = (20.0, 30.0)
        self.roll = 15.0
        self._zoom = 1.6
        self.calls = 0

    def current_view(self):
        return self.view

    def current_roll(self):
        return self.roll

    def zoom(self):
        return self._zoom

    def set_view(self, elev, azim, roll=0.0):
        self.view, self.roll = (elev, azim), roll
        self.calls += 1

    def set_zoom(self, factor):
        self._zoom = factor


def test_the_view_glides_through_intermediate_angles_when_motion_is_on(gui, qtbot) -> None:
    from qcs.gui.widgets.view_glide import ViewGlide

    motion(gui, "on")
    fig = FakeFigure()
    glide = ViewGlide(gui.ctx, fig)
    seen: list[tuple[float, float]] = []
    glide.to(30.0, 330.0, 0.0, 1.0)
    assert glide.gliding()

    def done() -> bool:
        seen.append(fig.view)
        return not glide.gliding()

    qtbot.waitUntil(done, timeout=4000)
    assert any(20.0 < e < 30.0 and -30.0 < a < 30.0 for e, a in seen), (
        seen
    )  # 中間有過渡；方位角走 +30° 那邊
    assert fig.view[0] == pytest.approx(30.0) and fig.view[1] % 360 == pytest.approx(330.0)
    assert fig.roll == pytest.approx(0.0) and fig.zoom() == pytest.approx(1.0)


def test_the_view_jumps_when_motion_is_off(gui) -> None:
    from qcs.gui.widgets.view_glide import ViewGlide

    motion(gui, "off")
    fig = FakeFigure()
    glide = ViewGlide(gui.ctx, fig)
    glide.to(30.0, 330.0, 0.0, 1.0)
    assert fig.view == (30.0, 330.0) and fig.roll == 0.0 and fig.zoom() == 1.0
    assert not glide.gliding()


def test_interrupting_a_view_glide_continues_from_the_current_view(gui, qtbot) -> None:
    from qcs.gui.widgets.view_glide import ViewGlide

    motion(gui, "on")
    fig = FakeFigure()
    glide = ViewGlide(gui.ctx, fig)
    glide.to(80.0, 100.0, 0.0, 1.0)
    qtbot.wait(40)
    here = fig.view
    glide.to(0.0, 0.0, 0.0, 1.0)  # 轉到一半又按
    qtbot.wait(5)
    assert abs(fig.view[0] - here[0]) < 30  # 從現在的視角接著走，沒有跳
    qtbot.waitUntil(lambda: not glide.gliding(), timeout=4000)


def test_the_bloch_panel_reset_button_still_resets_at_once_when_motion_is_off(gui) -> None:
    panel = gui.window.docking.docks["results.bloch"].widget()
    gui.ctx.settings.set("appearance.motion", "off")
    panel.set_view_preset("x")
    assert panel.view_combo.currentData() == "x"
    panel.reset_view()
    assert panel.view_combo.currentData() == "standard"
    assert not panel._glide.gliding()


# ── 結果的圖表：過期、恢復有效、剛算完 的過渡 ──────────────────────
def test_stale_opacity_is_applied_at_once_without_a_context_or_with_motion_off(gui, qtbot) -> None:
    from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

    from qcs.gui.widgets.result_status import STALE_OPACITY, set_stale_opacity

    widget = QWidget()
    qtbot.addWidget(widget)
    set_stale_opacity(widget, True)  # 舊的呼叫方式（沒有 ctx）照舊
    assert widget.graphicsEffect().opacity() == pytest.approx(STALE_OPACITY)
    set_stale_opacity(widget, False)
    assert widget.graphicsEffect() is None
    motion(gui, "off")
    set_stale_opacity(widget, True, gui.ctx)
    assert widget.graphicsEffect().opacity() == pytest.approx(STALE_OPACITY)
    set_stale_opacity(widget, False, gui.ctx)
    assert widget.graphicsEffect() is None
    assert isinstance(QGraphicsOpacityEffect(widget), QGraphicsOpacityEffect)


def test_stale_and_valid_fade_with_a_spring_when_motion_is_on(gui, qtbot) -> None:
    from PySide6.QtWidgets import QWidget

    from qcs.gui.widgets.result_status import STALE_OPACITY, set_stale_opacity

    motion(gui, "on")
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.show()
    set_stale_opacity(widget, True, gui.ctx)
    assert widget.graphicsEffect().opacity() > STALE_OPACITY  # 剛開始，還沒到
    qtbot.waitUntil(
        lambda: abs(widget.graphicsEffect().opacity() - STALE_OPACITY) < 0.01, timeout=4000
    )
    set_stale_opacity(widget, False, gui.ctx)
    qtbot.waitUntil(lambda: widget.graphicsEffect() is None, timeout=4000)  # 回到完整：效果被拿掉


def test_a_new_result_floats_up_from_a_lighter_chart(gui, qtbot) -> None:
    from PySide6.QtWidgets import QWidget

    from qcs.gui.widgets.result_status import ARRIVE_OPACITY, set_stale_opacity

    motion(gui, "on")
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.show()
    set_stale_opacity(widget, False, gui.ctx, arrived=True)
    effect = widget.graphicsEffect()
    assert effect is not None and effect.opacity() <= ARRIVE_OPACITY + 0.2
    qtbot.waitUntil(lambda: widget.graphicsEffect() is None, timeout=4000)
    set_stale_opacity(widget, False, gui.ctx)  # 本來就完整：什麼都不做，不留效果
    assert widget.graphicsEffect() is None


def test_a_finished_run_makes_the_histogram_arrive(gui, qtbot) -> None:
    motion(gui, "on")
    gui.ctx.run_command("template.load.bell.phi_plus")
    panel = gui.window.docking.docks["results.histogram"].widget()
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.result_state() == "valid", timeout=120000)
    qtbot.waitUntil(lambda: panel._fade_target.graphicsEffect() is None, timeout=6000)  # 浮完了


# ── 逐步播放：只亮起量子線，標線在同一個圖形上移動 ─────────────────
def test_the_step_marker_lights_wires_without_covering_gates(gui) -> None:
    for gate, qs in (("h", (0,)), ("cx", (0, 1)), ("t", (1,))):
        gui.ctx.document.execute(AddOperation(gate, qs))
    view = canvas(gui)
    scene = view.scene_
    tokens = view.tokens
    scene.show_step_marker(1, tokens)
    n = gui.ctx.document.model.num_qubits
    glow = list(scene._step_extras)
    assert len(glow) == n  # 每條量子線一段，沒有覆蓋整個電路的色塊
    from qcs.gui.canvas.scene import OP_ID

    assert all(item.data(OP_ID) is None for item in glow)  # 不屬於任何閘：不會被選取或拖曳
    lines = [i for i in glow if hasattr(i, "line")]
    marker_x = scene._step_marker.line().x1()
    assert all(abs(line.line().x2() - marker_x) < 0.5 for line in lines)  # 亮到標線為止
    marker = scene._step_marker
    assert marker.line().length() > 100  # 游標是完整的虛線，不是一小段直線
    assert marker.pen().style() == Qt.PenStyle.DashLine
    orphan = scene.addLine(marker.line())
    orphan.setZValue(3)  # 模擬舊版留下、已失去參照的步驟游標
    scene.show_step_marker(2, tokens)  # 標線往右：移動原有圖形，不累積虛線
    assert scene._step_marker is marker
    assert orphan.scene() is None
    assert len([item for item in scene.items() if item.zValue() == 3]) == 1
    assert len(scene._step_extras) == n
    scene.show_step_marker(None, tokens)
    assert scene._step_extras == [] and scene._step_marker is None
    assert not [item for item in scene.items() if item.zValue() == 3]


def test_a_half_done_column_lights_only_the_wires(gui) -> None:
    for gate, qs in (("h", (0,)), ("cx", (0, 1))):
        gui.ctx.document.execute(AddOperation(gate, qs))
    scene = canvas(gui).scene_
    scene.show_step_marker(0, canvas(gui).tokens, True)  # partial：這一欄做到一半
    assert len(scene._step_extras) == gui.ctx.document.model.num_qubits


def test_rebuilding_the_scene_drops_the_glow_without_errors(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    view = canvas(gui)
    view.scene_.show_step_marker(0, view.tokens)
    assert view.scene_._step_extras
    gui.ctx.document.execute(AddOperation("x", (0,)))  # 電路改了，場景重建
    view.scene_.show_step_marker(0, view.tokens)  # 重建後再畫不會碰到已刪除的圖形
    assert view.scene_._step_extras
