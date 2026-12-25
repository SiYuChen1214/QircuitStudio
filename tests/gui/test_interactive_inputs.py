"""互動元件（第二批）：刻度滑桿（具名參數、雜訊機率）、滾輪數字、色相軌道。"""

from __future__ import annotations

import math

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QFocusEvent
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.gui.widgets.hue_orbit import HueOrbit
from qcs.gui.widgets.notch_slider import NotchSlider, angle_domain
from qcs.gui.widgets.odometer import OdometerLabel, _rolling_columns

pytestmark = pytest.mark.gui


def at(slider: NotchSlider, fraction: float) -> QPoint:
    """滑桿上某個位置（0～1）的點，對齊圓鈕可以走到的範圍。"""
    left, right = slider.track_span()
    return QPoint(round(left + (right - left) * fraction), slider.height() // 2)


def make_slider(gui, qtbot, **kw) -> NotchSlider:
    slider = NotchSlider(gui.ctx, **kw)
    qtbot.addWidget(slider)
    slider.resize(320, slider.height())
    slider.show()
    return slider


# ── 刻度滑桿 ───────────────────────────────────────────
def test_values_near_a_notch_snap_to_it(gui, qtbot) -> None:
    slider = make_slider(gui, qtbot, low=0.0, high=1.0, notch=0.1)
    assert slider.snapped(0.31) == pytest.approx(0.3)  # 離 0.3 很近：吸上去
    assert slider.snapped(0.35) == pytest.approx(0.35)  # 兩個刻度中間：維持原值
    assert slider.snapped(0.69) == pytest.approx(0.7)


def test_dragging_only_previews_and_letting_go_commits_once(gui, qtbot) -> None:
    slider = make_slider(gui, qtbot, low=0.0, high=1.0, notch=0.25)
    previews: list[float] = []
    commits: list[float] = []
    slider.previewed.connect(previews.append)
    slider.committed.connect(commits.append)
    qtbot.mousePress(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.2))
    for fraction in (0.3, 0.45, 0.6, 0.74):
        qtbot.mouseMove(slider, at(slider, fraction))
    assert len(previews) >= 3 and commits == []  # 拖動中不提交
    qtbot.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.74))
    assert len(commits) == 1
    assert commits[0] == pytest.approx(0.75)  # 放開時吸到最近的刻度
    assert slider.on_notch()


def test_losing_focus_while_dragging_counts_as_letting_go(gui, qtbot) -> None:
    """拖到一半按 Alt+Tab：滑桿停在新的位置，電路裡卻還是舊的角度，看起來像改好了。"""
    slider = make_slider(gui, qtbot, low=0.0, high=1.0, notch=0.25)
    commits: list[float] = []
    slider.committed.connect(commits.append)
    qtbot.mousePress(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.2))
    qtbot.mouseMove(slider, at(slider, 0.74))
    QApplication.sendEvent(slider, QFocusEvent(QEvent.Type.FocusOut))
    assert commits == [pytest.approx(0.75)]
    qtbot.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.74))
    QApplication.sendEvent(slider, QFocusEvent(QEvent.Type.FocusOut))
    assert len(commits) == 1  # 沒有在拖的時候失去焦點，不會再送一次


def test_program_changes_are_silent_and_do_not_snap(gui, qtbot) -> None:
    slider = make_slider(gui, qtbot, low=0.0, high=1.0, notch=0.25)
    seen: list[float] = []
    slider.previewed.connect(seen.append)
    slider.committed.connect(seen.append)
    slider.set_value_float(0.37)
    assert seen == []
    assert slider.value_float() == pytest.approx(0.37, abs=1e-3)


def test_arrow_keys_move_one_notch_and_commit_each_time(gui, qtbot) -> None:
    slider = make_slider(gui, qtbot, low=0.0, high=1.0, notch=0.25)
    slider.set_value_float(0.0)
    slider.setFocus()
    commits: list[float] = []
    slider.committed.connect(commits.append)
    qtbot.keyClick(slider, Qt.Key.Key_Right)
    qtbot.keyClick(slider, Qt.Key.Key_Right)
    assert commits == [pytest.approx(0.25), pytest.approx(0.5)]


def test_angle_domain_grows_to_hold_large_values() -> None:
    low, high, notch = angle_domain(1.0)
    assert (low, high) == (-2 * math.pi, 2 * math.pi) and notch == pytest.approx(math.pi / 4)
    low, high, _ = angle_domain(7.5)
    assert (
        high >= 7.5 and high % math.pi == pytest.approx(0.0, abs=1e-9)
    ) or high % math.pi == pytest.approx(math.pi)


# ── 檢視器：具名參數的滑桿 ──────────────────────────────────
def inspector(gui):
    dock = gui.window.docking.docks["gate.inspector"]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def test_a_variable_row_has_a_notch_slider_that_commits_one_edit_per_drag(gui, qtbot) -> None:
    from qcs.app.edits import SetVariable

    gui.ctx.document.execute(SetVariable("theta", 1.0))
    gui.ctx.document.execute(AddOperation("rx", (0,), None, ("theta",)))
    panel = inspector(gui)
    row = panel.rows["theta"]
    slider = row.slider
    assert isinstance(slider, NotchSlider)
    slider.resize(320, 28)
    revision = gui.ctx.document.revision
    qtbot.mousePress(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.55))
    for fraction in (0.6, 0.66, 0.7, 0.75):
        qtbot.mouseMove(slider, at(slider, fraction))
    assert gui.ctx.document.revision == revision  # 拖動中不寫入（不塞滿復原清單）
    assert float(row.edit.text()) != 1.0  # 但輸入框跟著變
    qtbot.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.75))
    assert gui.ctx.document.revision == revision + 1  # 放開：只有一筆編輯
    value = gui.ctx.document.model.variables["theta"]
    assert value == pytest.approx(round(value / (math.pi / 4)) * (math.pi / 4), abs=1e-9)  # 吸附
    gui.ctx.document.undo()
    assert gui.ctx.document.model.variables["theta"] == pytest.approx(1.0)  # 一次復原就回去


def test_typing_in_the_variable_box_moves_the_slider(gui, qtbot) -> None:
    from qcs.app.edits import SetVariable

    gui.ctx.document.execute(SetVariable("phi", 0.5))
    panel = inspector(gui)
    row = panel.rows["phi"]
    row.edit.setText("1.2")
    row.edit.editingFinished.emit()  # 使用者打完字按 Enter（或離開輸入框）
    assert row.slider.value_float() == pytest.approx(1.2, abs=0.01)  # 1.2 不在刻度附近，不會被吸走


def test_the_variable_slider_never_rewrites_gate_expressions(gui, qtbot) -> None:
    """閘參數裡的算式（theta/2）是使用者打的文字，滑桿只動「變數的數值」，不會把它改成小數。"""
    from qcs.app.edits import SetVariable

    gui.ctx.document.execute(SetVariable("theta", 1.0))
    gui.ctx.document.execute(AddOperation("rx", (0,), None, ("theta/2",)))
    panel = inspector(gui)
    slider = panel.rows["theta"].slider
    slider.resize(320, 28)
    qtbot.mousePress(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.7))
    qtbot.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.7))
    (op,) = gui.ctx.document.model.operations
    assert op.params == ("theta/2",)


# ── 雜訊面板：機率滑桿 ──────────────────────────────────────
def noise_panel(gui):
    dock = gui.window.docking.docks["noise.editor"]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def test_probability_sliders_preview_without_writing_settings(gui, qtbot) -> None:
    panel = noise_panel(gui)
    slider = panel.quick_sliders["p2"]
    slider.resize(320, 28)
    before = gui.ctx.settings.get("sim.p2")
    qtbot.mousePress(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.1))
    qtbot.mouseMove(slider, at(slider, 0.3))
    assert gui.ctx.settings.get("sim.p2") == before  # 拖動中不寫設定
    assert panel.quick_spins["p2"].value() != before  # 旁邊的數字跟著變
    qtbot.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=at(slider, 0.3))
    assert gui.ctx.settings.get("sim.p2") == pytest.approx(0.06)  # 0.2 × 0.3 吸到 0.06
    assert panel.quick_spins["p2"].value() == pytest.approx(0.06)


def test_probability_slider_widens_for_big_values_and_is_off_with_a_fake_backend(gui) -> None:
    panel = noise_panel(gui)
    slider = panel.quick_sliders["p1"]
    gui.ctx.settings.set("sim.p1", 0.5)
    assert slider.domain()[1] == 1.0
    gui.ctx.settings.set("sim.p1", 0.01)
    assert slider.domain()[1] == pytest.approx(0.2)
    gui.ctx.settings.set("sim.noise_source", "fake_backend:FakeManilaV2")
    assert not slider.isEnabled()
    gui.ctx.settings.set("sim.noise_source", "")
    assert slider.isEnabled()


# ── 滾輪數字 ───────────────────────────────────────────
def test_only_changed_digits_in_same_length_numbers_roll() -> None:
    cols = dict(_rolling_columns("0.9578", "0.9612"))
    assert cols == {3: 1, 4: -1, 5: -1}  # 5→6 變大、7→1 變小、8→2 變小
    assert _rolling_columns("99.9%", "100.0%") == []  # 位數不同：直接換
    assert _rolling_columns("—", "0.95") == []
    assert _rolling_columns("+1.000", "-1.000") == []  # 正負號不是數字：只換那一格


def test_the_odometer_keeps_label_behaviour_and_rolls_when_motion_is_on(gui, qtbot) -> None:
    gui.ctx.settings.set("appearance.motion", "on")
    label = OdometerLabel("0.9500", gui.ctx)
    qtbot.addWidget(label)
    label.resize(120, 40)
    label.show()
    label.setText("0.9612")
    assert label.text() == "0.9612"  # text() 立刻就是新的值
    assert label.rolling() and label.roll_columns()
    label.grab()  # 滾動中畫得出來
    qtbot.waitUntil(lambda: not label.rolling(), timeout=3000)
    label.grab()


def test_the_odometer_does_not_roll_when_motion_is_off_or_hidden(gui, qtbot) -> None:
    label = OdometerLabel("0.9500", gui.ctx)
    qtbot.addWidget(label)
    label.show()
    gui.ctx.settings.set("appearance.motion", "off")
    label.setText("0.9612")
    assert not label.rolling() and label.text() == "0.9612"
    gui.ctx.settings.set("appearance.motion", "on")
    label.hide()
    label.setText("0.9700")
    assert not label.rolling()


def test_the_numbers_panel_uses_odometer_labels(gui) -> None:
    dock = gui.window.docking.docks["results.numbers"]
    panel = dock.widget()
    assert all(isinstance(label, OdometerLabel) for label in panel.values.values())


# ── 色相軌道 ───────────────────────────────────────────
def test_the_orbit_reports_hue_and_keeps_saturation_and_value(gui, qtbot) -> None:
    orbit = HueOrbit("#cc785c", gui.ctx)
    qtbot.addWidget(orbit)
    assert 0 <= orbit.hue() < 360
    orbit.set_color("#00ff00")
    assert orbit.hue() == pytest.approx(120.0, abs=1.0)
    s_before = orbit._sat
    orbit.set_color("#808080")  # 灰色沒有色相：保留原本的色相
    assert orbit.hue() == pytest.approx(120.0, abs=1.0)
    assert orbit._sat >= 0.35 and s_before > 0


def test_dragging_the_orbit_previews_then_commits(gui, qtbot) -> None:
    orbit = HueOrbit("#ff0000", gui.ctx)
    qtbot.addWidget(orbit)
    orbit.show()
    previews: list[str] = []
    commits: list[str] = []
    orbit.previewed.connect(previews.append)
    orbit.committed.connect(commits.append)
    center = orbit.rect().center()
    right = QPoint(center.x() + 45, center.y())  # 0 度（右邊）
    top = QPoint(center.x(), center.y() - 45)  # 90 度（上面）
    qtbot.mousePress(orbit, Qt.MouseButton.LeftButton, pos=right)
    qtbot.mouseMove(orbit, top)
    assert previews and commits == []
    assert orbit.hue() == pytest.approx(90.0, abs=3.0)
    qtbot.mouseRelease(orbit, Qt.MouseButton.LeftButton, pos=top)
    assert len(commits) == 1 and commits[0].startswith("#")


def test_the_orbit_arrow_keys_turn_it(gui, qtbot) -> None:
    orbit = HueOrbit("#ff0000", gui.ctx)
    qtbot.addWidget(orbit)
    orbit.show()
    orbit.setFocus()
    commits: list[str] = []
    orbit.committed.connect(commits.append)
    before = orbit.hue()
    qtbot.keyClick(orbit, Qt.Key.Key_Left)
    assert orbit.hue() != before and len(commits) == 1


def test_the_appearance_dialog_stages_the_orbit_on_release_and_applies_it_on_confirm(
    gui, qtbot
) -> None:
    from qcs.gui.dialogs.appearance_dialog import AppearanceDialog

    dialog = AppearanceDialog(gui.ctx, gui.window)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.mouseClick(dialog.pages._buttons["colors"], Qt.MouseButton.LeftButton)
    orbit = dialog.accent_orbit
    assert orbit.isVisible()
    before = gui.ctx.settings.get("appearance.accent")
    center = orbit.rect().center()
    qtbot.mousePress(orbit, Qt.MouseButton.LeftButton, pos=QPoint(center.x() + 45, center.y()))
    qtbot.mouseMove(orbit, QPoint(center.x() - 45, center.y()))
    assert gui.ctx.settings.get("appearance.accent") == before  # 拖動中不套用
    assert dialog.accent_hex.text().lower() != before.lower()  # 色碼欄預覽
    qtbot.mouseRelease(orbit, Qt.MouseButton.LeftButton, pos=QPoint(center.x() - 45, center.y()))
    assert dialog.draft.get("appearance.accent") != before
    assert gui.ctx.settings.get("appearance.accent") == before
    dialog.confirm_button.click()
    assert gui.ctx.settings.get("appearance.accent") != before
