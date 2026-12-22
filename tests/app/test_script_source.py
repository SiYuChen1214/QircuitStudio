"""完整腳本與執行紀錄用哪一份設定：結果仍有效時用那次實際執行的，否則用目前的設定。"""

from __future__ import annotations

from dataclasses import replace

import pytest

from qcs.app import run_record
from qcs.app.context import AppContext
from qcs.app.edits import AddOperation
from qcs.app.experiment import experiment_from_settings
from qcs.core.sim.service import SimRequest, run_simulation


@pytest.fixture
def ran(ctx: AppContext) -> AppContext:
    """開著隨機種子跑過一次：實際的種子是 987654，設定裡寫的仍是 42。"""
    ctx.load_template("bell.phi_plus")
    ctx.settings.set("sim.shots", 64)
    ctx.settings.set("sim.random_seed", True)
    experiment = replace(experiment_from_settings(ctx.settings), seed=987654)
    result = run_simulation(
        SimRequest(ctx.document.model.snapshot(), experiment, ctx.document.revision)
    )
    result.config_hash = ctx.current_config_hash()
    assert ctx.results.accept_result(result, ctx.document.revision)
    return ctx


def test_script_uses_the_seed_the_result_was_really_computed_with(ran: AppContext) -> None:
    assert "SEED = 987654\n" in run_record.script_text(ran)
    text = run_record.script_file_text(ran)
    assert "SEED = 987654\n" in text and "# seed：987654\n" in text
    assert "尚未執行" not in text


def test_script_follows_the_settings_once_the_result_is_stale(ran: AppContext) -> None:
    ran.settings.set("sim.shots", 128)
    text = run_record.script_file_text(ran)
    assert "SHOTS = 128\n" in text and "SEED = 42\n" in text
    assert "尚未執行" in text and "987654" not in text


def test_editing_the_circuit_also_detaches_the_script_from_the_result(ran: AppContext) -> None:
    ran.document.execute(AddOperation("x", (0,)))
    assert "尚未執行" in run_record.script_file_text(ran)
    ran.document.undo()
    assert "SEED = 987654\n" in run_record.script_file_text(ran)  # 復原後又對得上那次的結果


def test_script_can_be_saved_before_anything_has_run(ctx: AppContext) -> None:
    ctx.load_template("bell.phi_plus")
    text = run_record.script_file_text(ctx)
    assert "尚未執行" in text and "SEED = 42\n" in text
    compile(text, "<saved>", "exec")


def test_shown_record_belongs_to_the_result_even_after_settings_change(ran: AppContext) -> None:
    ran.settings.set("sim.shots", 128)
    rows = dict(run_record.result_rows(ran))
    assert rows["shots"] == "64" and rows["seed"] == "987654"


def test_there_is_no_record_without_a_result(ctx: AppContext) -> None:
    assert run_record.result_rows(ctx) == []


def test_record_uses_the_backend_name_shown_in_the_interface(ran: AppContext) -> None:
    assert dict(run_record.result_rows(ran))["取樣後端"] == ran.tr("backend.aer")
