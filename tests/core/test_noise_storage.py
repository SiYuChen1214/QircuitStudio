"""雜訊設定的存取：專案檔、獨立的雜訊設定檔、設定（Settings）、產生的 Qiskit 程式碼。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from qcs.app.experiment import (
    apply_experiment,
    config_hash,
    experiment_from_settings,
)
from qcs.app.noise_profiles import NoiseProfileStore, read_profile, slugify
from qcs.core.io.codegen import generate_qiskit_code
from qcs.core.io.migrations import CURRENT_VERSION
from qcs.core.io.project import Project, load_project, save_project
from qcs.core.model import CircuitModel, Experiment, NoiseProfile, homework_experiment
from qcs.core.model.experiment import NoiseRule
from qcs.core.noise.profile_io import (
    KIND,
    NOISE_FORMAT_VERSION,
    NoiseFormatError,
    from_file_dict,
    profile_from_dict,
    profile_to_dict,
    rules_from_list,
    rules_to_list,
    to_file_dict,
)
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.templates import TEMPLATES
from tests.preset import apply_noise_preset

DATA = Path(__file__).parent.parent / "data" / "projects"

RICH = NoiseProfile(
    True,
    0.01,
    0.05,
    0.03,
    (
        NoiseRule.make("thermal_relaxation", gates=["x", "h"], t1=60e-6, t2=80e-6, gate_time=5e-7),
        NoiseRule.make("amplitude_damping", gates="all_1q", qubits=[0], gamma=0.02),
        NoiseRule.make("bit_flip", gates=["cx"], qubits=[0, 1], p=0.01),
        NoiseRule.make("readout", qubits=[1], p01=0.02, p10=0.05),
        NoiseRule.make("phase_flip", gates="all_2q", p=0.0, enabled=False),
    ),
    name="我的雜訊",
)


# ── 規則 ⇄ dict ────────────────────────────────────────────────────────
def test_rules_round_trip_through_plain_dicts() -> None:
    assert rules_from_list(rules_to_list(RICH.rules)) == RICH.rules
    assert profile_from_dict(profile_to_dict(RICH)) == RICH
    json.dumps(profile_to_dict(RICH))  # 純 JSON 型別


def test_a_broken_rule_names_which_one_is_wrong() -> None:
    items = [
        {"channel": "bit_flip", "params": {"p": 0.1}},
        {"channel": "depolarizing", "params": {"p": 3}},
    ]
    with pytest.raises(ValueError, match=r"第 2 條雜訊規則有問題.*必須介於 0 到 1"):
        rules_from_list(items)
    with pytest.raises(ValueError, match="一串規則"):
        rules_from_list("nope")
    with pytest.raises(ValueError, match="一組欄位"):
        rules_from_list([42])


# ── 專案檔 ──────────────────────────────────────────────────────────────
def test_project_file_keeps_the_rules(tmp_path) -> None:
    path = tmp_path / "a.qcs"
    exp = Experiment(bases=("Z",), shots=100, seed=3, noise=RICH)
    save_project(path, Project(CircuitModel(num_qubits=2), exp))
    assert load_project(path).experiment == exp
    assert json.loads(path.read_text(encoding="utf-8"))["format_version"] == CURRENT_VERSION


def test_historical_v4_project_opens_with_only_quick_settings() -> None:
    project = load_project(DATA / "v4_custom_gate.qcs")
    noise = project.experiment.noise
    assert (noise.p1, noise.p2, noise.readout) == (0.02, 0.04, 0.01)
    assert noise.rules == () and noise.name == "" and noise.source is None
    assert project.experiment.shots == 2048


def test_old_files_without_a_noise_block_use_the_defaults() -> None:
    for name in ("v1_bell_noise.qcs", "v2_measure_condition.qcs", "v3_column_gaps.qcs"):
        assert load_project(DATA / name).experiment.noise.rules == ()


# ── 獨立的雜訊設定檔 ────────────────────────────────────────────────────
def test_file_dict_round_trip_and_stamps() -> None:
    data = to_file_dict(RICH)
    assert data["format_version"] == NOISE_FORMAT_VERSION and data["kind"] == KIND
    assert from_file_dict(json.loads(json.dumps(data))) == RICH


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda d: d.update(kind="something-else"), "不是 Qircuit Studio 的雜訊設定檔"),
        (lambda d: d.pop("format_version"), "缺少版本號"),
        (lambda d: d.update(format_version=0), "缺少版本號"),
        (lambda d: d.update(format_version=NOISE_FORMAT_VERSION + 1), "比較新的版本"),
        (lambda d: d["rules"].append({"channel": "nope"}), r"內容有問題.*第 6 條"),
        (lambda d: d.update(p1=5.0), "內容有問題"),
    ],
)
def test_bad_noise_files_are_explained(mutate, message) -> None:
    data = to_file_dict(RICH)
    mutate(data)
    with pytest.raises(NoiseFormatError, match=message):
        from_file_dict(data)
    with pytest.raises(NoiseFormatError, match="不是 Qircuit Studio"):
        from_file_dict([1, 2, 3])


def test_store_saves_lists_overwrites_and_deletes(tmp_path) -> None:
    store = NoiseProfileStore(tmp_path / "noise_profiles")
    changes: list[int] = []
    store.changed.connect(lambda *_a: changes.append(1))
    assert store.list_profiles() == ([], [])
    store.save(RICH)
    store.save(NoiseProfile(True, 0.0, 0.1, 0.0, (), "alpha"))
    profiles, warnings = store.list_profiles()
    assert warnings == [] and [p.name for p in profiles] == ["alpha", "我的雜訊"]
    assert store.get("我的雜訊") == RICH
    store.save(NoiseProfile(True, 0.2, 0.2, 0.2), "alpha")  # 同名：取代
    assert store.get("alpha").p1 == 0.2 and len(store.list_profiles()[0]) == 2
    store.delete("alpha")
    assert [p.name for p in store.list_profiles()[0]] == ["我的雜訊"]
    assert len(changes) == 4
    store.delete("never-existed")  # 不存在也不出錯


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("AB", "A:B"),
        ("User", "user"),
        ("量" * 60 + "甲", "量" * 60 + "乙"),
        ("雜訊🧪", "雜:訊🧪"),
    ],
)
def test_profile_name_collisions_survive_reload_update_and_delete(tmp_path, first, second) -> None:
    store = NoiseProfileStore(tmp_path)
    original = store.save(NoiseProfile(p1=0.02), first)
    assert store.get(second) is None
    store.delete(second)
    assert store.get(first).p1 == 0.02
    other = store.save(NoiseProfile(p1=0.27), second)
    assert original.name.casefold() != other.name.casefold()
    assert len(other.stem) <= 60
    store = NoiseProfileStore(tmp_path)
    assert store.get(first).p1 == 0.02 and store.get(second).p1 == 0.27
    assert store.save(NoiseProfile(p1=0.31), second) == other
    assert store.get(first).p1 == 0.02 and store.get(second).p1 == 0.31
    store.delete(first)
    store.delete(first)  # 原名空出來也不能改查別的檔案
    assert store.get(first) is None and store.get(second).p1 == 0.31
    assert store.save(NoiseProfile(p1=0.38), second) == other
    store.delete(second)
    assert store.list_profiles() == ([], [])


def test_profile_delete_never_guesses_a_path_or_replaces_an_unreadable_file(tmp_path) -> None:
    store = NoiseProfileStore(tmp_path)
    broken = tmp_path / "AB.json"
    broken.write_text("{", encoding="utf-8")
    store.delete("A:B")
    saved = store.save(RICH, "AB")
    assert broken.read_text(encoding="utf-8") == "{"
    moved = saved.rename(tmp_path / "moved.json")
    assert store.save(NoiseProfile(p1=0.21), "AB") == moved
    assert store.get("AB").p1 == 0.21
    store.delete("AB")
    assert not moved.exists() and broken.exists()


def test_import_keeps_colliding_profiles_and_the_original_source(tmp_path) -> None:
    store = NoiseProfileStore(tmp_path / "np")
    store.save(NoiseProfile(p1=0.02), "AB")
    source = tmp_path / "shared.json"
    store.export_file(NoiseProfile(p1=0.27, name=" A:B "), source)
    data = source.read_bytes()
    assert store.import_file(source).name == "A:B"
    assert store.get("AB").p1 == 0.02 and store.get("A:B").p1 == 0.27
    assert source.read_bytes() == data
    store.save(NoiseProfile(p1=0.12), "A:B")
    assert store.import_file(source) is None  # 沒有確認就不能覆蓋
    assert store.get("A:B").p1 == 0.12


def test_store_skips_broken_files_and_reports_them(tmp_path) -> None:
    folder = tmp_path / "np"
    store = NoiseProfileStore(folder)
    store.save(RICH)
    (folder / "壞掉.json").write_text("{不是 json", encoding="utf-8")
    (folder / "別種.json").write_text(json.dumps({"hello": 1}), encoding="utf-8")
    profiles, warnings = store.list_profiles()
    assert [p.name for p in profiles] == ["我的雜訊"]
    assert len(warnings) == 2 and any("壞掉.json" in w and "JSON" in w for w in warnings)


def test_store_import_and_export(tmp_path) -> None:
    store = NoiseProfileStore(tmp_path / "np")
    out = tmp_path / "share.json"
    store.export_file(RICH, out)
    assert read_profile(out) == RICH
    other = NoiseProfileStore(tmp_path / "np2")
    assert other.import_file(out) == RICH and other.get("我的雜訊") == RICH
    nameless = tmp_path / "from_friend.json"
    store.export_file(NoiseProfile(True, 0.1, 0.1, 0.1), nameless)
    assert other.import_file(nameless).name == "from_friend"  # 沒有名稱就用檔名


def test_store_names_cannot_escape_the_folder(tmp_path) -> None:
    assert slugify('a/b\\c:*?"<>|d') == "abcd"
    for bad in ("", "   ", "...", "con", "com1", "LPT9", "con.backup"):
        with pytest.raises(ValueError, match="名稱"):
            slugify(bad)
    store = NoiseProfileStore(tmp_path / "np")
    path = store.save(RICH, "../../evil")
    assert path.parent == tmp_path / "np"


def test_a_backend_source_survives_project_file_and_noise_file(tmp_path) -> None:
    profile = NoiseProfile(True, 0.0, 0.0, 0.0, (), "manila", "fake_backend:FakeManilaV2")
    path = tmp_path / "b.qcs"
    save_project(path, Project(CircuitModel(num_qubits=2), Experiment(noise=profile)))
    assert load_project(path).experiment.noise == profile
    assert from_file_dict(json.loads(json.dumps(to_file_dict(profile)))) == profile
    store = NoiseProfileStore(tmp_path / "np")
    store.save(profile)
    assert store.get("manila").source == "fake_backend:FakeManilaV2"


# ── 設定（Settings）⇄ 實驗 ──────────────────────────────────────────────
def test_rules_travel_through_settings_and_back(ctx) -> None:
    s = ctx.settings
    exp = Experiment(bases=("Z", "X"), shots=64, seed=9, noise=RICH)
    apply_experiment(s, exp)
    back = experiment_from_settings(s)
    assert back.noise.rules == RICH.rules and back.noise.p2 == RICH.p2
    apply_noise_preset(s)  # 作業預設：清掉進階規則
    assert experiment_from_settings(s).noise == homework_experiment().noise


def test_changing_a_rule_makes_old_results_stale(ctx) -> None:
    s = ctx.settings
    model = CircuitModel(num_qubits=2)
    before = config_hash(model, s)
    apply_experiment(s, Experiment(noise=RICH))
    assert config_hash(model, s) != before
    s.set("sim.noise_rules", [])
    s.set("sim.noise_source", "")
    apply_experiment(s, Experiment())
    assert config_hash(model, s) == before


def test_a_hand_edited_bad_rule_list_is_refused(ctx) -> None:
    s = ctx.settings
    with pytest.raises(ValueError, match="不合法"):
        s.set("sim.noise_rules", [{"channel": "depolarizing", "params": {"p": 9}}])
    assert s.get("sim.noise_rules") == []


# ── 產生的 Qiskit 程式碼 ────────────────────────────────────────────────
def run_script(tmp_path, code: str) -> dict:
    script = tmp_path / "generated.py"
    script.write_text(code, encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-I", "-X", "utf8", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert run.returncode == 0, run.stderr
    line = next(ln for ln in run.stdout.splitlines() if ln.startswith("RESULT_JSON "))
    return json.loads(line.removeprefix("RESULT_JSON "))


def test_generated_code_with_rules_runs_standalone_and_matches_the_app(tmp_path) -> None:
    model = TEMPLATES.get("bell.phi_plus").build()
    exp = Experiment(
        bases=("Z", "X"),
        shots=2048,
        seed=5,
        noise=NoiseProfile(
            True,
            0.01,
            0.05,
            0.0,
            (
                NoiseRule.make("amplitude_damping", gates="all_1q", qubits=[0], gamma=0.05),
                NoiseRule.make(
                    "thermal_relaxation", gates=["cx"], t1=5e-5, t2=6e-5, gate_time=2e-7
                ),
                NoiseRule.make("pauli", gates=["h"], px=0.01, py=0.01, pz=0.02),
                NoiseRule.make("readout", p01=0.01, p10=0.04),
                NoiseRule.make("readout", qubits=[1], p01=0.05, p10=0.1),
            ),
        ),
    )
    code = generate_qiskit_code(model, exp)
    assert "amplitude_damping_error" in code and "add_readout_error" in code
    produced = run_script(tmp_path, code)
    app = run_simulation(SimRequest(model.snapshot(), exp))
    for basis in ("Z", "X"):
        assert produced["bases"][basis]["noisy_counts"] == app.bases[basis].noisy_counts
    assert produced["fidelity"] == pytest.approx(app.fidelity, abs=1e-12)


def test_generated_code_without_rules_keeps_the_original_quick_settings_form() -> None:
    code = generate_qiskit_code(CircuitModel(1), homework_experiment())
    assert "P1, P2, P_RO = 0.01, 0.05, 0.03" in code and "add_readout_error" not in code
    assert "from qiskit_aer.noise import NoiseModel, ReadoutError, depolarizing_error" in code


def test_disabled_rules_are_not_written_into_the_code() -> None:
    off = NoiseRule.make("bit_flip", gates="all_1q", p=0.3, enabled=False)
    code = generate_qiskit_code(
        CircuitModel(1), Experiment(noise=NoiseProfile(True, 0, 0, 0, (off,)))
    )
    compile(code, "<generated>", "exec")
    assert "pauli_error" not in code and "pass  # 沒有任何誤差" in code


def test_a_profile_saved_by_notepad_with_a_byte_order_mark_opens(tmp_path) -> None:
    store = NoiseProfileStore(tmp_path)
    path = store.save(NoiseProfile(enabled=True, p1=0.02, name="記事本"))
    path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8-sig")
    assert read_profile(path).p1 == 0.02
