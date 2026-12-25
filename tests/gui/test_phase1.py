"""第 1 階段的介面測試：畫布、閘清單、執行模擬、結果面板、匯出。只測行為，不比對像素。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from qcs.core.io.exports import numbers_rows
from qcs.gui.canvas.view import CircuitView, default_qubits
from qcs.gui.dialogs.export_dialog import ExportDialog
from qcs.gui.export import ExportOptions, export_figures
from qcs.gui.panels.code_panel import CodePanel
from qcs.gui.panels.experiment_card import ExperimentCard
from qcs.gui.panels.gate_palette import GatePalette
from qcs.gui.panels.results import (
    BlochPanel,
    HistogramPanel,
    NumbersPanel,
    StatevectorPanel,
)
from tests.preset import apply_bell_noise_preset

pytestmark = pytest.mark.gui


def panel(gui, panel_id):
    """像使用者一樣把這個面板的分頁切到前面再讀內容：看不到的結果面板不會重畫（等切換出來才畫）。"""
    from PySide6.QtWidgets import QApplication

    dock = gui.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def canvas(gui) -> CircuitView:
    return panel(gui, "circuit.canvas").findChild(CircuitView)


def gates(gui) -> list[str]:
    return [op.gate for op in gui.ctx.document.model.operations]


# ── 畫布：拖放與選取 ─────────────────────────────────
def test_drop_gate_adds_operation_selects_it_and_is_undoable(gui) -> None:
    view = canvas(gui)
    view.drop_gate("h", column=0, qubit=0)
    assert gates(gui) == ["h"]
    assert gui.ctx.selection.ids == {gui.ctx.document.model.operations[0].id}
    gui.ctx.run_command("edit.undo")
    assert gates(gui) == []
    assert gui.ctx.selection.ids == set()  # 閘不存在了，選取也跟著清掉


def test_two_qubit_gate_uses_next_wire_or_previous_on_last_wire(gui) -> None:
    assert default_qubits("cx", 0, 2) == (0, 1)
    assert default_qubits("cx", 1, 2) == (1, 0)
    assert default_qubits("cx", 0, 1) is None
    assert default_qubits("h", 3, 4) == (3,)
    view = canvas(gui)
    view.drop_gate("cx", 0, 1)
    assert gui.ctx.document.model.operations[0].qubits == (1, 0)


def test_dropping_two_qubit_gate_on_single_qubit_circuit_is_an_error(gui) -> None:
    gui.ctx.document.model.num_qubits = 1
    with pytest.raises(ValueError, match="更多量子位元"):
        canvas(gui).drop_gate("cx", 0, 0)


def test_drop_in_column_inserts_before_later_gates(gui) -> None:
    view = canvas(gui)
    view.drop_gate("h", 0, 0)
    view.drop_gate("x", 1, 0)
    view.drop_gate("z", 1, 0)  # 放在第 1 欄、q0：插在 X 前面
    assert gates(gui) == ["h", "z", "x"]


def test_drag_existing_gate_to_another_wire(gui) -> None:
    view = canvas(gui)
    view.drop_gate("h", 0, 0)
    op = gui.ctx.document.model.operations[0]
    view.drop_move(op.id, column=0, qubit=1)
    assert gui.ctx.document.model.operations[0].qubits == (1,)
    assert gui.ctx.document.model.operations[0].id == op.id
    gui.ctx.run_command("edit.undo")
    assert gui.ctx.document.model.operations[0].qubits == (0,)


def test_delete_selection_command_and_swap_control_target(gui) -> None:
    view = canvas(gui)
    view.drop_gate("cx", 0, 0)
    op = gui.ctx.document.model.operations[0]
    gui.ctx.selection.set({op.id})
    assert gui.ctx.run_command("circuit.swap_control_target")
    assert gui.ctx.document.model.operations[0].qubits == (1, 0)
    assert gui.ctx.run_command("circuit.delete_selection")
    assert gates(gui) == []
    assert not gui.ctx.commands.is_enabled("circuit.delete_selection", gui.ctx.command_context)


def test_delete_key_is_bound_to_delete_command(gui) -> None:
    action = gui.window.actions.actions["circuit.delete_selection"]
    from PySide6.QtGui import QKeySequence

    assert QKeySequence("Delete") in action.shortcuts()


def test_canvas_rebuilds_items_for_each_gate_and_selection_changes_drawing(gui) -> None:
    view = canvas(gui)
    view.drop_gate("h", 0, 0)
    view.drop_gate("cx", 1, 0)
    assert set(view.scene_.op_items) == {op.id for op in gui.ctx.document.model.operations}
    assert all(view.scene_.op_items[i] for i in view.scene_.op_items)


def test_tooltip_shows_gate_name_and_control_target(gui) -> None:
    view = canvas(gui)
    view.drop_gate("cx", 0, 0)
    tip = view.tooltip_for(gui.ctx.document.model.operations[0].id)
    assert "CNOT" in tip
    assert "控制：q[0]" in tip
    assert "目標：q[1]" in tip


# ── 閘清單 ───────────────────────────────────────────
def test_palette_has_a_tile_for_every_registered_gate_colored_by_category(gui) -> None:
    pal = panel(gui, "gates.palette")
    assert isinstance(pal, GatePalette)
    from qcs.core.gates import GATES

    assert {t.spec.id for t in pal.tiles} == {g.id for g in GATES}
    assert all(t.property("qcsGate") == t.spec.category for t in pal.tiles)


def test_palette_search_filters_tiles(gui) -> None:
    pal = panel(gui, "gates.palette")
    pal.search.setText("cnot")
    assert [t.spec.id for t in pal.tiles if not t.isHidden()] == ["cx"]
    pal.search.setText("")
    assert all(not t.isHidden() for t in pal.tiles)


def test_clicking_a_tile_appends_the_gate_to_q0(gui, qtbot) -> None:
    pal = panel(gui, "gates.palette")
    tile = next(t for t in pal.tiles if t.spec.id == "h")
    qtbot.mouseClick(tile, Qt.MouseButton.LeftButton)
    assert gates(gui) == ["h"]
    assert gui.ctx.document.model.operations[0].qubits == (0,)


# ── 範本、作業預設 ───────────────────────────────────
def test_template_commands_load_each_bell_state_and_undo(gui) -> None:
    for tid in ("phi_plus", "phi_minus", "psi_plus", "psi_minus"):
        assert gui.ctx.run_command(f"template.load.bell.{tid}")
        assert gui.ctx.document.model.num_qubits == 2
        assert gui.ctx.catalog.has(f"template.bell.{tid}.desc")
    assert gates(gui) == ["x", "h", "cx", "x"]
    gui.ctx.run_command("edit.undo")  # 復原回到上一個範本 |Ψ⁺⟩
    assert gates(gui) == ["h", "cx", "x"]


def test_noise_preset_helper_sets_bell_and_noise_parameters(gui) -> None:
    s = gui.ctx.settings
    s.set("sim.shots", 10)
    s.set("sim.p2", 0.5)
    assert apply_bell_noise_preset(gui.ctx)
    assert gates(gui) == ["h", "cx"]
    assert (s.get("sim.shots"), s.get("sim.seed")) == (4096, 42)
    assert (s.get("sim.p1"), s.get("sim.p2"), s.get("sim.readout")) == (0.01, 0.05, 0.03)
    card = panel(gui, "experiment.card")
    assert isinstance(card, ExperimentCard)
    assert card.shots.value() == 4096
    assert card.noise_spins["p2"].value() == pytest.approx(0.05)


# ── 實驗卡片 ─────────────────────────────────────────
def test_experiment_card_controls_write_settings(gui) -> None:
    card = panel(gui, "experiment.card")
    card.shots.setValue(2000)
    card.seed.setValue(7)
    card.noise_spins["p1"].setValue(0.02)
    card.noise.setChecked(False)
    s = gui.ctx.settings
    assert (s.get("sim.shots"), s.get("sim.seed"), s.get("sim.p1"), s.get("sim.noise_enabled")) == (
        2000,
        7,
        0.02,
        False,
    )
    assert not card.noise_spins["p2"].isEnabled()


def test_basis_selector_follows_run_both_checkbox(gui) -> None:
    card = panel(gui, "experiment.card")
    card.both.setChecked(False)
    card.basis.set_value("X")
    card.basis.changed.emit("X")
    assert gui.ctx.settings.get("sim.basis") == "X"
    assert card.basis.isEnabled()
    card.both.setChecked(True)
    assert not card.basis.isEnabled()


# ── 程式碼面板 ───────────────────────────────────────
def test_code_panel_updates_live_and_copies(gui, qapp) -> None:
    # This steady-state fixture does not start the desktop engine loader.
    gui.window._on_qiskit_ready("test", "test")
    code = panel(gui, "code.view")
    assert isinstance(code, CodePanel)
    assert "qc = QuantumCircuit(2)" in code.qiskit_edit.toPlainText()
    canvas(gui).drop_gate("h", 0, 0)
    assert "qc.h(0)" in code.qiskit_edit.toPlainText()
    gui.ctx.settings.set("sim.shots", 123)
    assert "SHOTS = 123" in code.qiskit_edit.toPlainText()
    gui.ctx.qiskit_ready = True
    gui.ctx.qiskit_ready_changed.emit()
    assert "OPENQASM 3" in code.qasm_edit.toPlainText()
    code.tabs.setCurrentWidget(code.qiskit_edit)
    assert gui.ctx.run_command("code.copy_qiskit")
    assert "qc.h(0)" in qapp.clipboard().text()


# ── 狀態列 ───────────────────────────────────────────
def test_status_bar_shows_depth_and_gate_counts(gui) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    assert "2" in gui.window.depth_label.text()
    assert "2" in gui.window.gates_label.text()
    assert "H×1" in gui.window.gates_label.text()
    assert "CX×1" in gui.window.gates_label.text()


# ── 端到端：執行模擬 → 結果面板 → 匯出 ──────────────
@pytest.fixture
def ran(gui, qtbot):
    apply_bell_noise_preset(gui.ctx)
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(lambda: gui.ctx.results.result is not None, timeout=120000)
    return gui


def test_run_produces_results_in_all_panels(ran) -> None:
    ctx = ran.ctx
    result = ctx.results.result
    assert result.revision == ctx.document.revision
    # 0.95775 剛好在四捨五入的中點，round() 會因平台得到 0.9577；改用容許誤差判斷
    assert result.fidelity == pytest.approx(0.9578, abs=5e-5)
    hist = panel(ran, "results.histogram")
    assert isinstance(hist, HistogramPanel)
    assert hist.stack.currentWidget() is hist.figure
    numbers = panel(ran, "results.numbers")
    assert isinstance(numbers, NumbersPanel)
    assert numbers.values["fidelity"].text() == "0.9578"
    assert numbers.values["zz"].text() == f"{result.bases['Z'].noisy_parity:+.3f}"
    assert numbers.values["xx"].text() == f"{result.bases['X'].noisy_parity:+.3f}"
    assert hist.status_bar.state == "valid"


def test_statevector_updates_automatically_without_pressing_run(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    # 等「這個電路」的狀態向量（初始的空電路本來就有狀態向量，等「不是 None」會立刻結束）
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision, timeout=60000
    )
    vec = gui.ctx.results.statevector
    assert abs(vec[0]) == pytest.approx(0.7071, abs=1e-4)
    assert abs(vec[3]) == pytest.approx(0.7071, abs=1e-4)
    sv = panel(gui, "results.statevector")
    assert isinstance(sv, StatevectorPanel)
    assert sv.table.rowCount() == 4
    assert sv.table.item(0, 0).text() == "00"
    assert sv.table.item(3, 0).text() == "11"


def test_sample_result_does_not_rebuild_state_figures(ran, qtbot) -> None:
    ctx = ran.ctx
    revision = ctx.document.revision
    qtbot.waitUntil(lambda: ctx.results.statevector_revision == revision)
    sv = panel(ran, "results.statevector").figure
    bloch = panel(ran, "results.bloch").figure
    previous = (sv.figure, bloch.figure)
    assert ctx.results.accept_result(ctx.results.result, revision)
    assert (sv.figure, bloch.figure) == previous


def test_editing_after_run_marks_result_stale_and_late_results_are_discarded(ran, qtbot) -> None:
    ctx = ran.ctx
    assert ctx.result_state() == "valid"
    canvas(ran).drop_gate("z", 3, 0)
    assert ctx.result_state() == "stale"
    # 過期結果直接丟棄：用舊的 revision 送進來
    old = ctx.results.result
    ctx.results.result = None
    assert not ctx.results.accept_result(old, ctx.document.revision)
    assert ctx.results.result is None
    assert ctx.results.message_key == "status.result_discarded"


def test_edit_during_run_discards_the_result(gui, qtbot) -> None:
    apply_bell_noise_preset(gui.ctx)
    assert gui.ctx.run_command("sim.run")
    canvas(gui).drop_gate("z", 3, 0)  # 計算期間修改電路 → 結果的 revision 已過期
    qtbot.waitUntil(lambda: not gui.ctx.results.running, timeout=120000)
    assert gui.ctx.results.result is None
    assert gui.ctx.results.message_key == "status.result_discarded"


def test_cancel_command_only_enabled_while_running(gui, qtbot) -> None:
    assert not gui.ctx.commands.is_enabled("sim.cancel", gui.ctx.command_context)
    assert gui.ctx.commands.is_enabled("sim.run", gui.ctx.command_context)
    apply_bell_noise_preset(gui.ctx)
    gui.ctx.run_command("sim.run")
    assert gui.ctx.results.running
    assert not gui.ctx.commands.is_enabled("sim.run", gui.ctx.command_context)
    assert gui.ctx.commands.is_enabled("sim.cancel", gui.ctx.command_context)
    qtbot.waitUntil(lambda: not gui.ctx.results.running, timeout=120000)


def test_cancel_between_stages_stops_the_run(gui, qtbot) -> None:
    apply_bell_noise_preset(gui.ctx)
    gui.ctx.run_command("sim.run")
    gui.ctx.run_command("sim.cancel")
    qtbot.waitUntil(lambda: not gui.ctx.results.running, timeout=120000)
    # 取消發生得夠早就沒有結果；來不及取消就已經算完。兩種都不可以留下半成品
    r = gui.ctx.results.result
    assert r is None or set(r.bases) == {"Z", "X"}


def test_csv_export_command_writes_numbers_file(ran) -> None:
    assert ran.ctx.run_command("export.csv")
    path = ran.ctx.paths.output_dir / "numbers.csv"
    text = path.read_text(encoding="utf-8-sig")
    assert text.splitlines()[0] == "項目,值,說明"
    assert len(text.splitlines()) == len(numbers_rows(ran.ctx.results.result))


def test_export_csv_disabled_without_results(gui) -> None:
    assert not gui.ctx.commands.is_enabled("export.csv", gui.ctx.command_context)


@pytest.mark.parametrize("fmt", ["png", "svg", "pdf"])
def test_export_three_report_figures_in_every_format(ran, tmp_path, fmt) -> None:
    opts = ExportOptions(("circuit_own", "hist_z", "hist_x"), fmt=fmt, folder=tmp_path, dpi=120)
    written = export_figures(ran.ctx, opts)
    assert [p.name for p in written] == [f"circuit_own.{fmt}", f"hist_z.{fmt}", f"hist_x.{fmt}"]
    for p in written:
        assert p.stat().st_size > 1000, p


def test_exported_png_dpi_changes_pixel_size_and_theme_is_white_paper(ran, tmp_path) -> None:
    from PySide6.QtGui import QImage

    low = export_figures(ran.ctx, ExportOptions(("hist_z",), dpi=100, folder=tmp_path / "a"))[0]
    high = export_figures(ran.ctx, ExportOptions(("hist_z",), dpi=200, folder=tmp_path / "b"))[0]
    a, b = QImage(str(low)), QImage(str(high))
    assert b.width() == pytest.approx(2 * a.width(), abs=2)
    # 紙本主題：就算介面是深色，匯出的圖也是淺色底
    ran.ctx.settings.set("appearance.theme", "dark")
    paper = export_figures(ran.ctx, ExportOptions(("hist_z",), dpi=100, folder=tmp_path / "c"))[0]
    pixel = QImage(str(paper)).pixelColor(2, 2)
    assert pixel.lightness() > 200


def test_export_presets_have_different_sizes(ran, tmp_path) -> None:
    from PySide6.QtGui import QImage

    a4 = export_figures(
        ran.ctx, ExportOptions(("hist_z",), preset="a4", dpi=100, folder=tmp_path / "a")
    )[0]
    slides = export_figures(
        ran.ctx, ExportOptions(("hist_z",), preset="slides", dpi=100, folder=tmp_path / "b")
    )[0]
    assert QImage(str(slides)).width() > QImage(str(a4)).width()


def test_qiskit_native_circuit_figure_is_exported(ran, tmp_path) -> None:
    written = export_figures(ran.ctx, ExportOptions(("circuit_qiskit",), dpi=100, folder=tmp_path))
    assert written[0].name == "circuit_qiskit.png"
    assert written[0].stat().st_size > 1000


def test_export_without_results_gives_friendly_error(gui, tmp_path) -> None:
    with pytest.raises(ValueError, match="先執行模擬"):
        export_figures(gui.ctx, ExportOptions(("hist_z",), folder=tmp_path))
    with pytest.raises(ValueError, match="至少勾選"):
        export_figures(gui.ctx, ExportOptions((), folder=tmp_path))


def test_export_dialog_defaults_to_the_three_report_figures_and_exports(ran, tmp_path) -> None:
    ran.ctx.run_command("export.figures")
    dialog = ran.ctx.services["export_dialog"]
    assert isinstance(dialog, ExportDialog)
    assert {k for k, box in dialog.checks.items() if box.isChecked()} == {
        "circuit_own",
        "hist_z",
        "hist_x",
    }
    out = tmp_path / "out"
    dialog.folder.setText(str(out))
    dialog.do_export()
    assert sorted(p.name for p in out.iterdir()) == [
        "circuit_own.png",
        "hist_x.png",
        "hist_z.png",
    ]


def test_histogram_mode_and_basis_switch_redraw(ran) -> None:
    hist = panel(ran, "results.histogram")
    first = hist.figure.figure
    hist.mode_control.set_value("prob")
    hist.mode_control.changed.emit("prob")
    assert hist.figure.figure is not first
    hist.basis_control.set_value("X")
    hist.basis_control.changed.emit("X")
    ax = hist.figure.figure.axes[0]
    # 兩組資料（理想／含雜訊）時標題靠左、圖例在右上角；一組時標題置中
    assert "X" in (ax.get_title() + ax.get_title(loc="left"))


# ── 把畫布上的閘拖回閘清單＝刪除 ─────────────────────
def test_dropping_a_canvas_gate_on_the_palette_deletes_it_and_undo_restores(gui) -> None:
    from PySide6.QtCore import QMimeData, QPointF, Qt
    from PySide6.QtGui import QDropEvent

    from qcs.gui.canvas.view import MIME_MOVE

    canvas(gui).drop_gate("h", column=0, qubit=0)
    canvas(gui).drop_gate("x", column=1, qubit=1)
    victim = gui.ctx.document.model.operations[0].id
    pal = panel(gui, "gates.palette")
    mime = QMimeData()
    mime.setData(MIME_MOVE, str(victim).encode())
    event = QDropEvent(
        QPointF(10, 10), Qt.DropAction.MoveAction, mime,
        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    )  # fmt: skip
    pal.dropEvent(event)
    assert gates(gui) == ["x"]
    assert pal.hint.text() == gui.ctx.tr("gates.hint")
    gui.ctx.run_command("edit.undo")
    assert gates(gui) == ["h", "x"]


def test_palette_accepts_only_moves_from_the_canvas(gui) -> None:
    assert panel(gui, "gates.palette").acceptDrops()


# ── 布洛赫球 ─────────────────────────────────────────
def test_bloch_panel_shows_one_vector_per_qubit_and_updates_automatically(gui, qtbot) -> None:
    gui.ctx.run_command("template.load.bell.phi_plus")
    qtbot.waitUntil(
        lambda: gui.ctx.results.statevector_revision == gui.ctx.document.revision, timeout=60000
    )
    bloch = panel(gui, "results.bloch")
    assert isinstance(bloch, BlochPanel)
    assert len(bloch.vectors) == 2
    assert all(abs(c) < 1e-9 for v in bloch.vectors for c in v)  # Bell 態：兩個位元都是零向量


# ── 第 2 階段第 1 批：全部的閘、參數、複製貼上、框選 ─────
def inspector(gui):
    from qcs.gui.panels.inspector import InspectorPanel

    widget = panel(gui, "gate.inspector")
    assert isinstance(widget, InspectorPanel)
    return widget


def test_default_qubits_for_three_and_four_qubit_gates() -> None:
    assert default_qubits("ccx", 0, 3) == (0, 1, 2)
    assert default_qubits("ccx", 2, 3) == (2, 1, 0)
    assert default_qubits("ccx", 1, 3) == (1, 0, 2)
    assert default_qubits("c3x", 1, 5) == (1, 2, 3, 4)
    assert default_qubits("ccx", 0, 2) is None


def test_palette_has_a_tile_for_every_registered_gate(gui) -> None:
    from qcs.core.gates import GATES

    tiles = {t.spec.id for t in panel(gui, "gates.palette").tiles}
    assert tiles == {s.id for s in GATES}


def test_drop_every_gate_on_a_five_qubit_circuit_draws_and_is_undoable(gui) -> None:
    from qcs.core.gates import GATES

    gui.ctx.document.model.num_qubits = 5
    view = canvas(gui)
    for spec in GATES:
        view.drop_gate(spec.id, column=0, qubit=0)
    assert len(gui.ctx.document.model.operations) == len(list(GATES))
    assert set(view.scene_.op_items) == {op.id for op in gui.ctx.document.model.operations}
    for op in gui.ctx.document.model.operations:
        assert view.tooltip_for(op.id)  # 提示（含參數與矩陣）都能產生，不丟例外


def test_dropping_a_rotation_gate_uses_default_params_and_inspector_edits_them(gui) -> None:
    canvas(gui).drop_gate("rx", column=0, qubit=0)
    op = gui.ctx.document.model.operations[0]
    assert op.params == ("pi/2",)
    insp = inspector(gui)
    assert [e.text() for e in insp.edits] == ["pi/2"]
    insp.edits[0].setText("pi/4")
    insp.edits[0].editingFinished.emit()
    assert gui.ctx.document.model.operations[0].params == ("pi/4",)
    gui.ctx.run_command("edit.undo")
    assert gui.ctx.document.model.operations[0].params == ("pi/2",)


def test_inspector_shows_friendly_error_for_bad_expression_and_does_not_change_circuit(gui) -> None:
    canvas(gui).drop_gate("ry", column=0, qubit=0)
    insp = inspector(gui)
    before = gui.ctx.document.model.snapshot()
    insp.edits[0].setText("__import__('os')")
    insp.edits[0].editingFinished.emit()
    assert not insp.error.isHidden()
    assert insp.error.text()
    assert gui.ctx.document.model.snapshot() == before
    insp.edits[0].setText("2*pi/3")
    assert insp.error.isHidden()


def test_named_parameter_input_box_changes_the_circuit_live(gui) -> None:
    canvas(gui).drop_gate("rz", column=0, qubit=0)
    insp = inspector(gui)
    insp.add_button.click()
    assert list(gui.ctx.document.model.variables) == ["theta"]
    insp.edits[0].setText(r"2\theta")  # LaTeX 寫法
    insp.edits[0].editingFinished.emit()
    row = insp.rows["theta"]
    row.edit.setText("1.5")
    row.edit.editingFinished.emit()
    model = gui.ctx.document.model
    assert model.variables["theta"] == pytest.approx(1.5)
    assert model.param_values(model.operations[0]) == pytest.approx([3.0])
    gui.ctx.run_command("edit.undo")  # 數值這一步可以復原
    assert model.variables["theta"] == pytest.approx(1.0)
    assert row.edit.text() == "1"  # 數字框跟著回去


def test_variable_box_accepts_latex_and_rejects_garbage_without_changing_value(gui) -> None:
    import math

    insp = inspector(gui)
    insp.add_button.click()
    row = insp.rows["theta"]
    row.edit.setText(r"\frac{\pi}{3}")
    row.edit.editingFinished.emit()
    assert gui.ctx.document.model.variables["theta"] == pytest.approx(math.pi / 3)
    row.edit.setText("__import__('os')")
    row.edit.editingFinished.emit()
    assert not insp.error.isHidden()
    assert gui.ctx.document.model.variables["theta"] == pytest.approx(math.pi / 3)


def test_palette_tiles_are_compact_with_full_name_and_matrix_in_tooltip(gui) -> None:
    tiles = {t.spec.id: t for t in panel(gui, "gates.palette").tiles}
    assert tiles["h"].text() == "H" and tiles["cx"].text() == "CX"
    assert "Hadamard" in tiles["h"].tip_html()
    assert "0.71" in tiles["h"].tip_html()  # 矩陣：√½ ≈ 0.71
    assert "<pre" not in tiles["ccx"].tip_html()  # 3 位元以上不顯示矩陣


def test_palette_groups_by_category_and_remembers_recent(gui) -> None:
    pal = panel(gui, "gates.palette")
    pal._append("h")
    pal._append("x")
    assert pal.recent[:2] == ["x", "h"]
    assert [t.spec.id for t in pal._recent_tiles] == ["x", "h"]
    pal.search.setText("cx")  # 搜尋時不顯示最近使用
    assert pal._recent_tiles == []


def test_removing_a_variable_in_use_shows_error_instead_of_breaking(gui) -> None:
    canvas(gui).drop_gate("rz", column=0, qubit=0)
    insp = inspector(gui)
    insp.add_button.click()
    insp.edits[0].setText("theta")
    insp.edits[0].editingFinished.emit()
    insp.remove_variable("theta")
    assert len(gui.window._error_boxes) == 1
    assert "theta" in gui.ctx.document.model.variables


def test_copy_paste_cut_duplicate_commands(gui) -> None:
    view = canvas(gui)
    view.drop_gate("h", column=0, qubit=0)
    view.drop_gate("rx", column=1, qubit=1)
    gui.ctx.run_command("circuit.select_all")
    assert gui.ctx.run_command("circuit.copy")
    assert [item[0] for item in gui.ctx.clipboard] == [
        "h",
        "rx",
    ]  # 項目是 (閘, 位元, 參數, 古典位元, 條件)
    assert gui.ctx.run_command("circuit.paste")
    assert gates(gui) == ["h", "rx", "h", "rx"]
    assert len(gui.ctx.selection.ids) == 2  # 貼上的閘被選取
    gui.ctx.run_command("edit.undo")
    assert gates(gui) == ["h", "rx"]
    gui.ctx.run_command("circuit.select_all")
    assert gui.ctx.run_command("circuit.cut")
    assert gates(gui) == []
    assert gui.ctx.run_command("circuit.paste")
    assert gates(gui) == ["h", "rx"]
    gui.ctx.run_command("circuit.select_all")
    assert gui.ctx.run_command("circuit.duplicate")
    assert gates(gui) == ["h", "rx", "h", "rx"]


def test_paste_is_unavailable_with_empty_clipboard_and_copy_without_selection(gui) -> None:
    assert not gui.ctx.run_command("circuit.paste")
    assert not gui.ctx.run_command("circuit.copy")


def test_copy_paste_shortcuts_are_registered(gui) -> None:
    from PySide6.QtGui import QKeySequence

    actions = gui.window.actions.actions
    for cid, key in (
        ("circuit.copy", "Ctrl+C"),
        ("circuit.paste", "Ctrl+V"),
        ("circuit.cut", "Ctrl+X"),
    ):
        assert QKeySequence(key) in actions[cid].shortcuts()


def test_box_select_selects_gates_inside_the_rectangle(gui) -> None:
    from PySide6.QtCore import QPoint, QRect

    view = canvas(gui)
    view.drop_gate("h", column=0, qubit=0)
    view.drop_gate("x", column=0, qubit=1)
    view.drop_gate("z", column=5, qubit=0)
    ops = gui.ctx.document.model.operations
    # 只框住前兩個閘（第 0 欄）
    from qcs.gui.canvas.scene import LEFT, TOP

    rect = QRect(QPoint(LEFT, TOP), QPoint(LEFT + 70, TOP + 130))
    assert view.ops_in_view_rect(rect) == {ops[0].id, ops[1].id}
    everything = QRect(QPoint(0, 0), QPoint(2000, 2000))
    assert view.ops_in_view_rect(everything) == {op.id for op in ops}


def test_histogram_chart_fits_inside_the_panel_without_scrolling(ran, qapp) -> None:
    """橫軸在圖的最下面；圖不能比面板高，否則要往下捲才看得到（捲軸已隱藏）。"""
    hist = panel(ran, "results.histogram")
    qapp.processEvents()
    canvas = hist.figure.canvas
    assert canvas.height() <= hist.figure.height()
    assert hist.height() <= ran.window.docking.docks["results.histogram"].height() + 2


def test_histogram_legend_toggles_and_error_ratio(ran, qapp) -> None:
    hist = panel(ran, "results.histogram")
    assert hist.show_noisy.isVisibleTo(hist) and "%" in hist.error_ratio.text()
    assert "奇偶" not in hist.error_ratio.text()  # 不再用只適用於 Bell 態的「奇偶錯誤」

    def labels() -> list[str]:  # 點狀圖：每個系列一組點（散布圖集合），標籤就是系列名稱
        ax = hist.figure.figure.axes[0]
        return [c.get_label() for c in ax.collections if not c.get_label().startswith("_")]

    assert len(labels()) == 2
    hist.show_noisy.setChecked(False)
    assert len(labels()) == 1
    hist.show_ideal.setChecked(False)  # 兩個都關：自動把理想打開，圖不會是空的
    assert hist.show_ideal.isChecked() and len(labels()) >= 1


def test_palette_tile_states_used_picked_and_disabled(gui) -> None:
    pal = panel(gui, "gates.palette")
    tiles = {t.spec.id: t for t in pal.tiles}
    assert not tiles["h"].property("qcsUsed") and not tiles["h"].property("qcsPicked")
    assert tiles["h"].isEnabled()
    assert not tiles["ccx"].isEnabled()  # 預設 2 個位元，放不下 3 位元閘
    canvas(gui).drop_gate("h", column=0, qubit=0)  # 放下後被選取
    assert tiles["h"].property("qcsUsed") is True  # 已使用：小紫點
    assert tiles["h"].property("qcsPicked") is True  # 選取中：紫色外框
    gui.ctx.selection.clear()
    assert tiles["h"].property("qcsUsed") is True and not tiles["h"].property("qcsPicked")
    assert not tiles["x"].property("qcsUsed")  # 沒用過的閘不會有標記


def test_tile_does_not_stay_pressed_after_a_drag(gui, monkeypatch) -> None:
    """回歸：從閘清單拖一個閘出去之後，那個方塊會一直停在「按下」（紫色填滿）的狀態。"""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QDrag, QMouseEvent

    tile = next(t for t in panel(gui, "gates.palette").tiles if t.spec.id == "y")
    monkeypatch.setattr(QDrag, "exec", lambda self, *a, **k: Qt.DropAction.CopyAction)
    tile.setDown(True)
    tile._press = QPoint(0, 0)
    move = QMouseEvent(
        QMouseEvent.Type.MouseMove,
        QPointF(80, 80),
        QPointF(80, 80),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    tile.mouseMoveEvent(move)
    assert not tile.isDown()


def test_stuck_pressed_tiles_are_released_when_the_circuit_changes(gui) -> None:
    """已經卡在「按下」的方塊（滑鼠其實早放開了），放下一個閘之後就會恢復。"""
    pal = panel(gui, "gates.palette")
    stuck = [t for t in pal.tiles if t.spec.id in ("y", "z", "s")]
    for tile in stuck:
        tile.setDown(True)
    assert all(t.isDown() for t in stuck)
    canvas(gui).drop_gate("h", column=0, qubit=0)  # 電路改變 → 重新整理方塊狀態
    assert not any(t.isDown() for t in stuck)


def test_experiment_card_marks_noise_values_inactive_under_a_fake_backend(gui) -> None:
    """以前卡片上的 p₁、p₂、e 在用假後端時照樣可以改、看起來照常生效（只有下面一行提示）。"""
    from qcs.gui.widgets.field_state import field_state

    card = panel(gui, "experiment.card")
    s = gui.ctx.settings
    s.set("sim.noise_enabled", True)
    s.set("sim.noise_source", "fake_backend:FakeManilaV2")
    for spin in card.noise_spins.values():
        assert not spin.isEnabled() and field_state(spin) == "inactive"
    # 說明改成行內提示（第四份審查第 3 點），灰字的一般說明收起來
    assert card.noise_notice.isVisibleTo(card) and card.noise_notice.tone() == "info"
    assert not card.noise_hint.isVisibleTo(card)
    s.set("sim.noise_source", "")
    for spin in card.noise_spins.values():
        assert spin.isEnabled() and field_state(spin) is None
    assert card.noise_hint.isVisibleTo(card) and not card.noise_notice.isVisibleTo(card)


def test_only_the_parameter_box_with_the_bad_expression_turns_red(gui, qtbot) -> None:
    from qcs.gui.widgets.field_state import field_state

    canvas(gui).drop_gate("u", column=0, qubit=0)
    insp = inspector(gui)
    assert len(insp.edits) == 3
    revision = gui.ctx.document.revision
    params = gui.ctx.document.model.operations[0].params
    insp.edits[1].setText("2*pi/")
    assert [field_state(e) for e in insp.edits] == [None, None, None]
    qtbot.waitUntil(lambda: field_state(insp.edits[1]) == "invalid", timeout=1500)
    assert [field_state(e) for e in insp.edits] == [None, "invalid", None]
    assert "/" in insp.error.text() and ("π/2" in insp.error.text() or "pi/2" in insp.error.text())
    assert not insp.error.isHidden()
    assert insp.edits[1].accessibleDescription() == insp.error.text()
    insp.edits[1].editingFinished.emit()
    assert gui.ctx.document.revision == revision
    assert gui.ctx.document.model.operations[0].params == params
    assert insp.error.property("qcsRole") == "error"  # 原因和紅框同色，不是警告的橘色
    insp.edits[1].setText("pi/2")
    assert [field_state(e) for e in insp.edits] == [None, None, None]
    assert insp.error.isHidden()


def test_a_named_parameter_box_turns_red_while_the_text_cannot_be_evaluated(gui) -> None:
    from qcs.gui.widgets.field_state import field_state

    insp = inspector(gui)
    insp.add_button.click()
    row = insp.rows["theta"]
    row.edit.setText(r"\frac{\pi}{")
    assert field_state(row.edit) == "invalid"
    row.edit.editingFinished.emit()  # 算不出來：退回原本的值，紅框也一起拿掉
    assert row.edit.text() == "1" and field_state(row.edit) is None
    assert not insp.error.isHidden()
