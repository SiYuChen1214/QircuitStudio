"""A QThread can finish before the GUI delivers its last queued signals."""

from types import SimpleNamespace

import pytest

from qcs.gui.jobs import runner


def test_shutdown_ignores_a_queued_statevector(ctx, qapp, monkeypatch):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    monkeypatch.setattr(runner, "compute_statevector", lambda snapshot: object())
    try:
        jobs._start_state_job()
        assert jobs._state_job.wait(5000)
        assert ctx.results.statevector_revision == -1  # Still queued on the GUI thread.
    finally:
        jobs.shutdown()
    qapp.processEvents()
    assert ctx.results.statevector_revision == -1


@pytest.mark.parametrize("completion", ["succeeded", "failed", "was_cancelled"])
def test_shutdown_ignores_queued_sampling_events(ctx, qapp, monkeypatch, completion):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    errors = []
    monkeypatch.setattr(ctx, "report_error", lambda *args: errors.append(args))

    def finish(job):
        job.progressed.emit(0.75, "running")
        if completion == "succeeded":
            job.succeeded.emit(SimpleNamespace(revision=job.request.revision, elapsed=0.5))
        elif completion == "failed":
            job.failed.emit(ValueError("sample error"))
        else:
            job.was_cancelled.emit()

    monkeypatch.setattr(runner.SimJob, "run", finish)
    try:
        assert jobs.run_experiment()
        assert jobs.job.wait(5000)
        assert ctx.results.running and ctx.results.result is None
    finally:
        jobs.shutdown()
    delivered = []
    ctx.results.run_state_changed.connect(lambda: delivered.append("run"))
    ctx.results.sample_result_changed.connect(lambda: delivered.append("sample"))
    qapp.processEvents()
    assert not delivered and not errors
    assert not ctx.results.running
    assert ctx.results.result is None and ctx.results.message_key is None


@pytest.mark.parametrize("failed", [True, False])
def test_shutdown_ignores_queued_mitigation(ctx, qapp, monkeypatch, failed):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()

    def calibrate(circuit, experiment, result):
        if failed:
            raise ValueError("calibration error")
        return SimpleNamespace(result_stamp=result.finished_at)

    monkeypatch.setattr(runner, "mitigate_result", calibrate)
    jobs._last_run = ({}, None)
    ctx.results.result = SimpleNamespace(finished_at=1)
    try:
        ctx.settings.set("sim.mitigate_readout", True)
        assert jobs._mitigation_job.wait(5000)
        assert ctx.results.mitigation_running
    finally:
        jobs.shutdown()
    delivered = []
    ctx.results.mitigation_changed.connect(lambda: delivered.append("mitigation"))
    qapp.processEvents()
    assert not delivered
    assert not ctx.results.mitigation_running
    assert ctx.results.current_mitigation() is None and ctx.results.mitigation_error is None


def test_live_runner_still_delivers_progress_statevector_and_result(ctx, qapp, monkeypatch):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    vector = object()
    sample = SimpleNamespace(revision=ctx.document.revision, elapsed=0.5)
    progress = []
    ctx.results.run_state_changed.connect(lambda: progress.append(ctx.results.progress))

    def finish(job):
        job.progressed.emit(0.75, "running")
        job.succeeded.emit(sample)

    monkeypatch.setattr(runner, "compute_statevector", lambda snapshot: vector)
    monkeypatch.setattr(runner.SimJob, "run", finish)
    try:
        jobs._start_state_job()
        assert jobs._state_job.wait(5000)
        assert jobs.run_experiment()
        assert jobs.job.wait(5000)
        qapp.processEvents()
        assert ctx.results.statevector is vector
        assert ctx.results.result is sample
        assert 0.75 in progress and not ctx.results.running
    finally:
        jobs.shutdown()
