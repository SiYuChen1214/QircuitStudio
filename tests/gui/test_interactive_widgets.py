"""互動元件（第一批）：開關、長按確認、進行中指示、進度環、複製回饋。

動態設定：GUI 測試預設是「關」，每個元件在「關」的時候也要完全可用；要測動畫的測試自己設成「開」。
"""

from __future__ import annotations

from itertools import pairwise

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QImage, QMouseEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton, QWidget

from qcs.gui.widgets import hold_confirm
from qcs.gui.widgets.anim import SpringValue
from qcs.gui.widgets.busy import BusyIndicator
from qcs.gui.widgets.copy_feedback import flash_copied
from qcs.gui.widgets.hold_confirm import HoldConfirmDialog, HoldToConfirmButton
from qcs.gui.widgets.progress_ring import ProgressRing
from qcs.gui.widgets.switch import InkSwitch

pytestmark = pytest.mark.gui


def motion(gui, mode: str) -> None:
    gui.ctx.settings.set("appearance.motion", mode)


# ── 開關 ────────────────────────────────────────────────
def test_the_switch_is_a_checkbox_so_existing_code_keeps_working(gui, qtbot) -> None:
    switch = InkSwitch("加入雜訊", gui.ctx)
    qtbot.addWidget(switch)
    assert isinstance(switch, QCheckBox)
    seen: list[bool] = []
    switch.toggled.connect(seen.append)
    switch.setChecked(True)
    assert switch.isChecked() and seen == [True]
    switch.toggle()
    assert not switch.isChecked() and seen == [True, False]


def test_the_noise_controls_are_switches(gui) -> None:
    from qcs.gui.panels.experiment_card import ExperimentCard

    card = gui.window.docking.docks["experiment.card"].widget()
    assert isinstance(card, ExperimentCard) and isinstance(card.noise, InkSwitch)
    noise_panel = gui.window.docking.docks["noise.editor"].widget()
    assert isinstance(noise_panel.enabled, InkSwitch)
    card.noise.setChecked(False)
    assert gui.ctx.settings.get("sim.noise_enabled") is False  # 還是會寫進設定


def test_the_knob_jumps_when_motion_is_off(gui, qtbot) -> None:
    motion(gui, "off")
    switch = InkSwitch("x", gui.ctx)
    qtbot.addWidget(switch)
    assert switch.position() == 0.0
    switch.setChecked(True)
    assert switch.position() == 1.0
    switch.setChecked(False)
    assert switch.position() == 0.0


def test_the_knob_slides_with_a_spring_when_motion_is_on(gui, qtbot) -> None:
    motion(gui, "on")
    switch = InkSwitch("x", gui.ctx)
    qtbot.addWidget(switch)
    switch.show()
    qtbot.mouseClick(switch, Qt.MouseButton.LeftButton)  # 使用者點的：有動畫
    assert switch.isChecked()
    assert 0.0 <= switch.position() < 1.0  # 還在路上
    qtbot.waitUntil(lambda: switch.position() == 1.0, timeout=3000)


def test_the_knob_follows_a_change_made_while_it_is_sliding(gui, qtbot) -> None:
    """點了開關、圓鈕還在滑的時候，另一個地方（例如雜訊面板）把它關掉：圓鈕要跟著回到「關」，
    不能停在「開」的樣子。面板同步數值時會擋住訊號，所以圓鈕收不到 toggled。"""
    motion(gui, "on")
    switch = InkSwitch("x", gui.ctx)
    qtbot.addWidget(switch)
    switch.show()
    qtbot.mouseClick(switch, Qt.MouseButton.LeftButton)
    assert switch.position() < 1.0
    switch.blockSignals(True)
    switch.setChecked(False)
    switch.blockSignals(False)
    qtbot.wait(700)
    assert not switch.isChecked() and switch.position() == 0.0


def test_the_switch_is_keyboard_operable(gui, qtbot) -> None:
    switch = InkSwitch("x", gui.ctx)
    qtbot.addWidget(switch)
    switch.show()
    switch.setFocus()
    qtbot.keyClick(switch, Qt.Key.Key_Space)
    assert switch.isChecked()


# ── 長按確認 ───────────────────────────────────────────
def press(widget, kind=QEvent.Type.MouseButtonPress) -> None:
    pos = QPointF(widget.width() / 2, widget.height() / 2)
    event = QMouseEvent(
        kind, pos, widget.mapToGlobal(pos), Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    )  # fmt: skip
    QApplication.sendEvent(widget, event)


def test_holding_long_enough_confirms(gui, qtbot) -> None:
    button = HoldToConfirmButton("按住", gui.ctx, hold_ms=120)
    qtbot.addWidget(button)
    button.show()
    with qtbot.waitSignal(button.confirmed, timeout=3000):
        press(button)
    assert not button.holding()


def test_letting_go_early_cancels_and_clears_the_fill(gui, qtbot) -> None:
    motion(gui, "off")
    button = HoldToConfirmButton("按住", gui.ctx, hold_ms=2000)
    qtbot.addWidget(button)
    button.show()
    fired: list[int] = []
    button.confirmed.connect(lambda: fired.append(1))
    press(button)
    qtbot.waitUntil(lambda: button.fill() > 0.02, timeout=2000)
    press(button, QEvent.Type.MouseButtonRelease)
    assert not button.holding() and fired == []
    assert button.fill() == 0.0  # 動態「關」：直接清空
    qtbot.wait(150)
    assert fired == []


def test_a_quick_click_does_not_confirm(gui, qtbot) -> None:
    button = HoldToConfirmButton("按住", gui.ctx, hold_ms=500)
    qtbot.addWidget(button)
    button.show()
    fired: list[int] = []
    button.confirmed.connect(lambda: fired.append(1))
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    qtbot.wait(700)
    assert fired == []


def test_holding_space_or_enter_confirms_from_the_keyboard(gui, qtbot) -> None:
    for key in (Qt.Key.Key_Space, Qt.Key.Key_Return):
        button = HoldToConfirmButton("按住", gui.ctx, hold_ms=120)
        qtbot.addWidget(button)
        button.show()
        button.setFocus()
        with qtbot.waitSignal(button.confirmed, timeout=3000):
            qtbot.keyPress(button, key)
        qtbot.keyRelease(button, key)


def test_releasing_the_key_early_cancels(gui, qtbot) -> None:
    button = HoldToConfirmButton("按住", gui.ctx, hold_ms=1500)
    qtbot.addWidget(button)
    button.show()
    button.setFocus()
    fired: list[int] = []
    button.confirmed.connect(lambda: fired.append(1))
    qtbot.keyPress(button, Qt.Key.Key_Space)
    qtbot.wait(60)
    qtbot.keyRelease(button, Qt.Key.Key_Space)
    qtbot.wait(100)
    assert fired == [] and not button.holding()


def test_the_dialog_keeps_its_warning_visible_and_defaults_to_cancel(gui, qtbot) -> None:
    dialog = HoldConfirmDialog(
        gui.ctx,
        "送出",
        "Open Plan 的 QPU 時間有限",
        "按住以送出",
        cancel="取消",
        hint="提示",
        hold_ms=80,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    assert "QPU" in dialog.body.text() and dialog.body.isVisible()
    assert dialog.cancel_button.isDefault()  # Enter 預設是取消
    with qtbot.waitSignal(dialog.accepted, timeout=3000):
        press(dialog.hold)


def test_confirm_hold_returns_what_the_dialog_returns(gui, monkeypatch) -> None:
    seen: list[str] = []

    def fake(dialog):
        seen.append(dialog.body.text())
        return False

    monkeypatch.setattr(hold_confirm, "_run_dialog", fake)
    assert hold_confirm.confirm_hold(gui.ctx, None, "標題", "內容文字", "按住") is False
    assert seen == ["內容文字"]
    monkeypatch.setattr(hold_confirm, "_run_dialog", lambda _d: True)
    assert hold_confirm.confirm_hold(gui.ctx, None, "標題", "內容文字", "按住") is True


# ── 接到實際的動作 ─────────────────────────────────────────
def test_deleting_a_template_needs_the_hold_confirmation(gui, monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QInputDialog

    from qcs.core.templates import TEMPLATES
    from qcs.gui.dialogs.template_dialog import TemplateDialog

    gui.ctx.run_command("template.load.bell.phi_plus")
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("要刪的", True))
    monkeypatch.setattr(type(gui.ctx.paths), "templates_dir", property(lambda self: tmp_path))
    try:
        assert gui.ctx.run_command("template.save_current")
        dialog = TemplateDialog(gui.ctx, gui.window)
        for row in range(dialog.list.count()):
            if dialog.list.item(row).data(Qt.ItemDataRole.UserRole) == "user.要刪的":
                dialog.list.setCurrentRow(row)
        monkeypatch.setattr(hold_confirm, "_run_dialog", lambda _d: False)
        dialog.delete_current()
        assert "user.要刪的" in TEMPLATES  # 取消：還在
        monkeypatch.setattr(hold_confirm, "_run_dialog", lambda _d: True)
        dialog.delete_current()
        assert "user.要刪的" not in TEMPLATES
    finally:
        TEMPLATES.unregister_owner("user")


def test_deleting_a_workspace_needs_the_hold_confirmation(gui, monkeypatch) -> None:
    from PySide6.QtWidgets import QInputDialog

    from qcs.gui.workspaces import WorkspaceDialog

    manager = gui.window.workspaces
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("暫時的", True))
    manager.prompt_and_save()
    dialog = WorkspaceDialog(manager, gui.window)
    dialog.fill(select="user.暫時的")
    monkeypatch.setattr(hold_confirm, "_run_dialog", lambda _d: False)
    dialog.delete_selected()
    assert manager.ctx.workspaces.get("暫時的") is not None
    monkeypatch.setattr(hold_confirm, "_run_dialog", lambda _d: True)
    dialog.delete_selected()
    assert manager.ctx.workspaces.get("暫時的") is None


# ── 進行中指示 ───────────────────────────────────────────
def test_the_busy_indicator_only_runs_while_there_is_work(gui, qtbot) -> None:
    motion(gui, "on")
    busy = BusyIndicator(gui.ctx)
    qtbot.addWidget(busy)
    busy.show()
    assert not busy.animating()  # 沒有工作：不跑
    busy.set_active(True)
    assert busy.animating()
    busy.set_active(False)
    assert not busy.animating()
    busy.set_active(True)
    busy.hide()
    assert not busy.animating()  # 隱藏也停
    busy.show()
    assert busy.animating()


def test_the_busy_indicator_is_still_when_motion_is_not_on(gui, qtbot) -> None:
    for mode in ("reduced", "off"):
        motion(gui, mode)
        busy = BusyIndicator(gui.ctx, style="dots")
        qtbot.addWidget(busy)
        busy.show()
        busy.set_active(True)
        assert busy.active() and not busy.animating()  # 看得出進行中，但不動
        busy.grab()  # 畫得出來


def test_the_busy_wave_ticks_evenly(qtbot) -> None:
    # 20 毫秒以上的粗略計時器在 Windows 只有 15.6 毫秒的解析度，連續的波形會忽快忽慢
    busy = BusyIndicator()
    qtbot.addWidget(busy)
    assert busy._timer.timerType() == Qt.TimerType.PreciseTimer


def test_the_busy_ring_turns_a_little_at_a_time(gui, qtbot, monkeypatch) -> None:
    """一圈約一秒，每格只轉十幾度：看起來是連續的，不是一格一格跳。"""
    from qcs.gui.widgets import busy as busy_module

    motion(gui, "on")
    ring = BusyIndicator(gui.ctx, style="ring")
    qtbot.addWidget(ring)
    assert ring.width() == ring.height()
    ring.show()
    ring.set_active(True)
    now = busy_module.time.monotonic()
    monkeypatch.setattr(busy_module.time, "monotonic", lambda: now)
    images, turned = [], []
    for _ in range(12):
        images.append(ring.grab().toImage())
        turned.append(ring.turn())
        now += ring._timer.interval() / 1000
    steps = [(b - a) % 1 for a, b in pairwise(turned)]
    assert all(0.02 < step < 0.05 for step in steps), steps  # 7°～18°
    assert all(a != b for a, b in pairwise(images))  # 每一格真的畫得不一樣


def test_the_busy_ring_stays_round_in_a_wider_cell(gui, qtbot) -> None:
    """結果狀態那一格要放得下最寬的記號，可能比環寬：環仍是圓的，在正中間。"""
    ring = BusyIndicator(gui.ctx, style="ring")
    qtbot.addWidget(ring)
    ring.setFixedWidth(ring.height() + 6)
    image = QImage(ring.size(), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    ring.render(image, renderFlags=QWidget.RenderFlag.DrawChildren)  # 不畫底色，只留下環
    inked = [
        (x, y)
        for x in range(image.width())
        for y in range(image.height())
        if image.pixelColor(x, y).alpha() > 0
    ]
    (left, right), (top, bottom) = ((min(v), max(v)) for v in zip(*inked, strict=True))
    assert right - left == bottom - top
    assert left == image.width() - 1 - right


class _SixtyHertzClock:
    """假的計時器：每一拍剛好 16.7 ms，和電腦忙不忙無關。"""

    def start(self) -> None:
        pass

    def restart(self) -> int:
        return 16

    def nsecsElapsed(self) -> int:
        return 16_700_000


def test_a_spring_value_advances_by_the_real_elapsed_time(gui, monkeypatch) -> None:
    # 每一拍都捨去不足一毫秒的零頭，動畫就會比設定的慢，更新率越高慢越多
    gui.ctx.settings.set("appearance.motion", "on")
    spring = SpringValue(gui.ctx, response=30.0)
    spring._clock = _SixtyHertzClock()
    steps = []
    monkeypatch.setattr(spring._spring, "step", steps.append)
    spring.retarget(1.0)
    spring._timer.stop()
    for _ in range(60):
        spring._tick()
    assert sum(steps) == pytest.approx(60 * 0.0167)


def test_the_status_bar_shows_the_busy_indicator_while_a_run_is_in_progress(gui) -> None:
    window = gui.window
    assert not window.busy.isVisibleTo(window)
    gui.ctx.results.set_running(True)
    assert window.busy.active()
    gui.ctx.results.set_running(False)
    assert not window.busy.active()


# ── 進度環 ───────────────────────────────────────────────
def test_the_ring_clamps_its_value(gui, qtbot) -> None:
    ring = ProgressRing(gui.ctx)
    qtbot.addWidget(ring)
    ring.setValue(-1)
    assert ring.value() == 0.0
    ring.setValue(0.4)
    assert ring.value() == pytest.approx(0.4)
    ring.setValue(7)
    assert ring.value() == 1.0
    ring.grab()


def test_exporting_reports_real_progress_one_figure_at_a_time(gui, tmp_path) -> None:
    from qcs.gui.export import ExportOptions, export_figures

    gui.ctx.run_command("template.load.bell.phi_plus")
    calls: list[tuple[int, int]] = []
    options = ExportOptions(("circuit_own", "circuit_qiskit"), dpi=60, folder=tmp_path)
    export_figures(gui.ctx, options, lambda done, total: calls.append((done, total)))
    assert calls == [(0, 2), (1, 2), (2, 2)]


def test_the_export_dialog_shows_a_ring_while_exporting(gui, tmp_path) -> None:
    from qcs.gui.dialogs.export_dialog import ExportDialog

    gui.ctx.run_command("template.load.bell.phi_plus")
    dialog = ExportDialog(gui.ctx, gui.window)
    dialog.show()
    for key, box in dialog.checks.items():
        box.setChecked(key in ("circuit_own", "circuit_qiskit"))
    dialog.folder.setText(str(tmp_path))
    dialog.dpi.setValue(72)
    values: list[float] = []
    original = dialog.ring.setValue
    dialog.ring.setValue = lambda v: (values.append(v), original(v))[1]
    dialog.do_export()
    assert values[0] == 0.0 and values[-1] == 1.0 and values == sorted(values)
    assert dialog.go.isEnabled()  # 匯出完（視窗關了）按鈕還原


def test_a_failed_export_hides_the_ring_and_re_enables_the_button(gui, tmp_path) -> None:
    from qcs.gui.dialogs.export_dialog import ExportDialog

    dialog = ExportDialog(gui.ctx, gui.window)
    dialog.show()
    for box in dialog.checks.values():
        box.setChecked(False)
    dialog.do_export()  # 沒有勾任何圖：會說明原因
    assert dialog.go.isEnabled() and not dialog.ring.isVisible()


# ── 複製回饋 ─────────────────────────────────────────────
def test_copy_feedback_swaps_the_label_then_restores_it(gui, qtbot) -> None:
    button = QPushButton("複製")
    qtbot.addWidget(button)
    flash_copied(button, gui.ctx, ms=80)
    assert "已複製" in button.text() and button.property("qcsFeedback") == "copied"
    qtbot.waitUntil(lambda: button.text() == "複製", timeout=2000)
    assert button.property("qcsFeedback") is None


def test_pressing_copy_twice_keeps_the_feedback_until_the_last_press(gui, qtbot) -> None:
    button = QPushButton("複製")
    qtbot.addWidget(button)
    flash_copied(button, gui.ctx, ms=120)
    qtbot.wait(70)
    flash_copied(button, gui.ctx, ms=120)
    qtbot.wait(70)  # 第一次的計時到了，但第二次還沒
    assert "已複製" in button.text()
    qtbot.waitUntil(lambda: button.text() == "複製", timeout=2000)


def test_copy_feedback_survives_the_button_being_destroyed(gui, qtbot) -> None:
    button = QPushButton("複製")
    flash_copied(button, gui.ctx, ms=30)
    button.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qtbot.wait(80)  # 計時到了不會出錯


def test_the_code_panel_and_numbers_panel_copy_buttons_give_feedback(gui, monkeypatch) -> None:
    from PySide6.QtGui import QClipboard

    from tests.gui.test_results_round10 import give_result, numbers_panel

    # 測試不要覆蓋桌面的剪貼簿；同時比對實際送出的文字，避免只有「已複製」提示。
    copied = []
    monkeypatch.setattr(QClipboard, "setText", lambda _clipboard, text: copied.append(text))
    # 測試視窗不會啟動桌面版的引擎載入器，先讓程式碼面板進到可複製狀態。
    gui.window._on_qiskit_ready("test", "test")
    code = gui.window.docking.docks["code.view"].widget()
    code.copy_button.click()
    assert "已複製" in code.copy_button.text()
    assert copied == [code.current_text()] and copied[0]

    result = give_result(gui, config_hash=gui.ctx.current_config_hash())
    button = numbers_panel(gui).findChild(QPushButton, "NumbersCopy")
    assert button.isVisible() and button.isEnabled()
    button.click()
    assert "已複製" in button.text()
    assert len(copied) == 2 and f"shots\t{result.shots}\t" in copied[1]
    assert f"F\t{result.fidelity:.6f}\t" in copied[1]
