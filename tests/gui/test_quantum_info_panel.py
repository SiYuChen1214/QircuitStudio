"""「量子資訊」面板：選項、數字、白話原因、背景算的過程保真度。"""

from __future__ import annotations

import math

import pytest
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation, AddQubit
from qcs.core.templates import TEMPLATES
from qcs.core.templates.user import refresh_user_templates, save_user_template
from qcs.gui.panels import quantum_info
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui

PANEL = "results.info"


def panel_of(gui):
    dock = gui.window.docking.docks[PANEL]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def wait_state(gui, qtbot) -> None:
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision, timeout=30000
    )


def value(panel, field) -> str:
    return panel.values[field].text()


def test_the_panel_is_registered_and_explains_itself_when_there_is_nothing_yet(gui) -> None:
    from qcs.app.workspaces import BUILTINS

    assert PANEL in gui.window.docking.docks
    assert gui.ctx.commands.get(f"view.show_panel.{PANEL}") is not None
    assert PANEL in next(b for b in BUILTINS if b.id == "builtin.analysis").panels
    panel = panel_of(gui)
    gui.ctx.results.statevector = None
    panel.refresh()
    assert panel.stack.currentWidget() is panel.empty and panel.empty.body_label.text()


def test_a_bell_circuit_shows_the_known_values(gui, qtbot) -> None:
    bell(gui)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    assert value(panel, "purity") == "1"
    assert value(panel, "entropy").startswith("0")
    assert value(panel, "entanglement_entropy") == "1 位元"
    assert value(panel, "negativity") == "0.5"
    assert value(panel, "concurrence") == "1"
    assert value(panel, "mutual_information") == "2 位元"
    assert value(panel, "schmidt").startswith("秩 2：0.7071, 0.7071")


def test_the_numbers_follow_the_circuit_by_themselves(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    assert value(panel, "entanglement_entropy") == "0 位元"  # |+⟩|0⟩ 是乘積態
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    wait_state(gui, qtbot)
    assert value(panel, "entanglement_entropy") == "1 位元"


def test_choosing_the_subsystem_changes_the_entanglement_numbers(gui, qtbot) -> None:
    for gate, qubits in (("h", (0,)), ("cx", (0, 1))):
        gui.ctx.document.execute(AddOperation(gate, qubits))
    gui.ctx.document.execute(AddQubit())  # 3 位元：Bell(q0,q1) ⊗ |0⟩
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    assert [b.text() for b in panel.subsystem_boxes] == ["q0", "q1", "q2"]
    assert value(panel, "entanglement_entropy") == "1 位元"  # A = {q0}
    panel.subsystem_boxes[2].setChecked(True)
    panel.subsystem_boxes[0].setChecked(False)  # A = {q2}：和其他位元沒有糾纏
    assert panel.selected_subsystem() == (2,)
    assert value(panel, "entanglement_entropy") == "0 位元"
    assert (
        value(panel, "concurrence") == "—"
        and "兩個量子位元" in panel.values["concurrence"].toolTip()
    )


def test_the_fidelity_against_a_chosen_reference(gui, qtbot) -> None:
    bell(gui)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    assert value(panel, "state_fidelity") == "—"  # 理想態對自己：沒有意義，而且說明了
    assert "沒有意義" in panel.values["state_fidelity"].toolTip()
    panel.reference_box.setCurrentIndex(panel.reference_box.findData("zero"))
    assert float(value(panel, "state_fidelity")) == pytest.approx(0.5, abs=1e-9)  # |⟨00|Φ⁺⟩|² = 1/2
    assert float(value(panel, "trace_distance")) == pytest.approx(math.sqrt(0.5), abs=1e-5)
    panel.reference_box.setCurrentIndex(panel.reference_box.findData("template:bell.phi_plus"))
    assert float(value(panel, "state_fidelity")) == pytest.approx(1.0, abs=1e-9)
    assert float(value(panel, "process_reference")) == pytest.approx(1.0, abs=1e-9)  # 同一個電路


def test_the_reference_list_matches_the_qubit_count(gui, qtbot) -> None:
    bell(gui)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    ids = {panel.reference_box.itemData(i) for i in range(panel.reference_box.count())}
    assert {"ideal", "zero", "plus", "template:bell.phi_plus", "template:ghz"} <= ids
    gui.ctx.document.execute(AddQubit())
    wait_state(gui, qtbot)
    ids = {panel.reference_box.itemData(i) for i in range(panel.reference_box.count())}
    assert "template:bell.phi_plus" not in ids and "template:ghz" in ids  # Bell 只有 2 位元
    titles = [panel.reference_box.itemText(i) for i in range(panel.reference_box.count())]
    assert all("template:" not in t for t in titles)


def test_a_long_template_name_does_not_push_the_panel_out_of_view(gui, qtbot) -> None:
    """選單的寬度以前照最長的範本名稱算，整個面板跟著變寬，右邊連同選單的箭頭都被切掉。"""
    name = "期末專題：含雜訊的量子傳態與糾錯碼比較，第二版修正稿（給組員看的）"
    folder = gui.ctx.paths.templates_dir
    save_user_template(folder, name, gui.ctx.document.model)
    try:
        assert refresh_user_templates(folder) == []
        gui.window.resize(1280, 720)
        bell(gui)
        wait_state(gui, qtbot)
        panel = panel_of(gui)
        gui.ctx.run_command("view.show_panel.results.info")
        QApplication.processEvents()
        box = panel.reference_box
        at = next(i for i in range(box.count()) if name in box.itemText(i))
        box.setCurrentIndex(at)
        QApplication.processEvents()
        assert box.visibleRegion().boundingRect().width() == box.width()
        assert name in box.toolTip()  # 選單裡放不下全名，提示要讀得到
    finally:
        TEMPLATES.unregister_owner("user")


def test_a_pauli_expression_gives_the_expectation_or_a_plain_error(gui, qtbot) -> None:
    bell(gui)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.pauli_input.setText("0.5*XX + YY")
    panel.pauli_input.editingFinished.emit()
    assert (
        "-0.500000" in panel.pauli_result.text()
        and "0.5 × ⟨XX⟩" in panel.pauli_result.text().replace("+0.5", "0.5")
    )
    panel.pauli_input.setText("ZZZ")
    panel.pauli_input.editingFinished.emit()
    assert "要寫滿 2 個字" in panel.pauli_result.text()
    panel.pauli_input.setText("")
    panel.pauli_input.editingFinished.emit()
    assert "Pauli 算式" in panel.pauli_result.text()


# ── 含雜訊 ───────────────────────────────────────────
def run_noisy(gui, qtbot) -> None:
    ctx = gui.ctx
    ctx.run_command("template.load.bell.phi_plus")
    apply_bell_noise_preset(ctx)
    assert ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: ctx.results.result is not None, timeout=120000)
    # 精確態是另外在背景算的，比模擬結果晚到：面板要等它就緒才會畫（機器忙的時候差很多）
    wait_state(gui, qtbot)


def test_the_noisy_state_has_lower_purity_no_entanglement_entropy_but_a_negativity(
    gui, qtbot
) -> None:
    run_noisy(gui, qtbot)
    panel = panel_of(gui)
    assert panel.source._buttons["noisy"].isEnabled()
    panel.source.set_value("noisy")
    panel.refresh()
    assert float(value(panel, "purity")) < 1.0
    assert (
        value(panel, "entanglement_entropy") == "—"
        and "純態" in panel.values["entanglement_entropy"].toolTip()
    )
    assert 0.0 < float(value(panel, "negativity")) < 0.5
    assert "純態" in panel.notes.text()  # 面板上也看得到為什麼沒有
    # 理想結果當參考：含雜訊的 ρ 對理想態，就是「數值」分頁的保真度 F
    assert float(value(panel, "state_fidelity")) == pytest.approx(
        gui.ctx.results.result.fidelity, abs=1e-9
    )


def test_the_process_fidelity_is_computed_in_the_background_and_matches_the_analytic_value(
    gui, qtbot
) -> None:
    """H（p1 = 0.01）→ CX（p2 = 0.05）：F_pro = (1−3p1/4)(1−15p2/16) + 3p1p2/64（手算的 Pauli 通道）。"""
    run_noisy(gui, qtbot)
    panel = panel_of(gui)
    p1, p2 = 0.01, 0.05
    expected = (1 - 0.75 * p1) * (1 - 15 * p2 / 16) + 3 * p1 * p2 / 64
    qtbot.waitUntil(lambda: "F_pro" in value(panel, "process_noisy"), timeout=60000)
    shown = value(panel, "process_noisy")
    assert float(shown.split("F_pro = ")[1].split("　")[0]) == pytest.approx(expected, abs=1e-6)
    d = 4
    assert float(shown.split("F_avg = ")[1]) == pytest.approx(
        (d * expected + 1) / (d + 1), abs=1e-6
    )


def test_a_stale_process_job_is_discarded_and_the_current_circuit_is_recomputed(gui, qtbot) -> None:
    run_noisy(gui, qtbot)
    panel = panel_of(gui)
    qtbot.waitUntil(lambda: "F_pro" in value(panel, "process_noisy"), timeout=60000)
    before = value(panel, "process_noisy")
    stale_revision = gui.ctx.document.revision
    gui.ctx.document.execute(AddOperation("x", (0,)))  # 電路改了
    panel._channel_done(stale_revision, 0.123, 0.456, "")  # 舊版本的結果才到
    assert "0.123" not in value(panel, "process_noisy")  # 丟掉，不顯示
    wait_state(gui, qtbot)
    qtbot.waitUntil(
        lambda: (
            "F_pro" in value(panel, "process_noisy") and value(panel, "process_noisy") != before
        ),
        timeout=60000,
    )


def test_the_process_fidelity_follows_the_noise_settings(gui, qtbot) -> None:
    """電路沒變、只改雜訊：不能沿用上一次的通道，也不能等到重新執行才換。"""
    run_noisy(gui, qtbot)
    panel = panel_of(gui)
    qtbot.waitUntil(lambda: "F_pro" in value(panel, "process_noisy"), timeout=60000)
    before = value(panel, "process_noisy")
    gui.ctx.settings.set("sim.p2", 0.2)
    qtbot.waitUntil(
        lambda: (
            "F_pro" in value(panel, "process_noisy") and value(panel, "process_noisy") != before
        ),
        timeout=10000,
    )
    p1, p2 = 0.01, 0.2
    expected = (1 - 0.75 * p1) * (1 - 15 * p2 / 16) + 3 * p1 * p2 / 64
    shown = float(value(panel, "process_noisy").split("F_pro = ")[1].split("　")[0])
    assert shown == pytest.approx(expected, abs=1e-6)


def test_a_process_job_for_the_old_noise_is_discarded(gui, qtbot) -> None:
    run_noisy(gui, qtbot)
    panel = panel_of(gui)
    qtbot.waitUntil(lambda: "F_pro" in value(panel, "process_noisy"), timeout=60000)
    old_job = panel._job
    gui.ctx.settings.set("sim.p2", 0.2)
    old_job.done.emit(gui.ctx.document.revision, 0.123, 0.456, "")  # 舊雜訊的結果這時才到
    assert "0.123" not in value(panel, "process_noisy")


def test_refreshing_a_big_circuit_keeps_the_subsystem_boxes(gui, qtbot) -> None:
    """勾選框最多十個。位元更多時不能每次重畫都整排拆掉重建。"""
    for _ in range(10):  # 12 位元
        gui.ctx.document.execute(AddQubit())
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.refresh()
    boxes = list(panel.subsystem_boxes)
    panel.refresh()
    assert len(boxes) == 10 and panel.subsystem_boxes == boxes


def test_the_process_fidelity_explains_why_it_is_missing(gui, qtbot) -> None:
    bell(gui)
    gui.ctx.settings.set("sim.noise_enabled", False)
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    assert (
        value(panel, "process_noisy") == "—"
        and "雜訊關閉" in panel.values["process_noisy"].toolTip()
    )
    assert (
        value(panel, "process_reference") == "—"
        and "參考" in panel.values["process_reference"].toolTip()
    )
    gui.ctx.settings.set("sim.noise_enabled", True)
    for _ in range(4):  # 6 位元：超過過程保真度的上限
        gui.ctx.document.execute(AddQubit())
    wait_state(gui, qtbot)
    panel.refresh()
    assert "最多支援 5" in panel.values["process_noisy"].toolTip()


def test_exact_versus_sampled_after_a_run(gui, qtbot) -> None:
    ctx = gui.ctx
    ctx.run_command("template.load.bell.phi_plus")
    apply_bell_noise_preset(ctx)
    assert ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: ctx.results.result is not None, timeout=120000)
    wait_state(gui, qtbot)  # 精確態比模擬結果晚到；沒等的話面板還是空的，文字是 ""
    panel = panel_of(gui)

    def summary_ready() -> bool:
        panel.refresh()
        return "取樣 4096 次" in panel.sampling.text()

    qtbot.waitUntil(summary_ready, timeout=30000)
    text = panel.sampling.text()
    assert "取樣 4096 次" in text and "標準誤差" in text and "總變差距離" in text


def test_too_many_qubits_gets_a_plain_message(gui, qtbot) -> None:
    for _ in range(10):  # 12 位元
        gui.ctx.document.execute(AddQubit())
    gui.ctx.document.execute(AddOperation("h", (0,)))
    wait_state(gui, qtbot)
    panel = panel_of(gui)
    panel.refresh()
    assert panel.stack.currentWidget() is panel.empty
    assert "最多支援 10 個量子位元" in panel.empty.body_label.text()


def test_closing_waits_for_running_jobs(gui) -> None:
    quantum_info.wait_for_jobs()  # 沒有工作在跑：直接回來
    assert not quantum_info._JOBS
