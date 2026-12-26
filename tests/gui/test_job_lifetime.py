"""已結束的工作不能被自己的 Qt 訊號永久保留。"""

from __future__ import annotations

import gc
from types import SimpleNamespace
from weakref import ref

import pytest

from qcs.gui.jobs import inspector_job, runner
from qcs.gui.panels import compare_panel, quantum_info, scan_panel, transpile_panel

pytestmark = pytest.mark.gui


def wait_for_completion(job, qapp):
    reference = ref(job)
    assert job.wait(5000)
    qapp.processEvents()
    return reference


def test_finished_sampling_releases_the_previous_request(ctx, qapp, monkeypatch):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    monkeypatch.setattr(runner.SimJob, "run", lambda job: job.was_cancelled.emit())
    try:
        assert jobs.run_experiment()
        previous = wait_for_completion(jobs.job, qapp)
        assert jobs.run_experiment()
        wait_for_completion(jobs.job, qapp)
        gc.collect()
        assert previous() is None
    finally:
        jobs.shutdown()


@pytest.mark.parametrize("failed", [True, False])
def test_finished_calibration_releases_the_input_result(ctx, qapp, monkeypatch, failed):
    jobs = runner.JobRunner(ctx)
    jobs._timer.stop()
    jobs._last_run = ({}, None)
    ctx.results.result = SimpleNamespace(finished_at=1)

    def complete(job):
        if failed:
            job.failed.emit(ValueError("calibration failed"))
        else:
            job.done.emit(SimpleNamespace(result_stamp=1))

    monkeypatch.setattr(runner.MitigationJob, "run", complete)
    try:
        ctx.settings.set("sim.mitigate_readout", True)
        previous = wait_for_completion(jobs._mitigation_job, qapp)
        assert jobs._mitigation_job is None
        assert bool(ctx.results.mitigation_error) == failed
        gc.collect()
        assert previous() is None
    finally:
        jobs.shutdown()


@pytest.mark.parametrize("kind", ["timeline", "curve"])
def test_inspector_keeps_the_thread_only_until_its_completion_is_delivered(qapp, monkeypatch, kind):
    if kind == "timeline":
        job = inspector_job.TimelineJob(0, {}, None)
    else:
        job = inspector_job.CurveJob((), None, ())
    monkeypatch.setattr(type(job), "run", lambda _job: None)
    job.start()
    assert job.wait(5000)
    assert job in inspector_job._JOBS
    previous = ref(job)
    del job
    qapp.processEvents()
    gc.collect()
    assert previous() is None


def test_new_scan_and_comparison_do_not_retain_previous_threads(gui, qapp, monkeypatch):
    from tests.gui.test_scan_panel import bell, pick

    bell(gui)
    gui.ctx.settings.set("sim.p1", 0.01)
    scan = gui.window.docking.docks["results.scan"].widget()
    compare = gui.window.docking.docks["results.compare"].widget()
    pick(scan, "noise", "p2")
    monkeypatch.setattr(scan_panel.ScanJob, "run", lambda _job: None)
    monkeypatch.setattr(compare_panel.CompareJob, "run", lambda _job: None)
    previous = []
    for panel in (scan, compare):
        assert panel.run()
        previous.append(wait_for_completion(panel._job, qapp))
        assert panel.run()
        wait_for_completion(panel._job, qapp)
        assert panel.run_button.isEnabled()
    gc.collect()
    assert all(job() is None for job in previous)


@pytest.mark.parametrize("kind", ["transpile", "channel"])
def test_redrawing_analysis_releases_the_previous_circuit(themed, qtbot, qapp, monkeypatch, kind):
    ctx = themed.ctx
    if kind == "channel":
        ctx.settings.set("sim.noise_enabled", True)
        monkeypatch.setattr(quantum_info._ChannelJob, "run", lambda _job: None)
        panel = quantum_info.QuantumInfoPanel(ctx)
        start = panel._start_channel_job
    else:
        monkeypatch.setattr(transpile_panel.TranspileJob, "run", lambda _job: None)
        panel = transpile_panel.TranspilePanel(ctx)
        start = panel.run
    qtbot.addWidget(panel)
    start()
    previous = wait_for_completion(panel._job, qapp)
    start()
    wait_for_completion(panel._job, qapp)
    gc.collect()
    assert previous() is None
