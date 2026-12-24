"""關窗時的背景通道與轉譯：先確認未存檔，再停排程、等工作自行離開。"""

from threading import Event

import pytest
from PySide6.QtCore import QTimer

from qcs.gui.panels import quantum_info, transpile_panel

pytestmark = pytest.mark.gui


def _panels(gui):
    docks = gui.window.docking.docks
    return docks["results.info"].widget(), docks["results.transpile"].widget()


def test_cancelled_close_keeps_both_panel_schedulers_running(gui, monkeypatch):
    info, transpile = _panels(gui)
    info._debounce.start(30000)
    transpile._timer.start(30000)
    monkeypatch.setattr(gui.window.files, "confirm_discard", lambda: False)
    assert not gui.window.close()
    assert gui.window.isEnabled()
    assert info._debounce.isActive() and transpile._timer.isActive()
    monkeypatch.setattr(gui.window.files, "confirm_discard", lambda: True)
    assert gui.window.close()
    assert not info._debounce.isActive() and not transpile._timer.isActive()


def test_closing_with_active_jobs_waits_without_blocking_and_never_restarts(
    gui, monkeypatch, qtbot
):
    info, transpile = _panels(gui)
    window = gui.window
    release = Event()
    started = [Event(), Event()]
    prompts = []

    def confirm():
        prompts.append(True)
        return True

    monkeypatch.setattr(window.files, "confirm_discard", confirm)

    def run_channel(job):
        started[0].set()
        release.wait(8)
        job.done.emit(job.revision, None, None, "late error")

    def run_transpile(job):
        started[1].set()
        release.wait(8)
        job.failed.emit(RuntimeError("late error"))

    monkeypatch.setattr(quantum_info._ChannelJob, "run", run_channel)
    monkeypatch.setattr(transpile_panel.TranspileJob, "run", run_transpile)
    errors = []
    monkeypatch.setattr(gui.ctx, "report_error", lambda *args: errors.append(args))
    gui.ctx.settings.set("sim.noise_enabled", True)
    info._start_channel_job()
    assert transpile.run()
    jobs = (info._job, transpile._job)
    try:
        qtbot.waitUntil(lambda: all(event.is_set() for event in started), timeout=3000)
        transpile._rerun = True
        info._debounce.start(30000)
        transpile._timer.start(30000)
        assert not window.close()
        assert not window.close()
        assert prompts == [True]
        assert not window.isEnabled()
        assert all(job.isRunning() for job in jobs)
        assert jobs[0].isInterruptionRequested() and jobs[1]._cancel
        assert not info._debounce.isActive() and not transpile._timer.isActive()
        # 不能等到工作完成後才處理事件；由 GUI 自己收到定時器才放行。
        QTimer.singleShot(50, window, release.set)
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=4000)
        assert release.is_set() and not any(job.isRunning() for job in jobs)
        # 關窗只看執行緒停了沒。等排隊的訊號都處理完（工作移出 _JOBS），才知道遲到的錯誤有沒有跳出來
        qtbot.waitUntil(
            lambda: (
                not any(job in quantum_info._JOBS or job in transpile_panel._JOBS for job in jobs)
            ),
            timeout=4000,
        )
        assert not errors and prompts == [True]
        assert not transpile._timer.isActive() and not info._debounce.isActive()
        assert not transpile.run()
        info._start_channel_job()
        assert jobs == (info._job, transpile._job)
    finally:
        release.set()
        for job in jobs:
            if job is not None:
                job.wait(4000)


def test_failed_panel_placeholder_does_not_block_close(gui, monkeypatch, qtbot):
    host = gui.window.docking
    pid = "results.info"
    fallback = host._failed_panel(gui.ctx.panels.get(pid), RuntimeError("panel unavailable"))
    qtbot.addWidget(fallback)
    monkeypatch.setattr(host.docks[pid], "widget", lambda: fallback)
    assert gui.window.close()
