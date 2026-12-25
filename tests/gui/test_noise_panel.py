"""「雜訊」面板：規則表、規則視窗、假後端、雜訊設定檔。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.experiment import experiment_from_settings
from qcs.core.model.experiment import NoiseRule
from qcs.gui.panels import noise_panel
from qcs.gui.panels.noise_panel import parse_gates, parse_qubits

pytestmark = pytest.mark.gui

PANEL = "noise.editor"


def panel_of(gui):
    dock = gui.window.docking.docks[PANEL]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def rules(gui):
    return noise_panel.rules_now(gui.ctx)


def fill(dialog, *, channel=None, kind=None, gates="", qubits="", **params) -> None:
    if channel is not None:
        dialog.channel.setCurrentIndex(dialog.channel.findData(channel))
    if kind is not None:
        dialog.gate_kind.setCurrentIndex(dialog.gate_kind.findData(kind))
    dialog.gate_list.setText(gates)
    dialog.qubits.setText(qubits)
    for name, text in params.items():
        dialog.param_edits[name].setText(str(text))


def add(gui, **fields):
    dialog = noise_panel.add_rule(gui.ctx, gui.window)
    fill(dialog, **fields)
    dialog.buttons.accepted.emit()
    return dialog


# ── 登記 ────────────────────────────────────────────────────────────────
def test_the_panel_is_registered_everywhere_it_should_be(gui) -> None:
    from qcs.app.workspaces import ALL_PANELS, BUILTINS

    assert PANEL in gui.window.docking.docks and PANEL in ALL_PANELS
    assert gui.ctx.commands.get(f"view.show_panel.{PANEL}") is not None
    assert PANEL in next(b for b in BUILTINS if b.id == "builtin.edit").panels
    for command in (
        "noise.add_rule",
        "noise.pick_backend",
        "noise.clear_source",
        "noise.save_profile",
        "noise.load_profile",
        "noise.import_profile",
        "noise.export_profile",
    ):
        assert gui.ctx.commands.get(command) is not None, command
        assert gui.ctx.tr(f"cmd.{command}") != f"cmd.{command}"


def test_every_channel_has_titles_hints_and_parameter_labels(gui) -> None:
    from qcs.core.noise.channels import NOISE_CHANNELS

    for spec in NOISE_CHANNELS:
        assert gui.ctx.catalog.has(spec.title_key), spec.id
        assert gui.ctx.catalog.has(f"noise.channel.{spec.id}.hint"), spec.id
        for p in spec.params:
            assert gui.ctx.catalog.has(f"noise.param.{p.name}"), p.name


def test_the_experiment_card_points_to_the_panel(gui) -> None:
    card = gui.window.docking.docks["experiment.card"].widget()
    gui.ctx.settings.set("sim.noise_enabled", True)
    assert "雜訊」面板" in card.noise_hint.text()
    gui.ctx.settings.set("sim.noise_source", "fake_backend:FakeManilaV2")
    assert "FakeManilaV2" in card.noise_notice.title()
    assert "雜訊」面板" in card.noise_notice.text()


# ── 規則 ────────────────────────────────────────────────────────────────
def test_adding_a_rule_updates_settings_table_and_experiment(gui) -> None:
    panel = panel_of(gui)
    assert panel.table.rowCount() == 0
    add(gui, channel="bit_flip", kind="list", gates="h, X", qubits="0, 1", p="0.1")
    (rule,) = rules(gui)
    assert rule == NoiseRule.make("bit_flip", gates=["h", "x"], qubits=[0, 1], p=0.1)
    assert experiment_from_settings(gui.ctx.settings).noise.rules == (rule,)
    assert panel.table.rowCount() == 1
    assert panel.table.item(0, 1).text() == gui.ctx.tr("noise.channel.bit_flip")
    assert panel.table.item(0, 2).text() == "h, x"
    assert panel.table.item(0, 3).text() == "0, 1" and "0.1" in panel.table.item(0, 4).text()


def test_bad_input_is_explained_and_the_dialog_stays_open(gui) -> None:
    dialog = noise_panel.add_rule(gui.ctx, gui.window)
    cases = [
        (dict(channel="bit_flip", p="abc"), "不是數字"),
        (dict(channel="bit_flip", p="2"), "必須介於 0 到 1"),
        (dict(channel="bit_flip", kind="list", gates="zzz", p="0.1"), "不認得的閘"),
        (dict(channel="bit_flip", kind="all_1q", qubits="a", p="0.1"), "整數"),
        (dict(channel="bit_flip", kind="list", gates="", p="0.1"), "不能是空的"),
        (
            dict(
                channel="thermal_relaxation",
                kind="all_1q",
                qubits="",
                t1="1e-5",
                t2="9e-5",
                gate_time="1e-7",
            ),
            "T2",
        ),
        (dict(channel="pauli", kind="all_1q", px="0.6", py="0.6", pz="0"), "不能超過 1"),
    ]
    for fields, message in cases:
        fill(dialog, **fields)
        dialog.buttons.accepted.emit()
        assert message in dialog.error.text(), (fields, dialog.error.text())
        assert dialog.rule is None and dialog.isVisible()
    assert rules(gui) == ()
    dialog.close()


def test_the_fields_follow_the_channel_and_readout_has_no_gates(gui) -> None:
    dialog = noise_panel.RuleDialog(gui.ctx, None, gui.window)
    dialog.show()
    fill(dialog, channel="thermal_relaxation")
    assert list(dialog.param_edits) == ["t1", "t2", "gate_time"]
    assert dialog.gate_label.isVisible()
    fill(dialog, channel="readout")
    assert list(dialog.param_edits) == ["p01", "p10"] and not dialog.gate_label.isVisible()
    fill(dialog, channel="pauli")
    assert list(dialog.param_edits) == ["px", "py", "pz"]
    dialog.close()


def test_editing_a_rule_loads_its_values_and_saves_the_change(gui) -> None:
    noise_panel.set_rules(
        gui.ctx, [NoiseRule.make("amplitude_damping", gates="all_2q", qubits=[0, 1], gamma=0.2)]
    )
    dialog = noise_panel.edit_rule(gui.ctx, 0, gui.window)
    assert dialog.channel.currentData() == "amplitude_damping"
    assert dialog.gate_kind.currentData() == "all_2q" and dialog.qubits.text() == "0, 1"
    assert float(dialog.param_edits["gamma"].text()) == 0.2
    dialog.param_edits["gamma"].setText("0.3")
    dialog.buttons.accepted.emit()
    assert rules(gui)[0].param_dict == {"gamma": 0.3} and rules(gui)[0].qubits == (0, 1)


def test_toggle_delete_and_reorder_rules(gui) -> None:
    panel = panel_of(gui)
    noise_panel.set_rules(
        gui.ctx,
        [
            NoiseRule.make("bit_flip", p=0.1),
            NoiseRule.make("phase_flip", p=0.2),
            NoiseRule.make("amplitude_damping", gamma=0.3),
        ],
    )
    names = lambda: [r.channel for r in rules(gui)]  # noqa: E731
    panel.table.selectRow(2)
    panel.btn["up"].click()
    assert names() == ["bit_flip", "amplitude_damping", "phase_flip"]
    assert panel.selected_index() == 1  # 選取跟著移動
    panel.btn["down"].click()
    panel.btn["down"].click()  # 已經在最底下：不動
    assert names() == ["bit_flip", "phase_flip", "amplitude_damping"]
    assert not panel.btn["down"].isEnabled()
    panel.table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert [r.enabled for r in rules(gui)] == [False, True, True]
    panel.table.selectRow(0)
    panel.btn["delete"].click()
    assert names() == ["phase_flip", "amplitude_damping"]


def test_a_rule_makes_old_results_stale(gui) -> None:
    from qcs.app.experiment import config_hash

    before = config_hash(gui.ctx.document.model, gui.ctx.settings)
    add(gui, channel="bit_flip", p="0.1")
    assert config_hash(gui.ctx.document.model, gui.ctx.settings) != before


def test_parsing_helpers() -> None:
    assert parse_qubits("") is None and parse_qubits("  ") is None
    assert parse_qubits("0, 2") == (0, 2) and parse_qubits("0，1、2 3") == (0, 1, 2, 3)
    assert parse_gates("H, cx") == ("h", "cx") and parse_gates("x x") == ("x",)
    with pytest.raises(ValueError, match="整數"):
        parse_qubits("0, one")


# ── 假後端 ──────────────────────────────────────────────────────────────
def test_picking_a_fake_backend_locks_the_rules_and_clearing_returns_them(gui) -> None:
    panel = panel_of(gui)
    noise_panel.set_rules(gui.ctx, [NoiseRule.make("bit_flip", p=0.1)])
    gui.ctx.settings.set("sim.noise_enabled", False)
    dialog = noise_panel.pick_fake_backend(gui.ctx, gui.window)
    assert "FakeManilaV2" in dialog.names and not dialog.ok_button.isEnabled()
    dialog.search.setText("manila")
    visible = [
        dialog.list.item(i).text()
        for i in range(dialog.list.count())
        if not dialog.list.item(i).isHidden()
    ]
    assert visible == ["FakeManilaV2"]
    dialog.list.setCurrentRow(dialog.names.index("FakeManilaV2"))
    assert "量子位元：5" in dialog.details.text() and dialog.ok_button.isEnabled()
    dialog.buttons.accepted.emit()
    assert gui.ctx.settings.get("sim.noise_source") == "fake_backend:FakeManilaV2"
    assert gui.ctx.settings.get("sim.noise_enabled") is True  # 選了後端就會開雜訊
    assert not panel.table.isEnabled() and not panel.btn["add"].isEnabled()
    assert panel.clear_source.isVisibleTo(panel) and "FakeManilaV2" in panel.source_label.text()
    # 用假後端時是行內提示說「不套用」（第四份審查第 3 點），灰字摘要收起來
    assert panel.backend_notice.isVisibleTo(panel) and "不套用" in panel.backend_notice.text()
    assert not panel.quick.isVisibleTo(panel)
    noise_panel.clear_source(gui.ctx)
    assert panel.table.isEnabled() and panel.btn["add"].isEnabled()
    assert len(rules(gui)) == 1  # 規則一直都在
    assert not panel.clear_source.isVisibleTo(panel)


def test_the_panel_warns_when_the_circuit_does_not_fit_the_backend(gui) -> None:
    panel = panel_of(gui)
    for q in range(2):
        gui.ctx.document.execute(AddOperation("h", (q,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    noise_panel.use_fake_backend(gui.ctx, "FakeManilaV2")
    assert panel.warnings.text() == ""
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    gui.ctx.settings.set("sim.noise_source", "fake_backend:FakeArmonkV2")
    assert "沒有雙位元閘" in panel.warnings.text()


def test_an_unknown_backend_name_is_explained(gui) -> None:
    panel = panel_of(gui)
    gui.ctx.settings.set("sim.noise_source", "fake_backend:FakeNope")
    assert "FakeNope" in panel.source_label.text() and "清除" in panel.source_label.text()


def test_the_backend_noise_runs_end_to_end(gui, qtbot) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    noise_panel.use_fake_backend(gui.ctx, "FakeManilaV2")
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
    result = gui.ctx.results.result
    assert result.noise_enabled and 0.9 < result.fidelity < 1.0


# ── 雜訊設定檔 ──────────────────────────────────────────────────────────
def test_save_change_and_load_a_noise_profile(gui) -> None:
    panel = panel_of(gui)
    gui.ctx.settings.set("sim.p2", 0.07)
    noise_panel.set_rules(gui.ctx, [NoiseRule.make("phase_flip", gates="all_2q", p=0.2)])
    path = noise_panel.save_profile(gui.ctx, gui.window, name="我的設定")
    assert path is not None and path.parent == gui.ctx.paths.noise_profiles_dir
    assert panel.profiles.findText("我的設定") >= 0 and panel.load_button.isEnabled()
    gui.ctx.settings.set("sim.p2", 0.0)
    noise_panel.set_rules(gui.ctx, [])
    panel.profiles.setCurrentIndex(panel.profiles.findText("我的設定"))
    panel.load_button.click()
    assert gui.ctx.settings.get("sim.p2") == 0.07
    assert [r.channel for r in rules(gui)] == ["phase_flip"]
    assert panel.table.rowCount() == 1


def test_loading_a_backend_profile_switches_the_source(gui) -> None:
    gui.ctx.settings.set("sim.noise_source", "fake_backend:FakeManilaV2")
    noise_panel.save_profile(gui.ctx, gui.window, name="manila")
    noise_panel.clear_source(gui.ctx)
    noise_panel.load_profile(gui.ctx, gui.window, "manila")
    assert gui.ctx.settings.get("sim.noise_source") == "fake_backend:FakeManilaV2"


def test_export_import_and_delete(gui, tmp_path) -> None:
    panel = panel_of(gui)
    noise_panel.set_rules(gui.ctx, [NoiseRule.make("bit_flip", p=0.25)])
    out = noise_panel.export_profile_file(gui.ctx, gui.window, tmp_path / "share.json")
    assert out is not None and out.exists()
    noise_panel.set_rules(gui.ctx, [])
    profile = noise_panel.import_profile_file(gui.ctx, gui.window, out)
    assert profile is not None and profile.name == "share"
    assert [r.param_dict for r in rules(gui)] == [{"p": 0.25}]
    assert panel.profiles.findText("share") >= 0
    gui.ctx.noise_profiles.delete("share")
    assert panel.profiles.findText("share") < 0


def test_import_confirms_exact_name_only_and_cancel_keeps_the_current_noise(
    gui, tmp_path, monkeypatch
) -> None:
    from qcs.core.model.experiment import NoiseProfile

    panel = panel_of(gui)
    ctx = gui.ctx
    store = ctx.noise_profiles
    store.save(NoiseProfile(p1=0.02), "AB")
    store.save(NoiseProfile(p1=0.15), "A:B")
    ctx.settings.set("sim.p1", 0.08)
    source = tmp_path / "incoming.json"
    store.export_file(NoiseProfile(p1=0.27, name=" A:B "), source)
    questions = []
    answer = noise_panel.QMessageBox.StandardButton.No

    def ask(_parent, _title, message, *_args, **_kwargs):
        questions.append(message)
        return answer

    monkeypatch.setattr(noise_panel.QMessageBox, "question", ask)
    assert noise_panel.import_profile_file(ctx, gui.window, source) is None
    assert ctx.settings.get("sim.p1") == 0.08
    assert store.get("AB").p1 == 0.02 and store.get("A:B").p1 == 0.15
    answer = noise_panel.QMessageBox.StandardButton.Yes
    assert noise_panel.import_profile_file(ctx, gui.window, source).name == "A:B"
    assert ctx.settings.get("sim.p1") == 0.27
    assert len(questions) == 2 and all("A:B" in text for text in questions)
    panel.profiles.setCurrentIndex(panel.profiles.findText("A:B"))
    panel.delete_profile_button.click()
    assert store.get("A:B") is None and store.get("AB").p1 == 0.02
    assert noise_panel.import_profile_file(ctx, gui.window, source).name == "A:B"
    assert len(questions) == 2 and store.get("AB").p1 == 0.02
    answer = noise_panel.QMessageBox.StandardButton.No
    assert noise_panel.save_profile(ctx, gui.window, " AB ") is None
    assert len(questions) == 3 and store.get("AB").p1 == 0.02


def test_a_broken_noise_file_is_reported_not_crashed(gui, tmp_path, monkeypatch) -> None:
    shown = []
    monkeypatch.setattr(
        noise_panel.QMessageBox, "warning", lambda *a, **k: shown.append(a[2]) or None
    )
    bad = tmp_path / "bad.json"
    bad.write_text("{不是 json", encoding="utf-8")
    assert noise_panel.import_profile_file(gui.ctx, gui.window, bad) is None
    assert shown and "JSON" in shown[0]


def test_unreadable_saved_files_are_listed_in_the_panel(gui) -> None:
    folder = gui.ctx.paths.noise_profiles_dir
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "壞.json").write_text("{", encoding="utf-8")
    panel = panel_of(gui)
    panel.refresh()
    assert "壞.json" in panel.profile_warnings.text()


def test_a_backend_run_falls_back_to_a_thread_when_the_worker_cannot_start(
    gui, qtbot, monkeypatch
) -> None:
    from qcs.core.sim.worker import WorkerProcess

    def broken(self):
        raise RuntimeError("An attempt has been made to start a new process before ...")

    monkeypatch.setattr(WorkerProcess, "start", broken)
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    noise_panel.use_fake_backend(gui.ctx, "FakeManilaV2")
    before = gui.ctx.results.result
    assert gui.ctx.run_command("sim.run")
    qtbot.waitUntil(
        lambda: gui.ctx.results.result is not before and not gui.ctx.results.running,
        timeout=120000,
    )
    assert 0.9 < gui.ctx.results.result.fidelity < 1.0


# ── 開關、來源、數值集中在同一個面板（實測：分散在「實驗設定」卡片與這裡）──
def test_quick_values_are_editable_in_the_panel_and_stay_in_sync(gui) -> None:
    panel = panel_of(gui)
    s = gui.ctx.settings
    panel.quick_spins["p2"].setValue(0.1234)
    assert s.get("sim.p2") == pytest.approx(0.1234)
    s.set("sim.readout", 0.07)  # 從別處（實驗設定卡片、設定視窗）改，這裡跟著變
    assert panel.quick_spins["readout"].value() == pytest.approx(0.07)
    assert experiment_from_settings(s).noise.p2 == pytest.approx(0.1234)


def test_quick_values_are_disabled_while_a_fake_backend_is_the_source(gui) -> None:
    panel = panel_of(gui)
    gui.ctx.settings.set("sim.noise_source", "fake_backend:FakeManilaV2")
    assert not any(spin.isEnabled() for spin in panel.quick_spins.values())
    gui.ctx.settings.set("sim.noise_source", "")
    assert all(spin.isEnabled() for spin in panel.quick_spins.values())


def test_empty_rules_table_shows_one_muted_line_and_hides_it_once_a_rule_exists(gui) -> None:
    panel = panel_of(gui)
    gui.ctx.settings.set("sim.noise_rules", [])
    QApplication.processEvents()
    assert not rules(gui)
    assert panel.rules_empty.isVisible()
    assert panel.rules_empty.text() == gui.ctx.tr("noise.rules.empty")
    assert panel.rules_empty.property("qcsRole") == "muted"
    assert panel.rules_empty.pixmap().isNull()  # 只有文字，不放圖示
    add(gui, channel="bit_flip", kind="list", gates="h", qubits="0", p="0.1")
    QApplication.processEvents()
    assert rules(gui) and not panel.rules_empty.isVisible()


def test_quick_values_say_why_they_do_not_apply_while_a_fake_backend_is_the_source(gui) -> None:
    """設計審查第 7 點：「停用」是暫時不能操作，「不作用」是目前的設定下不會生效。用假後端時
    p₁、p₂、e 不會影響模擬：除了變灰，欄位旁邊要寫清楚原因（不是一行灰色小字），欄位本身也標上
    不作用（螢幕閱讀器念得到原因）。"""
    from qcs.gui.widgets.field_state import field_state

    panel = panel_of(gui)
    gui.ctx.settings.set("sim.noise_source", "fake_backend:FakeManilaV2")
    notice = panel.backend_notice
    assert notice.isVisibleTo(panel) and notice.tone() == "info"
    assert "FakeManilaV2" in notice.title() and "FakeManilaV2" in notice.accessibleName()
    assert not panel.quick.isVisibleTo(panel)
    for spin in panel.quick_spins.values():
        assert field_state(spin) == "inactive"
        assert "FakeManilaV2" in spin.accessibleDescription()
    gui.ctx.settings.set("sim.noise_source", "")
    assert panel.quick.isVisibleTo(panel) and not notice.isVisibleTo(panel)
    assert all(field_state(spin) is None for spin in panel.quick_spins.values())
