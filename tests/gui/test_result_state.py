"""模擬結果的狀態（有效／過期／執行中）、雙基底、X 基底不改動使用者的電路、底部摘要。"""

from __future__ import annotations

import pytest
from PySide6.QtGui import QColor

from qcs.gui.canvas.view import CircuitView
from qcs.gui.panels.code_panel import qasm2_code, qasm_code
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui


def panel(gui, panel_id):
    return gui.window.docking.docks[panel_id].widget()


def canvas(gui) -> CircuitView:
    return panel(gui, "circuit.canvas").findChild(CircuitView)


def run_and_wait(gui, qtbot) -> None:
    before = gui.ctx.results.result
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(
        lambda: (
            gui.ctx.results.result is not None
            and gui.ctx.results.result is not before
            and not gui.ctx.results.running
        ),
        timeout=120000,
    )


@pytest.fixture
def ran(gui, qtbot):
    apply_bell_noise_preset(gui.ctx)
    run_and_wait(gui, qtbot)
    return gui


def faded(widget) -> bool:
    effect = widget.graphicsEffect()
    return effect is not None and effect.opacity() == pytest.approx(0.6)


# (a) 執行 → 修改電路 → 過期、圖表變暗；(b) Undo 回原狀 → 自動恢復有效
def test_edit_makes_result_stale_and_undo_restores_valid(ran) -> None:
    hist = panel(ran, "results.histogram")
    assert ran.ctx.result_state() == "valid" and hist.status_bar.state == "valid"
    assert not faded(hist._fade_target)

    canvas(ran).drop_gate("z", 3, 0)
    assert ran.ctx.result_state() == "stale"
    assert hist.status_bar.state == "stale" and hist.status_bar.rerun.isVisibleTo(hist.status_bar)
    assert faded(hist._fade_target)

    assert ran.ctx.document.undo()  # 回到原狀：電路與設定都和執行時一樣
    assert ran.ctx.result_state() == "valid"
    assert hist.status_bar.state == "valid" and not faded(hist._fade_target)


# (c) 只改 shots → 過期；改回去 → 有效
def test_changing_only_shots_makes_result_stale(ran) -> None:
    hist = panel(ran, "results.histogram")
    shots = ran.ctx.settings.get("sim.shots")
    ran.ctx.settings.set("sim.shots", shots * 2)
    assert ran.ctx.result_state() == "stale" and faded(hist._fade_target)
    ran.ctx.settings.set("sim.shots", shots)
    assert ran.ctx.result_state() == "valid"


def test_the_mark_is_green_for_a_current_result_and_orange_for_an_old_one(ran) -> None:
    tokens, icon = ran.theme.tokens, panel(ran, "results.histogram").status_bar.icon

    def color() -> QColor:
        return icon.palette().color(icon.foregroundRole())

    assert icon.text() == "✓" and color() == QColor(tokens["color.success"])
    canvas(ran).drop_gate("z", 3, 0)
    assert icon.text() == "⚠" and color() == QColor(tokens["color.warning"])


def test_run_button_is_disabled_while_running(gui) -> None:
    gui.ctx.results.set_running(True)
    assert gui.ctx.result_state() == "running"
    assert not gui.ctx.commands.get("sim.run").when(type("C", (), {"app": gui.ctx})())
    gui.ctx.results.set_running(False)


@pytest.mark.parametrize("safe_mode", [False, True])
def test_startup_warning_survives_the_release_notes_offer(
    qapp, qtbot, paths, monkeypatch, safe_mode
):
    from qcs.app.paths import resolve_paths
    from tests.gui.test_autosave import RESTORE, run_startup

    paths.ensure_dirs()
    existing = resolve_paths(program=paths.program)
    if not safe_mode:
        existing.settings_file.write_bytes(b"{bad")
    window, _ = run_startup(qapp, qtbot, existing, monkeypatch, RESTORE, safe_mode=safe_mode)
    try:
        assert window.whatsnew_button.isVisibleTo(window.statusBar())
        expected = window.ctx.tr("status.safe_mode") if safe_mode else "settings.bad.json"
        assert expected in window.statusBar().currentMessage()
        assert expected in window.status_message.full_text()
        assert window.status_message.isVisible() and window.status_message.width() > 100
        if not safe_mode:
            assert existing.settings_file.with_suffix(".bad.json").read_bytes() == b"{bad"
    finally:
        window.close()


def test_automatic_update_keeps_the_current_warning(gui, qtbot, monkeypatch):
    from tests.gui.test_update_notice import UPDATES, use_finder

    use_finder(monkeypatch, gui, (UPDATES, True))
    message = gui.ctx.tr("status.safe_mode")
    gui.window.statusBar().showMessage(message, 30000)
    gui.window.start_update_check()
    qtbot.waitUntil(gui.window.update_button.isVisible, timeout=5000)
    assert gui.window.status_message.full_text() == message


def test_temporary_message_gets_visible_pixels_and_restores_summary(gui, qtbot) -> None:
    window = gui.window
    window.resize(1280, 720)
    bar = window.statusBar()
    bar.clearMessage()
    qtbot.waitUntil(lambda: window.qubits_label.isVisible())
    message = "settings.bad.json  " * 48
    bar.showMessage(message, 10000)
    label = window.status_message
    qtbot.waitUntil(lambda: label.isVisible() and label.width() > 100, timeout=1000)
    assert window.qubits_label.isVisible() and window.depth_label.isVisible()
    assert not window.run_label.isVisible()
    assert label.isVisibleTo(window) and label.width() > 100
    assert label.full_text() == label.toolTip() == bar.currentMessage() == message
    assert window.ready_label.isVisibleTo(window)
    original = label.grab().toImage()
    bar.showMessage("A different notice", 10000)
    assert original != label.grab().toImage()
    bar.clearMessage()
    assert not label.isVisible() and window.qubits_label.isVisible()
    assert window.run_label.isVisible()
    bar.showMessage("Short notice", 40)
    qtbot.waitUntil(lambda: not label.isVisible() and window.run_label.isVisible())


def test_in_progress_summary_does_not_reuse_previous_counts_or_finish_time(ran) -> None:
    from qcs.app.edits import AddQubit

    window, ctx = ran.window, ran.ctx
    ctx.document.execute(AddQubit())
    canvas(ran).drop_gate("z", 3, 0)
    ctx.settings.set("sim.shots", 777)
    ctx.results.set_running(True)
    try:
        summary = window.run_label.full_text()
        assert "3 位元" in summary and f"深度 {ctx.document.model.depth()}" in summary
        assert "777 shots" in summary and "4096" not in summary
        assert ":" not in summary and window.ready_label.text() == ctx.tr(
            "status.run_summary.running"
        )
        ctx.document.execute(AddQubit())
        ctx.results.set_progress(0.7, "")
        assert window.run_label.full_text() == summary
    finally:
        ctx.results.set_running(False)
    assert "已過期" in window.run_label.full_text()
    assert window.ready_label.text() == ctx.tr("status.ready")


def test_first_run_has_live_status_before_a_result_exists(gui) -> None:
    gui.window._on_qiskit_ready("2.6.2", "0.18.4")
    gui.ctx.results.set_running(True)
    try:
        assert gui.window.ready_label.text() == gui.ctx.tr("status.run_summary.running")
        versions = gui.window.qiskit_label.text()
        assert "2.6.2" in versions and "0.18.4" in versions
        assert gui.ctx.tr("status.ready") not in versions
        assert gui.window.run_label.full_text()
    finally:
        gui.ctx.results.set_running(False)
    assert not gui.window.run_label.full_text()


def test_bottom_status_shows_summary_and_marks_stale(ran) -> None:
    text = ran.window.run_label.full_text()
    for part in ("2 位元", "深度", "4096 shots", "含雜訊模擬", "seed 42", "完成"):
        assert part in text, text
    canvas(ran).drop_gate("z", 3, 0)
    assert "已過期" in ran.window.run_label.full_text()


# (d) 兩種基底都算：一次執行同時有 Z 與 X；在圖表上切換 Z／X 不重新執行
def test_switching_basis_in_chart_does_not_rerun(ran) -> None:
    ctx = ran.ctx
    assert set(ctx.results.result.bases) == {"Z", "X"}
    result_before = ctx.results.result
    runs = []
    ctx.results.run_state_changed.connect(lambda: runs.append(1))
    hist = panel(ran, "results.histogram")
    hist.basis_control.set_value("X")
    hist._set_basis("X")
    hist._set_basis("Z")
    assert ctx.results.result is result_before and not ctx.results.running and runs == []


def test_the_running_mark_spins_smoothly_and_the_text_stays_put(ran) -> None:
    from PySide6.QtWidgets import QApplication

    ran.ctx.settings.set("appearance.motion", "on")
    ran.window.show()
    bar = panel(ran, "results.histogram").status_bar
    QApplication.processEvents()
    assert bar.state == "valid" and not bar.spinner.isVisible() and not bar.spinner.animating()
    text_at = bar.text.x()

    ran.ctx.results.set_running(True)
    QApplication.processEvents()
    assert bar.state == "running" and not bar.icon.isVisible()
    assert bar.spinner.isVisible() and bar.spinner.animating()
    assert bar.spinner._timer.interval() <= 34  # 一秒三十格；以前一秒十格，看起來一頓一頓
    assert bar.text.x() == text_at  # 記號換了，後面的字不能左右跳

    ran.ctx.results.set_running(False)
    QApplication.processEvents()
    assert bar.icon.isVisible() and not bar.spinner.isVisible() and not bar.spinner.animating()


# (e) X 基底測量：H 只加在模擬用的電路複本上，使用者的電路與 QASM 不會多出 H
def test_x_basis_measurement_does_not_modify_user_circuit_or_qasm(gui, qtbot) -> None:
    canvas(gui).drop_gate("x", 0, 0)
    gui.ctx.settings.set("sim.run_both_bases", False)
    gui.ctx.settings.set("sim.basis", "X")
    ops_before = [(op.gate, op.qubits) for op in gui.ctx.document.model.operations]
    qasm3_before, qasm2_before = qasm_code(gui.ctx), qasm2_code(gui.ctx)
    run_and_wait(gui, qtbot)
    assert set(gui.ctx.results.result.bases) == {"X"}
    assert [(op.gate, op.qubits) for op in gui.ctx.document.model.operations] == ops_before
    assert (qasm_code(gui.ctx), qasm2_code(gui.ctx)) == (qasm3_before, qasm2_before)
    assert not any(line.strip().startswith("h ") for line in qasm_code(gui.ctx).split("\n"))
    assert gui.ctx.result_state() == "valid"  # 執行本身沒有動到電路，所以不會自己變成過期


def test_no_result_widget_becomes_a_stray_top_level_window(ran) -> None:
    """回歸：狀態列沒放進版面時，一有結果就會變成獨立的小視窗跳出來。"""
    from PySide6.QtWidgets import QApplication

    strays = [
        w
        for w in QApplication.topLevelWidgets()
        if w.isVisible()
        and w.objectName() in {"ResultStatusBar", "ResultStatusIcon", "ResultStatusText"}
    ]
    assert strays == []


def test_status_bar_has_three_groups_and_elides_long_text_with_tooltip(ran) -> None:
    from PySide6.QtWidgets import QApplication

    from qcs.gui.main_window import MIN_WINDOW_SIZE

    window = ran.window
    label = window.run_label
    window.resize(1360, 820)
    window.show()
    QApplication.processEvents()
    summary = label.full_text()
    assert summary and label.width() >= label.fontMetrics().horizontalAdvance(summary)

    # 完成通知或狀態向量可能稍後才到，會重新產生摘要。只替這個測試視窗加長
    # 摘要格式，不直接改標籤，讓每次更新都能保留預期的長文字。
    suffix = " · " + "很長的摘要" * 30
    key = "status.run_summary"
    ran.ctx.catalog.add({key: ran.ctx.tr(key) + suffix})
    window.resize(*MIN_WINDOW_SIZE)
    ran.ctx.results.run_state_changed.emit()
    QApplication.processEvents()
    assert label.toolTip() == label.full_text() == summary + suffix
    assert 0 < label.width() < label.fontMetrics().horizontalAdvance(summary + suffix)
    for label in (window.qubits_label, window.depth_label, window.qiskit_label, window.ready_label):
        assert label.isVisibleTo(window)  # 重要的狀態不會被擠掉
