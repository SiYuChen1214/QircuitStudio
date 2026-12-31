"""執行紀錄：說得出一筆結果是用什麼設定算出來的，內容取自實際執行的那一份設定。"""

from __future__ import annotations

import ast
import platform
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime

import pytest
import qiskit
import qiskit_aer

from qcs.build_info import display_version
from qcs.core import messages
from qcs.core.io.run_record import RunRecord, record_rows, record_text, script_with_record
from qcs.core.model.experiment import Experiment, NoiseProfile, NoiseRule, homework_experiment
from qcs.core.sim.backends import DEFAULT_BACKEND, MPS_BACKEND
from qcs.core.sim.service import SimRequest, SimResult, run_simulation
from qcs.core.sim.truncation import MpsFidelity
from qcs.core.templates import TEMPLATES
from tests.core.test_script_backends import BUILTIN

RULES = (
    NoiseRule.make("amplitude_damping", gates=("x", "h"), qubits=(0,), gamma=0.02),
    NoiseRule.make("phase_damping", gates="all_2q", enabled=False, gamma=0.4),
    NoiseRule.make("bit_flip", gates="all_2q", p=0.125),
)


def run(experiment: Experiment) -> SimResult:
    model = TEMPLATES.get("bell.phi_plus").build()
    return run_simulation(SimRequest(model.snapshot(), experiment))


def text_of(experiment: Experiment, **kwargs) -> str:
    model = TEMPLATES.get("bell.phi_plus").build()
    return record_text(record_rows(RunRecord.planned(model, experiment), **kwargs))


@pytest.fixture
def english() -> Iterator[None]:
    before = messages.language()
    messages.set_language("en")
    yield
    messages.set_language(before)


def test_result_carries_the_experiment_and_versions_it_was_computed_with() -> None:
    exp = replace(homework_experiment(), shots=128, seed=987654)
    result = run(exp)
    assert result.experiment == exp
    assert result.versions == {
        "Qircuit Studio": display_version(),
        "Python": platform.python_version(),
        "qiskit": qiskit.__version__,
        "qiskit-aer": qiskit_aer.__version__,
    }


def test_record_lists_every_setting_that_affects_the_counts() -> None:
    exp = Experiment(("X",), 321, 77, NoiseProfile(True, 0.011, 0.052, 0.033, RULES))
    result = run(exp)
    result.config_hash = "0123456789abcdef" * 4
    rows = record_rows(RunRecord.from_result(result))
    assert dict(rows)["指紋"] == "sha256 0123456789ab（電路與設定）"
    text = record_text(rows)
    for expected in (
        *("321", "77", "X", "0.011", "0.052", "0.033", "optimization_level=0"),
        *(qiskit.__version__, qiskit_aer.__version__, display_version(), platform.python_version()),
        *("amplitude_damping", "gamma=0.02", "x, h", "q0", "bit_flip", "p=0.125"),
    ):
        assert expected in text, expected
    assert "phase_damping" not in text  # 停用的規則沒有套用，不列


@pytest.mark.parametrize("backend", BUILTIN)
def test_record_matches_what_the_simulator_was_really_given(backend: str, monkeypatch) -> None:
    """紀錄是文字，執行端改了它不會自己跟著變：攔下真正的轉譯與執行呼叫，一項一項核對。"""
    levels: set[int] = set()
    sampled: list[tuple[dict, object]] = []
    transpile, sample = qiskit.transpile, qiskit_aer.AerSimulator.run

    def spy_transpile(*args, **kwargs):
        levels.add(kwargs["optimization_level"])
        return transpile(*args, **kwargs)

    def spy_run(self, *args, **kwargs):
        if "shots" in kwargs:  # 算保真度的那一次不取樣
            sampled.append((kwargs, self.options))
        return sample(self, *args, **kwargs)

    monkeypatch.setattr(qiskit, "transpile", spy_transpile)
    monkeypatch.setattr(qiskit_aer.AerSimulator, "run", spy_run)
    result = run(replace(homework_experiment(), shots=128, seed=987654, backend=backend))
    rows = dict(record_rows(RunRecord.from_result(result)))

    assert [rows["轉譯"]] == [f"optimization_level={level}" for level in levels]
    assert len(sampled) == 4  # Z、X 兩個基底，各有理想與含雜訊
    # 和 Aer 預設值不同的參數，要剛好就是紀錄列出來的那幾項：不能寫錯，也不能漏寫
    recorded = dict(re.findall(r"(\w+)=([^,\s]+)", rows["取樣後端"]))
    defaults = qiskit_aer.AerSimulator().options
    for kwargs, options in sampled:
        assert (rows["shots"], rows["seed"]) == (
            str(kwargs["shots"]),
            str(kwargs["seed_simulator"]),
        )
        changed = {k: str(v) for k, v in options.items() if v != defaults.get(k)}
        changed.pop("noise_model", None)  # 雜訊另外成行
        assert changed == recorded


def test_finish_time_has_a_utc_offset_so_it_means_the_same_everywhere() -> None:
    result = run(replace(homework_experiment(), shots=16))
    rows = dict(record_rows(RunRecord.from_result(result)))
    finished = datetime.fromisoformat(rows["完成時間"])
    assert finished.tzinfo is not None
    assert finished.timestamp() == pytest.approx(result.finished_at, abs=1)


def test_settings_that_have_not_been_run_say_so_and_show_no_fingerprint() -> None:
    rows = dict(
        record_rows(RunRecord.planned(TEMPLATES.get("bell.phi_plus").build(), Experiment()))
    )
    assert "尚未執行" in rows["完成時間"]
    assert not any("指紋" in label for label in rows)


def test_noise_off_does_not_list_unused_parameters() -> None:
    text = text_of(Experiment(noise=NoiseProfile(False, 0.011, 0.052, 0.033, RULES)))
    assert "關閉" in text
    assert not any(value in text for value in ("0.011", "0.052", "0.033", "amplitude_damping"))


def test_fake_backend_replaces_the_settings_it_ignores() -> None:
    """選了假後端，快速設定與規則都不套用：列出來會讓人以為有作用。"""
    noise = NoiseProfile(True, 0.011, 0.052, 0.033, RULES, source="fake_backend:FakeManilaV2")
    text = text_of(Experiment(noise=noise))
    assert "FakeManilaV2" in text and "qiskit-ibm-runtime" in text
    assert not any(value in text for value in ("0.011", "0.052", "0.033", "amplitude_damping"))


def test_mps_record_shows_how_the_state_is_truncated() -> None:
    text = text_of(Experiment(backend=MPS_BACKEND))
    assert "matrix_product_state_max_bond_dimension=64" in text
    assert "matrix_product_state_truncation_threshold=1e-12" in text


def test_plugin_backend_record_says_the_script_cannot_reproduce_it() -> None:
    text = text_of(Experiment(backend="gone.sampler"))
    assert "gone.sampler" in text and "外掛" in text


def test_saved_script_starts_with_the_record_and_pins_the_versions() -> None:
    record = RunRecord.from_result(run(replace(homework_experiment(), shots=16)))
    script = script_with_record("import json\n", record)
    head, code = script.split("\n#\n")
    assert code == "import json\n"
    assert all(line.startswith("# ") for line in head.splitlines())
    assert f"qiskit=={qiskit.__version__} qiskit-aer=={qiskit_aer.__version__}" in head
    for label, value in record_rows(record):
        assert f"{label}：{value}" in head


def test_text_from_plugins_and_project_files_cannot_become_code() -> None:
    evil = "名稱\nraise SystemExit(1)\r\u2028x = 1"
    noise = NoiseProfile(True, rules=(NoiseRule.make("bit_flip", gates=("x\nimport os",), p=0.1),))
    record = RunRecord.planned(TEMPLATES.get("bell.phi_plus").build(), Experiment(noise=noise))
    script = script_with_record("pass\n", record, backend_title=evil)
    assert "raise SystemExit(1)" in script and "import os" in script  # 文字還在，但只是註解
    assert len(ast.parse(script).body) == 1


def test_english_record_has_no_chinese(english) -> None:
    exp = Experiment(noise=NoiseProfile(True, 0.01, 0.05, 0.03, RULES), backend="gone.sampler")
    record = RunRecord.planned(TEMPLATES.get("bell.phi_plus").build(), exp)
    script = script_with_record("pass\n", record)
    assert "Sampling backend: gone.sampler" in script and "Noise rule 2: bit_flip" in script
    assert not re.search(r"[\u3000-\u9fff\uff00-\uffef]", script)


MPS_LABEL = "MPS 估計保真度"


def mps_rows(
    fidelity: MpsFidelity | None,
    *,
    qubits: int = 14,
    backend: str = MPS_BACKEND,
    finished: float | None = 1.8e9,  # 2027 年。1970 年初的時間在 Windows 換算不了，會丟 OSError
) -> dict[str, str]:
    record = RunRecord(Experiment(backend=backend), {}, qubits, 1, finished, mps_fidelity=fidelity)
    return dict(record_rows(record))


@pytest.mark.parametrize(
    ("fidelity", "expected"),
    [
        (MpsFidelity(1, None), "理想約 1.000"),
        (MpsFidelity(1, 0.1834), "理想約 1.000、含雜訊約 0.18"),
        # 門檻附近多印一位，才看得出是低於還是高於 0.99
        (MpsFidelity(0.9862, 0.9949), "理想約 0.986、含雜訊約 0.995"),
        (None, "沒有完成檢查，無法判斷取樣有沒有失真"),
    ],
)
def test_record_tells_how_much_of_the_state_mps_kept(fidelity, expected) -> None:
    assert mps_rows(fidelity)[MPS_LABEL] == expected


@pytest.mark.parametrize(
    "where", [{"backend": DEFAULT_BACKEND}, {"qubits": 13}, {"finished": None}]
)
def test_record_leaves_the_estimate_out_when_there_is_nothing_to_check(where) -> None:
    assert MPS_LABEL not in mps_rows(None, **where)


def test_estimate_follows_the_result_even_when_its_plugin_is_gone() -> None:
    result = run(replace(homework_experiment(), shots=16))
    result.mps_fidelity = MpsFidelity(0.5, None)
    result.experiment = replace(result.experiment, backend="removed_plugin")
    rows = dict(record_rows(RunRecord.from_result(result)))
    assert rows[MPS_LABEL] == "理想約 0.50"


def test_estimate_is_in_english_too(english) -> None:
    rows = mps_rows(MpsFidelity(1, 0.1834))
    assert rows["Estimated MPS fidelity"] == "ideal 1.000, noisy 0.18"
    assert "check" in mps_rows(None)["Estimated MPS fidelity"].lower()
