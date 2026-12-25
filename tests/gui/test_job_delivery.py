"""Regression tests for queued Qt completion delivery."""

from types import SimpleNamespace

from qcs.app.edits import AddOperation
from qcs.gui.jobs import runner


def test_finished_thread_still_owns_queued_result(ctx, qtbot, monkeypatch):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    monkeypatch.setattr(runner.SimJob, "run", lambda job: job.was_cancelled.emit())
    try:
        assert jobs.run_experiment()
        assert jobs.job.wait(5000)  # GUI event loop has not dispatched the result yet.
        assert ctx.results.running
        assert not jobs.run_experiment()
        qtbot.waitUntil(lambda: not ctx.results.running)
        assert jobs.run_experiment()
        qtbot.waitUntil(lambda: not ctx.results.running)
    finally:
        jobs.shutdown()


def test_failed_old_calibration_restarts_for_new_result(ctx, qtbot, monkeypatch):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    calls = []
    old, new = SimpleNamespace(finished_at=1), SimpleNamespace(finished_at=2)

    def calibrate(circuit, experiment, result):
        calls.append(result)
        if result is old:
            raise ValueError("old job failed")
        return SimpleNamespace(result_stamp=result.finished_at)

    monkeypatch.setattr(runner, "mitigate_result", calibrate)
    jobs._last_run = ({}, None)
    ctx.results.result = old
    try:
        ctx.settings.set("sim.mitigate_readout", True)
        assert jobs._mitigation_job.wait(5000)
        ctx.results.result = new
        qtbot.waitUntil(lambda: ctx.results.current_mitigation() is not None, timeout=2000)
        assert calls == [old, new]
    finally:
        jobs.shutdown()


def test_disable_clears_calibration_busy_indicator(ctx, qtbot, monkeypatch):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    monkeypatch.setattr(runner.MitigationJob, "start", lambda job: None)
    jobs._last_run = ({}, None)
    ctx.results.result = SimpleNamespace(finished_at=1)
    ctx.settings.set("sim.mitigate_readout", True)
    assert ctx.results.mitigation_running
    ctx.settings.set("sim.mitigate_readout", False)
    assert not ctx.results.mitigation_running
    jobs.shutdown()


def test_reenable_between_result_and_finished(ctx, qtbot, monkeypatch):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    started = []
    monkeypatch.setattr(runner.MitigationJob, "start", lambda job: started.append(job))
    jobs._last_run = ({}, None)
    ctx.results.result = SimpleNamespace(finished_at=1)
    ctx.settings.set("sim.mitigate_readout", True)
    started[0].done.emit(SimpleNamespace(result_stamp=1))
    ctx.settings.set("sim.mitigate_readout", False)
    ctx.settings.set("sim.mitigate_readout", True)
    started[0].finished.emit()
    assert len(started) == 2
    started[1].failed.emit(ValueError("calibration failed"))
    started[1].finished.emit()
    assert ctx.results.mitigation_error is not None
    assert len(started) == 2
    jobs.shutdown()


def test_statevector_is_only_recomputed_when_the_circuit_changes(ctx, qtbot):
    """存檔、改斷點都會送出 changed（標題列要更新），但電路沒變，不必重算、面板也不必重畫。"""
    jobs = runner.JobRunner(ctx)
    try:
        jobs._timer.stop()
        ctx.document.mark_saved()
        ctx.document.touch_extras()
        ctx.document.mark_dirty()
        assert not jobs._timer.isActive()
        ctx.document.execute(AddOperation("h", (0,)))
        assert jobs._timer.isActive()
        jobs._timer.stop()
        ctx.document.undo()
        assert jobs._timer.isActive()
    finally:
        jobs.shutdown()


def test_only_methods_that_store_the_whole_state_are_blocked_by_memory(ctx, monkeypatch):
    """30 個位元的狀態向量要 16 GB，但矩陣乘積態只要幾 MB：選了 Aer MPS 就不該擋。"""
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    notes = []
    monkeypatch.setattr(jobs, "_notify", lambda title, text: notes.append(title))
    monkeypatch.setattr(runner, "available_memory", lambda: 4 * 1024**3)
    monkeypatch.setattr(runner.SimJob, "run", lambda job: job.was_cancelled.emit())
    ctx.document.model.num_qubits = 30
    try:
        assert not jobs.run_experiment()  # 內建的 Aer：要存整個狀態向量
        assert notes == ["memory.title"]
        ctx.settings.set("sim.backend", "aer_mps")
        assert jobs.run_experiment()
        assert notes == ["memory.title"]
        assert jobs.job.wait(5000)
    finally:
        jobs.shutdown()
