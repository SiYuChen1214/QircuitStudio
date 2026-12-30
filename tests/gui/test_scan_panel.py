"""「掃描」面板：選掃描對象、範圍輸入（算式與角度單位）、執行、曲線、CSV、錯誤說明。"""

from __future__ import annotations

import json
import math

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionFrame

from qcs.app.edits import AddOperation, AddQubit, RemoveLastQubit, SetVariable
from qcs.core.model.experiment import NoiseRule
from qcs.gui.panels import noise_panel, scan_panel
from qcs.gui.panels.scan_panel import ScanPanel
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui

PANEL = "results.scan"


@pytest.fixture(autouse=True)
def threads_not_processes(monkeypatch):
    """大部分測試用執行緒算（快）；行程版有自己的測試。"""
    monkeypatch.setattr(ScanPanel, "USE_PROCESS", False)


def panel_of(gui):
    dock = gui.window.docking.docks[PANEL]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def ry(gui) -> None:
    gui.ctx.document.execute(SetVariable("theta", 0.0))
    gui.ctx.document.execute(AddOperation("ry", (0,), params=("theta",)))


def pick(panel, kind: str, name: str) -> None:
    panel.axis_box.setCurrentIndex(panel._axes.index((kind, name)))


def run_and_wait(panel, qtbot) -> None:
    before = panel._result
    assert panel.run(), panel.note.text()
    qtbot.waitUntil(lambda: not panel.running and panel._result is not before, timeout=120000)


def test_the_panel_is_registered_and_starts_empty(gui) -> None:
    from qcs.app.workspaces import ALL_PANELS, BUILTINS

    assert PANEL in gui.window.docking.docks and PANEL in ALL_PANELS
    assert gui.ctx.commands.get(f"view.show_panel.{PANEL}") is not None
    for command in ("scan.run", "scan.export_csv"):
        assert gui.ctx.commands.get(command) is not None
        assert gui.ctx.tr(f"cmd.{command}") != f"cmd.{command}"
    assert PANEL in next(b for b in BUILTINS if b.id == "builtin.analysis").panels
    panel = panel_of(gui)
    assert panel.stack.currentWidget() is panel.empty and not panel.export_button.isEnabled()


def test_the_axis_list_follows_the_circuit_and_the_noise(gui) -> None:
    panel = panel_of(gui)
    assert [a for a in panel._axes if a[0] == "parameter"] == []
    assert ("noise", "p2") in panel._axes and ("noise", "readout") in panel._axes
    ry(gui)
    assert ("parameter", "theta") in panel._axes
    noise_panel.set_rules(gui.ctx, [NoiseRule.make("amplitude_damping", gamma=0.1)])
    assert ("noise", "rule:0:gamma") in panel._axes
    gui.ctx.settings.set("sim.noise_enabled", False)
    assert not any(kind == "noise" for kind, _ in panel._axes)
    gui.ctx.settings.set("sim.noise_enabled", True)
    noise_panel.use_fake_backend(gui.ctx, "FakeManilaV2")  # 假後端：雜訊強度不能掃
    assert not any(kind == "noise" for kind, _ in panel._axes)


def test_the_full_name_of_the_target_is_in_the_tooltip(gui) -> None:
    """變數名稱可以很長，選單放不下時會縮略，完整的名稱要讀得到。"""
    gui.ctx.document.execute(SetVariable("rotation_angle_of_the_first_layer", 0.5))
    gui.ctx.document.execute(
        AddOperation("rx", (0,), params=("rotation_angle_of_the_first_layer",))
    )
    box = panel_of(gui).axis_box
    assert box.count() > 1 and "rotation_angle" in box.itemText(0)
    for index in (0, 1, 0):
        box.setCurrentIndex(index)
        assert box.toolTip() == box.currentText()


def test_a_noise_sweep_draws_the_analytic_fidelity_curve(gui, qtbot) -> None:
    bell(gui)
    gui.ctx.settings.set("sim.p1", 0.01)
    panel = panel_of(gui)
    pick(panel, "noise", "p2")
    assert panel.start.text() == "0" and panel.stop.text() == "0.2"
    panel.points.setValue(11)
    run_and_wait(panel, qtbot)
    result = panel._result
    analytic = (1 - result.x) * (1 - 0.01 / 2) + result.x / 4
    assert np.max(np.abs(result.series["fidelity"] - analytic)) < 1e-10
    assert panel.stack.currentWidget() is panel.figure and panel.export_button.isEnabled()
    assert len(panel.figure.figure.axes[0].lines) == 1  # 保真度一條線
    panel._set_metric("expval")  # 預設的 Pauli 算式是 ZZ
    labels = [t.get_text() for t in panel.figure.figure.axes[0].get_legend().get_texts()]
    assert any("〈ZZ〉" in text for text in labels) and len(labels) == 2


def ry_degrees(gui) -> None:
    """在「角度單位：度」下輸入 theta：電路裡存成 (theta)*pi/180，theta 就是度。"""
    gui.ctx.document.execute(SetVariable("theta", 0.0))
    gui.ctx.document.execute(AddOperation("ry", (0,), params=("(theta)*pi/180",)))


def test_a_radian_parameter_defaults_to_zero_to_two_pi(gui, qtbot) -> None:
    ry(gui)
    panel = panel_of(gui)
    pick(panel, "parameter", "theta")
    assert (panel.start.text(), panel.stop.text()) == ("0", "2*pi")
    panel.stop.setText("pi")  # 範圍可以寫算式
    panel.points.setValue(9)
    run_and_wait(panel, qtbot)
    assert panel._result.x[-1] == pytest.approx(math.pi)
    assert panel._x_label(panel._result) == "theta (rad)"


def test_a_degree_parameter_is_scanned_in_degrees(gui, qtbot) -> None:
    """回歸：閘裡寫 (theta)*pi/180 時 theta 是度。以前把 0～2π 當弧度填進去，角度只有約 0.1 弧度，
    曲線是平的（使用者回報「機率曲線沒有正弦」）。"""
    ry_degrees(gui)
    gui.ctx.settings.set("sim.noise_enabled", False)
    panel = panel_of(gui)
    pick(panel, "parameter", "theta")
    assert (panel.start.text(), panel.stop.text()) == ("0", "360")
    assert "度" in panel.range_hint.text()
    panel.points.setValue(37)
    run_and_wait(panel, qtbot)
    r = panel._result
    assert r.x[-1] == pytest.approx(360.0) and panel._x_label(r) == "theta (deg)"
    expected = np.sin(np.radians(r.x) / 2) ** 2  # RY(θ°)|0⟩ 的 P(1)
    assert np.max(np.abs(r.series["p_ideal:10"] - expected)) < 1e-12
    assert np.max(r.series["p_ideal:10"]) > 0.99  # 真的掃過一整圈，不是平的


def test_the_default_range_follows_how_the_gate_writes_theta(gui) -> None:
    ry(gui)
    panel = panel_of(gui)
    pick(panel, "parameter", "theta")
    assert panel.stop.text() == "2*pi"
    gui.ctx.document.execute(AddOperation("ry", (1,), params=("(theta)*pi/180",)))  # 又加一個用度的
    assert "弧度" in panel.range_hint.text() and "度" in panel.range_hint.text()  # 兩種都有


def test_the_default_observable_follows_the_number_of_qubits(gui) -> None:
    """自動填的 ZZ 要跟著位元數變；不然加一個位元，按執行就只得到「長度不對」。"""
    bell(gui)
    ry(gui)
    panel = panel_of(gui)
    assert panel.pauli.text() == "ZZ"
    gui.ctx.document.execute(AddQubit())
    assert panel.pauli.text() == "ZZZ"
    panel.pauli.setText("XXI")  # 使用者自己寫的不動
    gui.ctx.document.execute(AddQubit())
    assert panel.pauli.text() == "XXI"


def test_bad_input_is_explained_on_the_panel(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    pick(panel, "noise", "p2")
    panel.stop.setText("abc")
    assert panel.run() is False and panel.error.text()
    panel.stop.setText("")
    assert panel.run() is False and "不能是空的" in panel.error.text()
    panel.stop.setText("1.5")  # 機率不能超過 1：在工作裡檢查，白話說明寫在面板上
    assert panel.run() is True
    # 執行緒結束時，它送出的訊號可能還沒處理，文字還是舊的；要等訊號都處理完
    qtbot.waitUntil(lambda: not scan_panel._JOBS, timeout=60000)
    assert "必須介於 0 到 1" in panel.error.text() and panel._result is None
    panel.stop.setText("0.2")
    panel.pauli.setText("ZZZ")  # 位元數不對
    assert panel.run() is True
    qtbot.waitUntil(lambda: not scan_panel._JOBS, timeout=60000)
    assert panel._result is None
    assert "「ZZZ」有 3 個字" in panel.error.text()


def test_probability_and_expectation_curves_for_a_parameter(gui, qtbot) -> None:
    ry(gui)
    gui.ctx.settings.set("sim.noise_enabled", False)
    panel = panel_of(gui)
    pick(panel, "parameter", "theta")
    panel.pauli.setText("ZI")  # q0 的 Z（最左邊是 q0）
    panel.points.setValue(21)
    run_and_wait(panel, qtbot)
    r = panel._result
    assert not r.noisy and set(panel.metric_control.value for _ in [0]) <= {
        "fidelity",
        "prob",
        "expval",
    }
    # 理想的曲線：沒有保真度，預設落在機率或期望值
    assert panel._metric in ("prob", "expval")
    panel._set_metric("expval")
    assert np.max(np.abs(r.series["expval_ideal"] - np.cos(r.x))) < 1e-12
    panel._set_metric("prob")
    assert len(panel.figure.figure.axes[0].lines) == 4  # 2 個位元：|00⟩…|11⟩ 各一條（理想）


def test_csv_export(gui, qtbot, tmp_path) -> None:
    bell(gui)
    panel = panel_of(gui)
    pick(panel, "noise", "p2")
    panel.points.setValue(5)
    run_and_wait(panel, qtbot)
    out = panel.export_csv(tmp_path / "scan.csv")
    assert out is not None
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # utf-8-sig：Excel 直接開得起來
    lines = raw.decode("utf-8-sig").splitlines()
    assert lines[0].split(",")[0] == "p2" and "fidelity" in lines[0] and len(lines) == 6
    assert float(lines[-1].split(",")[0]) == pytest.approx(0.2)


def test_csv_header_names_the_unit_of_the_scanned_value(gui, qtbot, tmp_path) -> None:
    ry_degrees(gui)
    panel = panel_of(gui)
    pick(panel, "parameter", "theta")
    panel.points.setValue(3)
    run_and_wait(panel, qtbot)
    lines = panel.export_csv(tmp_path / "a.csv").read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].split(",")[0] == "theta (deg)"
    assert [float(line.split(",")[0]) for line in lines[1:]] == pytest.approx([0, 180, 360])


def test_a_result_goes_stale_when_the_circuit_changes(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    pick(panel, "noise", "p2")
    run_and_wait(panel, qtbot)
    assert not panel.is_stale()
    gui.ctx.document.execute(AddOperation("x", (0,)))
    assert panel.is_stale() and "舊的結果" in panel.note.text()


def test_a_result_goes_stale_when_the_noise_it_was_computed_with_changes(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    pick(panel, "noise", "p2")
    run_and_wait(panel, qtbot)
    settings = gui.ctx.settings
    settings.set("sim.p2", 0.2)  # 正在掃的強度：曲線本來就涵蓋它
    settings.set("sim.shots", 512)  # 掃描是精確值，不取樣
    assert not panel.is_stale()
    before = settings.get("sim.p1")
    settings.set("sim.p1", 0.2)  # 固定住的強度：曲線是用舊的值算的
    assert panel.is_stale() and "舊的結果" in panel.note.text()
    settings.set("sim.p1", before)  # 改回來：結果又對得上，說明也要收掉
    assert not panel.is_stale() and "舊的結果" not in panel.note.text()


def test_changing_the_noise_while_scanning_marks_the_result_as_old(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    pick(panel, "noise", "p2")
    assert panel.run()
    gui.ctx.settings.set("sim.p1", 0.2)
    qtbot.waitUntil(lambda: not panel.running and panel._result is not None, timeout=120000)
    QApplication.processEvents()
    assert panel.is_stale() and "舊的結果" in panel.note.text()


def test_the_scan_runs_in_the_worker_process_and_can_be_cancelled(gui, qtbot, monkeypatch) -> None:
    monkeypatch.setattr(ScanPanel, "USE_PROCESS", True)
    bell(gui)
    panel = panel_of(gui)
    pick(panel, "noise", "p2")
    panel.prestart_worker()
    qtbot.waitUntil(lambda: panel._worker is not None and panel._worker.alive, timeout=30000)
    panel.points.setValue(2000)  # 夠多，一定來得及取消
    assert panel.run()
    qtbot.waitUntil(lambda: panel.cancel_button.isVisibleTo(panel), timeout=5000)
    panel.cancel()
    qtbot.waitUntil(lambda: not scan_panel._JOBS, timeout=30000)
    assert panel.note.text() == gui.ctx.tr("scan.cancelled") and panel._result is None
    panel.points.setValue(5)
    run_and_wait(panel, qtbot)  # 行程被結束後，下一次自動重開
    assert panel._result is not None
    panel._worker.stop()


# ── 圖要看得到橫軸 ─────────────────────────────────────
def scanned(gui, qtbot, window, ratio):
    gui.window.resize(*window)
    docking = gui.window.docking
    docking.set_canvas_ratio(docking.CANVAS_RATIOS[ratio])
    bell(gui)
    ry(gui)
    panel = panel_of(gui)
    qtbot.wait(30)
    empty = bottom_in(panel, panel.empty.body_label)
    pick(panel, "parameter", "theta")
    panel.points.setValue(5)
    run_and_wait(panel, qtbot)
    qtbot.wait(30)
    assert panel.figure.isVisible()
    return panel, empty


def bottom_in(panel, widget) -> int:
    return widget.mapTo(panel, widget.rect().bottomLeft()).y() + 1


@pytest.mark.parametrize("window", [(1280, 720), (1280, 1100)])
def test_the_curve_ends_inside_the_visible_part(gui, qtbot, window) -> None:
    """面板多高由左邊那一長排選項決定。圖跟著變高的話只看得到上半部，橫軸在畫面外；
    還沒掃描時，說明文字也在畫面外。"""
    panel, empty = scanned(gui, qtbot, window, "results")
    area = panel.parentWidget().height()
    assert bottom_in(panel, panel.figure) <= area
    assert empty <= area


def test_the_curve_keeps_a_readable_height_when_there_is_little_room(gui, qtbot) -> None:
    panel, _empty = scanned(gui, qtbot, (1280, 720), "circuit")
    assert panel.figure.height() == scan_panel.RESULTS_FIGURE_MIN_HEIGHT


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_the_curve_is_wider_than_the_options_in_the_small_window(
    qapp, qtbot, paths, language
) -> None:
    """起點、終點兩格並排，以前把選項撐到 327 像素寬，圖只分到 214 像素。短短的數字不需要那麼寬。"""
    paths.data.mkdir(parents=True, exist_ok=True)
    values = {"ui.language": language}
    paths.settings_file.write_text(json.dumps({"format_version": 1, "values": values}), "utf-8")
    panel, _empty = scanned(make_gui(qapp, qtbot, paths), qtbot, (1280, 720), "results")
    assert panel.figure.width() > panel.axis_box.width()
    for field in (panel.start, panel.stop):
        room = field.style().subElementRect(
            QStyle.SubElement.SE_LineEditContents, _option(field), field
        )
        assert room.width() > field.fontMetrics().horizontalAdvance("0.123*pi")
    figure = panel.figure.canvas.figure
    assert figure.axes[0].bbox.width > 0.55 * figure.bbox.width


def _option(field) -> QStyleOptionFrame:
    option = QStyleOptionFrame()
    field.initStyleOption(option)
    return option


# ── 失敗原因、自動填的可觀測量、點數（#123） ──────────────
def test_the_failure_reason_stays_next_to_the_old_result_notice(gui, qtbot) -> None:
    bell(gui)
    panel = panel_of(gui)
    pick(panel, "noise", "p2")
    panel.points.setValue(5)
    run_and_wait(panel, qtbot)
    gui.ctx.document.execute(AddOperation("x", (0,)))  # 舊結果過期
    panel.pauli.setText("ZZZ")
    assert panel.run() is True
    qtbot.waitUntil(lambda: not scan_panel._JOBS, timeout=60000)
    QApplication.processEvents()
    assert "「ZZZ」有 3 個字" in panel.error.text() and panel.error.isVisibleTo(panel)
    assert "舊的結果" in panel.note.text()
    # 原因在按鈕下面、選項上面，矮的停靠區也看得到
    assert panel.error.mapTo(panel, panel.error.rect().topLeft()).y() < panel.axis_box.y() + (
        panel.axis_box.parentWidget().mapTo(panel, panel.axis_box.pos()).y()
    )
    panel.pauli.setText("ZZ")
    run_and_wait(panel, qtbot)
    assert not panel.error.text() and not panel.error.isVisibleTo(panel)


@pytest.mark.parametrize("legacy", [False, True])
def test_an_auto_filled_observable_still_follows_after_a_restart(gui, legacy) -> None:
    for _ in range(2):
        gui.ctx.document.execute(AddQubit())
    panel = panel_of(gui)
    state = panel.save_state()
    assert state["pauli"] == "ZZZZ"
    if legacy:  # 舊版存的狀態沒有這個欄位
        del state["pauli_auto"]
    while gui.ctx.document.model.num_qubits > 2:
        gui.ctx.document.execute(RemoveLastQubit())
    fresh = ScanPanel(gui.ctx)  # 重開：新的面板讀回狀態
    fresh.restore_state(state)
    assert fresh.pauli.text() == "ZZ"
    gui.ctx.document.execute(AddQubit())
    assert fresh.pauli.text() == "ZZZ"


def test_a_typed_observable_is_restored_and_left_alone(gui) -> None:
    panel = panel_of(gui)
    panel.pauli.setText("XX")
    state = panel.save_state()
    fresh = ScanPanel(gui.ctx)
    fresh.restore_state(state)
    gui.ctx.document.execute(AddQubit())
    assert fresh.pauli.text() == "XX"


@pytest.mark.parametrize(("points", "stop"), [(1, "0.2"), (5, "0")])
def test_a_single_point_is_refused_with_a_reason(gui, points, stop) -> None:
    bell(gui)
    panel = panel_of(gui)
    pick(panel, "noise", "p2")
    panel.points.setValue(points)
    panel.stop.setText(stop)
    assert panel.run() is False
    assert "至少需要 2 個" in panel.error.text() and panel._result is None
