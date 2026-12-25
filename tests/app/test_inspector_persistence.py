"""Persisted inspector choices must participate in save and recovery."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from qcs.app.edits import AddOperation
from qcs.app.paths import AppPaths
from qcs.app.project import current_project
from qcs.app.step_inspector import MODE_BEFORE_AFTER, MODE_PINNED, NOISY, inspector_of
from qcs.core.inspector import checks
from qcs.core.io.project import to_dict
from qcs.gui.app import build_context
from qcs.gui.autosave import AutosaveController
from qcs.gui.file_actions import CANCEL, FileController


@pytest.fixture
def inspector():
    program = Path("QCS_NoRealData_NotCreated")
    ctx, _host = build_context(AppPaths(program, program / "data", False), gui=False)
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.mark_saved()
    return ctx, inspector_of(ctx)


@pytest.mark.parametrize("change", ["pin-zero", "pin-one", "kind", "partition"])
def test_inspector_changes_prompt_and_autosave_without_invalidating_circuit(inspector, change):
    ctx, insp = inspector
    doc = ctx.document
    before = to_dict(current_project(ctx))
    revision, extras = doc.version_key
    prompts = []
    writes = []
    # Test the real decision methods without a modal UI or filesystem writes.
    file_controller = SimpleNamespace(
        ctx=ctx, prompt_unsaved=lambda: prompts.append(True) or CANCEL
    )
    autosave = SimpleNamespace(
        ctx=ctx,
        _holding=False,
        _written_revision=None,
        enabled=lambda: True,
        store=SimpleNamespace(write=lambda ctx: writes.append(to_dict(current_project(ctx)))),
    )
    if change == "pin-zero":
        insp.pin_base(0)
    elif change == "pin-one":
        insp.pin_base(1)
    elif change == "kind":
        insp.set_pinned_kind(NOISY)
    else:
        assert insp.set_partition((1,))
    after = to_dict(current_project(ctx))
    assert before != after
    assert doc.dirty and doc.version_key == (revision, extras + 1)
    assert FileController.confirm_discard(file_controller) is False
    assert prompts == [True]
    AutosaveController.flush(autosave)
    AutosaveController.flush(autosave)
    assert writes == [after]


def test_repeat_or_mode_switch_does_not_mark_project_dirty(inspector):
    ctx, insp = inspector
    insp.pin_base(0)
    insp.set_pinned_kind(NOISY)
    assert insp.set_partition((1,))
    ctx.document.mark_saved()
    version = ctx.document.version_key
    insp.set_mode(MODE_BEFORE_AFTER)
    insp.pin_base(0)
    assert insp.mode == MODE_PINNED
    insp.set_mode(MODE_BEFORE_AFTER)
    insp.set_pinned_kind(NOISY)
    assert insp.mode == MODE_PINNED
    assert insp.set_partition((1,))
    assert not insp.set_partition(())
    insp.load_data(insp.export_data())
    assert ctx.document.version_key == version
    assert not ctx.document.dirty


def test_selecting_implicit_default_partition_is_a_noop(inspector):
    ctx, insp = inspector
    version = ctx.document.version_key
    assert insp.export_data().partition is None
    assert insp.set_partition(insp.partition)
    assert insp.export_data().partition is None
    assert ctx.document.version_key == version
    assert not ctx.document.dirty


def test_inspector_runner_only_schedules_for_circuit_edits(inspector, qapp, monkeypatch):
    from qcs.gui.jobs.inspector_job import InspectorRunner

    ctx, insp = inspector
    runner = InspectorRunner(ctx)
    scheduled = []
    monkeypatch.setattr(runner, "schedule", lambda: scheduled.append(ctx.document.revision))
    current_revision = ctx.document.revision
    insp.pin_base(0)
    insp.set_pinned_kind(NOISY)
    insp.set_partition((1,))
    ctx.document.mark_saved()
    assert scheduled == []
    ctx.document.execute(AddOperation("h", (1,)))
    assert scheduled == [current_revision + 1]
    runner.shutdown()


def test_persisting_an_inspector_setting_keeps_timeline_error(inspector):
    from qcs.app.step_inspector import TOOLARGE

    ctx, insp = inspector
    assert insp.accept(ctx.document.revision, None, "size")
    insp.pin_base(0)
    assert ctx.document.dirty
    assert (insp.status, insp.error) == (TOOLARGE, "size")
    ctx.document.mark_saved()
    assert (insp.status, insp.error) == (TOOLARGE, "size")


def test_pinning_does_not_accept_stale_noise_timeline(inspector):
    from qcs.app.step_inspector import LOADING, READY

    ctx, insp = inspector
    rev = ctx.document.revision
    old_timeline = SimpleNamespace(revision=rev, last_step=1)
    assert insp.accept(rev, old_timeline)
    assert insp.status == READY
    insp.invalidate()
    insp.set_pinned_kind(NOISY)
    assert insp.status == LOADING
    assert insp.timeline is old_timeline


def test_a_full_breakpoint_list_does_not_block_assertions(inspector):
    """兩份清單的上限各自計算（訊息也是這樣寫的）。"""
    _ctx, insp = inspector
    for k in range(checks.MAX_ITEMS):
        insp.add_condition(f"S > {k / 100}")
    with pytest.raises(ValueError):
        insp.add_condition("S > 1")
    with pytest.raises(ValueError):
        insp.toggle_gate_breakpoint(1)
    item = insp.add_assertion(1, checks.EXPECTED_TEXT, "|00>")
    assert insp.assertions == [item]
    assert item.id not in {bp.id for bp in insp.breakpoints}


def test_a_job_that_ends_while_being_replaced_still_restarts(inspector, qtbot, monkeypatch):
    """舊工作剛好在「還在跑嗎」和「結束時叫我」之間結束：不能因此永遠停在「計算中」。"""
    import threading

    from qcs.gui.jobs import inspector_job

    ctx, insp = inspector
    insp.active = True
    runner = inspector_job.InspectorRunner(ctx)
    started, ended = [], set()

    def start(job):  # 不真的算；工作在第一次被問「還在跑嗎」時才結束
        started.append(job)

    def is_running(job):
        if job in ended:
            return False
        ended.add(job)
        worker = threading.Thread(target=job.finished.emit)
        worker.start()
        worker.join()
        return True

    monkeypatch.setattr(inspector_job.TimelineJob, "start", start)
    monkeypatch.setattr(inspector_job.TimelineJob, "isRunning", is_running)
    try:
        runner._start()
        ctx.document.execute(AddOperation("x", (0,)))
        runner._timer.stop()
        runner._start()
        qtbot.waitUntil(lambda: len(started) == 2, timeout=2000)
        assert started[1].revision == ctx.document.revision
    finally:
        runner.shutdown()
