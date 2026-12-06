"""Regression tests for queued Qt completion delivery."""

from types import SimpleNamespace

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
