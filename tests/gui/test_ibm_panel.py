"""「IBM Quantum」面板：示範模式走完整流程、token 的處理、真機流程（用戶端用假的）、輪詢、英文介面。

不連網路、不碰真正的 Windows 認證管理員（用記憶體版的 keyring）。
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton
from shiboken6 import isValid

from qcs.app import secrets
from qcs.app.edits import AddOperation
from tests.app.test_ibm_plugin import SENTINEL, FakeKeyring

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = "com.qcircuitstudio.ibm-quantum"
PANEL_ID = f"{PLUGIN}.panel"


@pytest.fixture(autouse=True)
def clean_secrets():
    secrets.clear()
    yield
    secrets.clear()


@pytest.fixture
def ibm_gui(gui, paths, monkeypatch):
    """啟用 IBM Quantum 外掛的視窗；keyring 換成記憶體版。"""
    keyring = FakeKeyring()
    monkeypatch.setitem(sys.modules, "keyring", keyring)
    shutil.copytree(ROOT / "plugins" / "ibm_quantum", paths.builtin_plugins_dir / "ibm_quantum")
    host = gui.ctx.plugins
    host.discover()
    assert host.enable(PLUGIN).status == "enabled"
    yield gui, keyring
    host.disable(PLUGIN)


def panel_of(gui):
    dock = gui.window.docking.docks[PANEL_ID]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def wait_idle(panel, qtbot) -> None:
    qtbot.waitUntil(lambda: not panel.busy, timeout=60000)


def pick_backend(panel, name: str) -> None:
    panel.backend.setCurrentIndex(panel.backend.findData(name))


# ── 外掛的啟用與停用 ─────────────────────────────────────────────────────
def test_enabling_adds_the_panel_and_disabling_removes_it(gui, paths, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "keyring", FakeKeyring())
    shutil.copytree(ROOT / "plugins" / "ibm_quantum", paths.builtin_plugins_dir / "ibm_quantum")
    host = gui.ctx.plugins
    host.discover()
    assert PANEL_ID not in gui.window.docking.docks
    host.enable(PLUGIN)
    assert PANEL_ID in gui.window.docking.docks
    assert f"view.show_panel.{PANEL_ID}" in gui.ctx.commands
    host.disable(PLUGIN)
    QApplication.processEvents()
    assert PANEL_ID not in gui.window.docking.docks


# ── 示範模式：不需要帳號，走完整流程 ─────────────────────────────────────
def test_demo_mode_runs_the_whole_flow_and_compares_with_the_simulation(ibm_gui, qtbot) -> None:
    gui, _kr = ibm_gui
    bell(gui)
    gui.ctx.document.execute(AddOperation("rz", (0,), params=("2pi/3",)))
    panel = panel_of(gui)
    assert not panel.submit_button.isEnabled()  # 還沒選後端
    panel.demo.setChecked(True)
    assert panel.load_backends()
    wait_idle(panel, qtbot)
    assert panel.backend.findData("FakeManilaV2") >= 0
    pick_backend(panel, "FakeManilaV2")
    panel.shots.setValue(2000)
    assert panel.submit_button.isEnabled() and panel.submit()
    wait_idle(panel, qtbot)
    (job,) = panel.store.jobs
    assert job.status == "DONE" and job.demo and sum(job.counts.values()) == 2000
    submitted = (
        gui.ctx.document.model.snapshot()
    )  # 存下當時送出的電路，角度是 v1.0.3 也讀得懂的寫法
    submitted["operations"][2]["params"] = ["2*pi/3"]
    assert job.circuit == submitted
    assert panel.table.rowCount() == 1 and "demo" in panel.table.item(0, 1).text()
    assert panel.table.item(0, 3).text() == panel._t("status.DONE")
    # 選到這個工作：背景算理想模擬，畫並排的直方圖
    panel.table.selectRow(0)
    qtbot.waitUntil(lambda: panel.figure.canvas is not None and not panel.busy, timeout=60000)
    assert "TVD" in panel.result_note.text()


def test_the_comparison_uses_the_submitted_circuit_not_the_current_one(ibm_gui, qtbot) -> None:
    gui, _kr = ibm_gui
    bell(gui)
    panel = panel_of(gui)
    panel.demo.setChecked(True)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "FakeManilaV2")
    panel.submit()
    wait_idle(panel, qtbot)
    gui.ctx.document.execute(AddOperation("x", (0,)))  # 送出後又改了電路
    panel.table.selectRow(0)
    qtbot.waitUntil(lambda: panel.figure.canvas is not None and not panel.busy, timeout=60000)
    job = panel.selected_job()
    assert len(job.circuit["operations"]) == 2  # 比較用的是送出當時的 Bell（2 個閘）
    assert len(gui.ctx.document.model.operations) == 3  # 編輯器裡現在多了一個 X
    assert panel.figure.canvas is not None and "TVD" in panel.result_note.text()


def test_the_noise_option_adds_the_matching_fake_backend_simulation(ibm_gui, qtbot) -> None:
    gui, _kr = ibm_gui
    bell(gui)
    panel = panel_of(gui)
    panel.demo.setChecked(True)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "FakeManilaV2")
    panel.submit()
    wait_idle(panel, qtbot)
    panel.table.selectRow(0)
    qtbot.waitUntil(lambda: not panel.busy, timeout=60000)
    panel.show_noise.setChecked(True)
    qtbot.waitUntil(lambda: "TVD" in panel.result_note.text() and not panel.busy, timeout=90000)
    assert panel.result_note.text().count("TVD") == 2  # 對理想、對雜訊模擬各一個


def test_a_dynamic_circuit_is_refused_with_a_plain_note(ibm_gui, qtbot) -> None:
    gui, _kr = ibm_gui
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("measure", (0,), clbits=(0,)))
    gui.ctx.document.execute(AddOperation("x", (1,), condition=(0, 1)))
    panel = panel_of(gui)
    panel.demo.setChecked(True)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "FakeManilaV2")
    assert panel.submit() is False and "條件" in panel.note.text() and not panel.store.jobs


# ── token 的處理 ─────────────────────────────────────────────────────────
def test_saving_the_token_clears_the_box_and_never_shows_it(ibm_gui) -> None:
    gui, keyring = ibm_gui
    panel = panel_of(gui)
    assert (
        not panel.clear_token.isEnabled() and panel.token.echoMode() == QLineEdit.EchoMode.Password
    )
    panel.token.setText(SENTINEL)
    assert panel.save_token_now()
    assert panel.token.text() == ""  # 輸入框清空
    assert list(keyring.data.values()) == [SENTINEL]  # 只在（假的）認證管理員裡
    assert panel.clear_token.isEnabled() and "已儲存" in panel.token_status.text()
    texts = [
        w.text() for kind in (QLabel, QPushButton, QLineEdit) for w in panel.findChildren(kind)
    ]
    assert not any(SENTINEL in t for t in texts)  # 畫面上哪裡都沒有 token
    panel.clear_token_now()
    assert not keyring.data and not panel.clear_token.isEnabled()


def test_an_empty_token_is_refused(ibm_gui) -> None:
    gui, keyring = ibm_gui
    panel = panel_of(gui)
    panel.token.setText("   ")
    assert panel.save_token_now() is False and not keyring.data


def test_the_real_mode_needs_a_saved_token_before_loading_backends(ibm_gui) -> None:
    gui, _kr = ibm_gui
    panel = panel_of(gui)
    assert not panel.load_button.isEnabled()  # 沒有 token、也不是示範模式
    panel.token.setText(SENTINEL)
    panel.save_token_now()
    assert panel.load_button.isEnabled()


def test_demo_mode_disables_the_token_controls(ibm_gui) -> None:
    gui, _kr = ibm_gui
    panel = panel_of(gui)
    panel.demo.setChecked(True)
    assert not panel.token.isEnabled() and not panel.save_token.isEnabled()
    assert panel.load_button.isEnabled()


# ── 真機流程（用戶端用假的）──────────────────────────────────────────────
class ScriptedClient:
    """狀態依序變：排隊 → 執行中 → 完成；記錄呼叫。"""

    demo = False

    def __init__(self, calls: list) -> None:
        self.calls = calls
        self.states = ["RUNNING", "DONE"]  # 送出時是排隊中；之後每次查詢依序變化

    def list_backends(self):
        from ibm_quantum.client import BackendInfo

        return [BackendInfo("ibm_busy", 127, 50), BackendInfo("ibm_calm", 156, 2)]

    def submit(self, circuit, backend, shots, level):
        from ibm_quantum.client import Submission

        self.calls.append(("submit", backend, shots, level, circuit.num_clbits))
        return Submission("job-real-0001", backend, level, 12, 3)

    def status(self, job_id):
        from ibm_quantum.client import JobState

        self.calls.append(("status", job_id))
        return JobState(self.states.pop(0) if len(self.states) > 1 else self.states[0])

    def counts(self, job_id):
        self.calls.append(("counts", job_id))
        return {"00": 480, "11": 470, "01": 30, "10": 20}

    def cancel(self, job_id):
        self.calls.append(("cancel", job_id))


@pytest.fixture
def real_mode(ibm_gui, monkeypatch):
    gui, keyring = ibm_gui
    sys.path.insert(0, str(ROOT / "plugins"))  # 讓假用戶端 import 到外掛的資料類別
    panel = panel_of(gui)
    calls: list = []
    client = ScriptedClient(calls)  # 同一個物件：狀態才會一次一次往下走
    panel.client_factory = lambda token, instance, demo: client
    keyring.data[("QircuitStudio-IBMQuantum", "api-token")] = SENTINEL
    panel._sync()
    yield gui, panel, calls
    sys.path.remove(str(ROOT / "plugins"))
    for name in [n for n in sys.modules if n == "ibm_quantum" or n.startswith("ibm_quantum.")]:
        sys.modules.pop(name)


def test_real_flow_load_submit_poll_and_retrieve(real_mode, qtbot, monkeypatch) -> None:
    gui, panel, calls = real_mode
    bell(gui)
    panel.load_backends()
    wait_idle(panel, qtbot)
    assert panel.backend.itemData(0) == "ibm_busy"  # 用戶端給的順序（真機的用戶端已依排隊數排好）
    assert "ibm_calm" in panel.backend.itemText(1) and "156" in panel.backend.itemText(1)
    pick_backend(panel, "ibm_calm")
    asked: list[str] = []
    monkeypatch.setattr(panel, "confirm_submit", lambda: (asked.append("asked"), True)[1])
    panel.shots.setValue(1500)
    panel.level.setValue(2)
    assert panel.submit()
    wait_idle(panel, qtbot)
    assert asked == ["asked"]  # 真機：送出前要先確認（Open Plan 的額度與排隊）
    assert calls[0] == ("submit", "ibm_calm", 1500, 2, 2)
    (job,) = panel.store.jobs
    assert job.status == "QUEUED" and not job.demo and job.level == 2 and job.counts is None
    # 更新：排隊 → 執行中 → 完成（完成時取回計數並存起來）
    panel.refresh()
    wait_idle(panel, qtbot)
    assert panel.store.get("job-real-0001").status == "RUNNING"
    panel.refresh()
    wait_idle(panel, qtbot)
    done = panel.store.get("job-real-0001")
    assert done.status == "DONE" and sum(done.counts.values()) == 1000
    assert ("counts", "job-real-0001") in calls
    # 完成了就不再問狀態
    n = len(calls)
    assert panel.refresh() is False and len(calls) == n


def test_declining_the_confirmation_submits_nothing(real_mode, qtbot, monkeypatch) -> None:
    gui, panel, calls = real_mode
    bell(gui)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "ibm_calm")
    monkeypatch.setattr(panel, "confirm_submit", lambda: False)
    assert panel.submit() is False and not panel.store.jobs
    assert not any(c[0] == "submit" for c in calls)


def test_cancel_goes_to_the_service_and_a_cancelled_job_is_final(
    real_mode, qtbot, monkeypatch
) -> None:
    gui, panel, calls = real_mode
    bell(gui)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "ibm_calm")
    monkeypatch.setattr(panel, "confirm_submit", lambda: True)
    panel.submit()
    wait_idle(panel, qtbot)
    panel.table.selectRow(0)
    assert panel.cancel_button.isEnabled()
    panel.client_factory = lambda token, instance, demo: _CancellingClient(calls)
    assert panel.cancel_selected()
    wait_idle(panel, qtbot)
    qtbot.waitUntil(lambda: panel.store.jobs[0].status == "CANCELLED", timeout=30000)
    assert ("cancel", "job-real-0001") in calls and not panel.cancel_button.isEnabled()


class _CancellingClient(ScriptedClient):
    def status(self, job_id):
        from ibm_quantum.client import JobState

        return JobState("CANCELLED")


def test_polling_runs_only_while_visible_and_only_for_waiting_real_jobs(
    real_mode, qtbot, monkeypatch
) -> None:
    gui, panel, _calls = real_mode
    bell(gui)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "ibm_calm")
    monkeypatch.setattr(panel, "confirm_submit", lambda: True)
    panel.submit()
    wait_idle(panel, qtbot)
    assert panel._timer.isActive() and panel._poll_ms == 30_000  # 有排隊中的真機工作：30 秒後輪詢
    panel.hide()
    QApplication.processEvents()
    assert not panel._timer.isActive()  # 看不到的時候不輪詢
    panel.show()
    QApplication.processEvents()
    assert panel._timer.isActive()
    panel._poll_ms = 30_000
    panel._schedule_poll(reset=False)  # 沒有變化：間隔加倍
    assert panel._poll_ms == 60_000
    for _ in range(10):
        panel._schedule_poll(reset=False)
    assert panel._poll_ms == 300_000  # 最多 5 分鐘


def test_demo_jobs_are_never_polled(ibm_gui, qtbot) -> None:
    gui, _kr = ibm_gui
    bell(gui)
    panel = panel_of(gui)
    panel.demo.setChecked(True)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "FakeManilaV2")
    panel.submit()
    wait_idle(panel, qtbot)
    assert not panel._timer.isActive()


def test_the_job_history_survives_a_restart(ibm_gui, qtbot, paths) -> None:
    gui, _kr = ibm_gui
    bell(gui)
    panel = panel_of(gui)
    panel.demo.setChecked(True)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "FakeManilaV2")
    panel.submit()
    wait_idle(panel, qtbot)
    data = json.loads((paths.data / "ibm_jobs.json").read_text(encoding="utf-8"))
    assert len(data["jobs"]) == 1 and data["format_version"] == 1
    assert SENTINEL not in json.dumps(data)


def test_the_panel_has_no_chinese_in_the_english_interface(qapp, qtbot, paths, monkeypatch) -> None:
    import re

    from tests.gui.conftest import make_gui
    from tests.gui.test_english_ui import chinese_in

    monkeypatch.setitem(sys.modules, "keyring", FakeKeyring())
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"ui.language": "en"}}), encoding="utf-8"
    )
    shutil.copytree(ROOT / "plugins" / "ibm_quantum", paths.builtin_plugins_dir / "ibm_quantum")
    gui = make_gui(qapp, qtbot, paths)
    host = gui.ctx.plugins
    host.discover()
    try:
        assert host.enable(PLUGIN).status == "enabled"
        panel = panel_of(gui)
        panel.demo.setChecked(True)
        panel.load_backends()
        wait_idle(panel, qtbot)
        assert chinese_in(panel) == []
        # 錯誤訊息（不在介面字串表裡）也是英文
        bell(gui)
        gui.ctx.document.execute(AddOperation("measure", (0,), clbits=(0,)))
        gui.ctx.document.execute(AddOperation("x", (1,), condition=(0, 1)))
        pick_backend(panel, "FakeManilaV2")
        panel.submit()
        assert (
            not re.search(r"[\u4e00-\u9fff]", panel.note.text())
            and "conditions" in panel.note.text()
        )
        assert not re.search(r"[\u4e00-\u9fff]", panel.token_status.text())
    finally:
        host.disable(PLUGIN)


# ── 錯誤與狀態訊息：要看得到（使用者回報：載入後端失敗時看不到原因）──────────
class _FailingClient(ScriptedClient):
    def __init__(self, calls, error: Exception | None = None, backends=None, delay: float = 0.0):
        super().__init__(calls)
        self.error, self.backends, self.delay = error, backends, delay

    def list_backends(self):
        import time as _time

        _time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return self.backends if self.backends is not None else []


def _use(panel, client):
    panel.client_factory = lambda token, instance, demo: client


def test_the_message_line_is_the_first_thing_in_the_panel(real_mode) -> None:
    from PySide6.QtWidgets import QScrollArea

    _gui, panel, _calls = real_mode
    body = panel.findChildren(QScrollArea)[0].widget()
    assert body.layout().itemAt(0).widget() is panel.note  # 最上面，不會被捲出畫面


def test_a_load_failure_is_shown_prominently_and_logged(real_mode, qtbot, caplog) -> None:
    import logging

    from ibm_quantum.client import IBMError

    _gui, panel, calls = real_mode
    _use(panel, _FailingClient(calls, IBMError("Could not get the backend list: 403 forbidden")))
    with caplog.at_level(logging.WARNING):
        panel.load_backends()
        wait_idle(panel, qtbot)
    assert "403 forbidden" in panel.note.text()
    assert panel.note.property("qcsRole") == "warning"  # 醒目的樣式
    assert any("403 forbidden" in r.getMessage() for r in caplog.records)  # 也寫進日誌


def test_a_failure_never_shows_the_token_in_the_message_or_the_log(
    real_mode, qtbot, caplog
) -> None:
    import logging

    from ibm_quantum.client import IBMError

    _gui, panel, calls = real_mode
    secrets.register(SENTINEL)
    _use(panel, _FailingClient(calls, RuntimeError(f"401 for token {SENTINEL}")))
    with caplog.at_level(logging.WARNING):
        panel.load_backends()
        wait_idle(panel, qtbot)
    assert SENTINEL not in panel.note.text() and "RuntimeError" in panel.note.text()
    assert all(SENTINEL not in r.getMessage() for r in caplog.records)
    _ = IBMError


def test_success_clears_the_warning_style(real_mode, qtbot) -> None:
    from ibm_quantum.client import BackendInfo, IBMError

    _gui, panel, calls = real_mode
    _use(panel, _FailingClient(calls, IBMError("boom")))
    panel.load_backends()
    wait_idle(panel, qtbot)
    assert panel.note.property("qcsRole") == "warning"
    _use(panel, _FailingClient(calls, backends=[BackendInfo("ibm_calm", 156, 2)]))
    panel.load_backends()
    wait_idle(panel, qtbot)
    assert panel.note.property("qcsRole") == "muted" and panel.backend.count() == 1


def test_an_empty_backend_list_explains_the_likely_causes(real_mode, qtbot) -> None:
    _gui, panel, calls = real_mode
    _use(panel, _FailingClient(calls, backends=[]))
    panel.load_backends()
    wait_idle(panel, qtbot)
    assert panel.backend.count() == 0
    assert "CRN" in panel.note.text() and "Open Plan" in panel.note.text()


def test_the_empty_backend_menu_says_what_to_do(real_mode) -> None:
    _gui, panel, _calls = real_mode
    assert "載入後端清單" in panel.backend.placeholderText()


def test_a_slow_connection_is_reported_while_waiting(real_mode, qtbot, monkeypatch) -> None:
    from ibm_quantum.client import BackendInfo

    _gui, panel, calls = real_mode
    module = sys.modules[type(panel).__module__]
    monkeypatch.setattr(module, "SLOW_MS", 150)
    _use(panel, _FailingClient(calls, backends=[BackendInfo("ibm_calm", 156, 2)], delay=0.8))
    panel.load_backends()
    qtbot.waitUntil(lambda: "45" in panel.note.text(), timeout=5000)  # 「超過 45 秒」的提醒
    wait_idle(panel, qtbot)
    assert not panel._slow.isActive()


def test_saving_shows_the_length_and_warns_when_it_does_not_look_like_an_api_key(ibm_gui) -> None:
    gui, _keyring = ibm_gui
    panel = panel_of(gui)
    odd = SENTINEL + "-x"  # 46 個字元，不是 44
    panel.token.setText(odd)
    assert panel.save_token_now()
    assert "46" in panel.note.text() and "44" in panel.note.text()
    assert panel.note.property("qcsRole") == "warning"  # 形狀不對：用警告樣式
    assert "46" in panel.token_status.text()  # 狀態列也顯示長度
    assert odd not in panel.note.text() + panel.token_status.text()
    good = "k" * 22 + "-_" + "Z" * 20
    panel.token.setText(f'"{good}"')
    assert panel.save_token_now()
    assert "44" in panel.note.text() and panel.note.property("qcsRole") == "muted"  # 正常：一般樣式
    assert good not in panel.note.text() + panel.token_status.text()


def test_the_real_device_confirmation_is_a_hold_and_keeps_the_qpu_warning(
    real_mode, monkeypatch
) -> None:
    """真機送出會用掉 QPU 時間：要按住才送出；Open Plan 的說明一直在畫面上；示範模式不問。"""
    from qcs.gui.widgets import hold_confirm

    _gui, panel, _calls = real_mode
    seen: list[tuple[str, str]] = []

    def fake(dialog):
        seen.append((dialog.body.text(), dialog.hold.text()))
        return True

    monkeypatch.setattr(hold_confirm, "_run_dialog", fake)
    assert panel.confirm_submit() is True
    assert len(seen) == 1
    body, action = seen[0]
    assert "QPU" in body and "Open Plan" in body
    assert "按住" in action
    panel.demo.setChecked(True)
    seen.clear()
    assert panel.confirm_submit() is True and seen == []  # 示範模式不需要確認


# ── 排隊中的工作：網路不穩、某一筆失效時也要能繼續更新 ─────────────────────
def _queue_job(gui, panel, qtbot, monkeypatch) -> None:
    bell(gui)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "ibm_calm")
    monkeypatch.setattr(panel, "confirm_submit", lambda: True)
    panel.submit()
    wait_idle(panel, qtbot)


def test_polling_goes_on_after_a_failed_update(real_mode, qtbot, monkeypatch) -> None:
    """真機排隊可能要幾小時，途中網路斷一下很正常：下次還要再問，不能從此不更新。"""
    from ibm_quantum.client import IBMError

    gui, panel, calls = real_mode
    _queue_job(gui, panel, qtbot, monkeypatch)
    client = ScriptedClient(calls)

    def offline(_job_id):
        raise IBMError("network is down")

    client.status = offline
    _use(panel, client)
    panel._timer.stop()  # 時間到了，計時器（單次）已經停下
    panel._poll()
    wait_idle(panel, qtbot)
    assert "network is down" in panel.note.text()
    assert panel._timer.isActive()


def test_polling_goes_on_when_the_panel_was_busy(real_mode, qtbot, monkeypatch) -> None:
    gui, panel, _calls = real_mode
    _queue_job(gui, panel, qtbot, monkeypatch)
    panel._timer.stop()
    panel._busy = 1  # 時間到的時候剛好在載入後端清單
    panel._poll()
    panel._busy = 0
    assert panel._timer.isActive()


def test_one_lost_job_does_not_block_the_others(real_mode, qtbot) -> None:
    """換了帳號、或伺服器上已經沒有的工作：問不到它，其他工作仍要更新。"""
    from ibm_quantum.client import JobState
    from ibm_quantum.store import JobRecord

    _gui, panel, calls = real_mode
    module = sys.modules[type(panel).__module__]  # 錯誤的類別要用外掛自己載入的那一份
    for job_id in ("lost", "good"):
        panel.store.add(JobRecord(job_id, "ibm_calm", 1000, 1, 0.0))
    client = ScriptedClient(calls)

    def status(job_id):
        if job_id == "lost":
            raise module.IBMError("job not found")
        return JobState("DONE")

    client.status = status
    _use(panel, client)
    panel.refresh()
    wait_idle(panel, qtbot)
    assert panel.store.get("good").status == "DONE" and panel.store.get("good").counts
    assert panel.store.get("lost").status == "QUEUED"
    assert "job not found" in panel.note.text()  # 還是要說出哪裡有問題


def test_a_damaged_job_history_is_explained(gui, paths, monkeypatch) -> None:
    """紀錄檔壞了會改名備份、從空白開始：要告訴使用者，不然看起來像紀錄自己不見了。"""
    monkeypatch.setitem(sys.modules, "keyring", FakeKeyring())
    (paths.data / "ibm_jobs.json").write_text("{壞掉了", encoding="utf-8")
    shutil.copytree(ROOT / "plugins" / "ibm_quantum", paths.builtin_plugins_dir / "ibm_quantum")
    gui.ctx.plugins.discover()
    assert gui.ctx.plugins.enable(PLUGIN).status == "enabled"
    panel = panel_of(gui)
    assert "ibm_jobs.broken-" in panel.note.text()
    assert panel.note.property("qcsRole") == "warning"
    gui.ctx.plugins.disable(PLUGIN)


def test_backends_of_the_other_mode_are_not_listed(real_mode, qtbot) -> None:
    """載入到一半切到示範模式：真機的清單晚到了也不能放進來。"""
    from ibm_quantum.client import BackendInfo

    _gui, panel, calls = real_mode
    _use(panel, _FailingClient(calls, backends=[BackendInfo("ibm_calm", 156, 2)], delay=0.3))
    panel.load_backends()
    panel.demo.setChecked(True)
    wait_idle(panel, qtbot)
    assert panel.backend.count() == 0


def test_a_job_without_a_result_does_not_show_the_chart_of_another_job(real_mode, qtbot) -> None:
    from ibm_quantum.store import JobRecord

    gui, panel, _calls = real_mode
    bell(gui)
    snapshot = gui.ctx.document.model.snapshot()
    done = JobRecord("done", "ibm_calm", 100, 1, 0.0, "DONE", circuit=snapshot)
    done.counts = {"00": 50, "11": 50}
    panel.store.add(done)
    panel.store.add(JobRecord("waiting", "ibm_calm", 100, 1, 1.0, circuit=snapshot))
    panel._fill_table(select="done")
    qtbot.waitUntil(lambda: panel.figure.figure is not None and not panel.busy, timeout=60000)
    assert panel.figure.isVisible()
    panel._fill_table(select="waiting")
    assert not panel.figure.isVisible()
    panel._fill_table(select="done")  # 選回來：圖還在
    qtbot.waitUntil(panel.figure.isVisible, timeout=60000)


def test_turning_the_plugin_off_while_it_is_loading_is_quiet(ibm_gui, qtbot) -> None:
    """載入到一半停用外掛：面板已經沒有了，晚到的結果直接丟掉，不能跳出錯誤視窗。"""
    gui, _keyring = ibm_gui
    panel = panel_of(gui)
    module = sys.modules[type(panel).__module__]
    _use(panel, _FailingClient([], backends=[], delay=0.4))
    panel.load_backends()
    gui.ctx.plugins.disable(PLUGIN)
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not isValid(panel)
    qtbot.waitUntil(lambda: not module._TASKS, timeout=10000)  # 沒接住的例外由 pytest-qt 回報


def test_updating_the_status_does_not_redraw_the_same_comparison(real_mode, qtbot) -> None:
    """每次輪詢都重算、重畫同一張圖的話，圖會一直閃。"""
    from ibm_quantum.store import JobRecord

    gui, panel, _calls = real_mode
    bell(gui)
    done = JobRecord("done", "ibm_calm", 100, 1, 0.0, "DONE")
    done.circuit = gui.ctx.document.model.snapshot()
    done.counts = {"00": 50, "11": 50}
    panel.store.add(done)
    panel.store.add(JobRecord("waiting", "ibm_calm", 100, 1, 1.0))
    panel._fill_table(select="done")
    qtbot.waitUntil(lambda: panel.figure.figure is not None and not panel.busy, timeout=60000)
    figure = panel.figure.figure
    assert panel.refresh()
    wait_idle(panel, qtbot)
    assert panel.store.get("waiting").status == "RUNNING"
    assert panel.figure.figure is figure
    gui.theme.changed.emit(gui.theme.tokens)  # 換主題：顏色變了，這時才要重畫
    assert panel.figure.figure is not figure


def test_a_circuit_too_big_to_simulate_still_shows_the_hardware_result(
    real_mode, qtbot, monkeypatch
) -> None:
    """真機可以跑 30 個位元，這台電腦的記憶體不一定夠算理想模擬：只顯示真機的結果，不要硬算。"""
    from ibm_quantum.store import JobRecord

    _gui, panel, _calls = real_mode
    module = sys.modules[type(panel).__module__]
    ran: list[str] = []
    monkeypatch.setattr(module.compare, "available_memory", lambda: 1024)
    monkeypatch.setattr(module.compare, "run_simulation", lambda *_a: ran.append("simulated"))
    big = JobRecord("big", "ibm_calm", 100, 1, 0.0, "DONE")
    big.circuit = {"num_qubits": 30, "operations": [], "next_id": 1, "variables": {}}
    big.counts = {"0" * 30: 100}
    panel.store.add(big)
    panel.show_noise.setChecked(True)
    panel._fill_table(select="big")
    qtbot.waitUntil(panel.figure.isVisible, timeout=60000)
    assert ran == [] and "30" in panel.result_note.text()


# ── 切換工作、位元數、刪除、示範模式（#120） ─────────────────────────────
def _demo_submit(panel, qtbot) -> None:
    before = len(panel.store.jobs)
    assert panel.submit()
    qtbot.waitUntil(lambda: len(panel.store.jobs) == before + 1 and not panel.busy, timeout=60000)


def test_a_new_job_replaces_the_chart_of_the_previous_one(ibm_gui, qtbot) -> None:
    gui, _kr = ibm_gui
    bell(gui)
    panel = panel_of(gui)
    panel.demo.setChecked(True)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "FakeManilaV2")
    panel.shots.setValue(100)
    _demo_submit(panel, qtbot)
    qtbot.waitUntil(lambda: panel._drawn is not None and not panel.busy, timeout=60000)
    panel.shots.setValue(200)
    _demo_submit(panel, qtbot)  # 新工作插在同一列：選取沒有「改變」
    newest = panel.store.jobs[-1].job_id
    qtbot.waitUntil(lambda: panel._drawn[0].job_id == newest and not panel.busy, timeout=60000)


def test_too_many_qubits_for_the_backend_is_explained(real_mode, qtbot, monkeypatch) -> None:
    from ibm_quantum.client import BackendInfo

    gui, panel, calls = real_mode
    monkeypatch.setattr(
        panel.client_factory(None, "", False),
        "list_backends",
        lambda: [BackendInfo("ibm_small", 1, 0)],
    )
    bell(gui)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "ibm_small")
    assert panel.submit() is False
    assert "2 個" in panel.note.text() and "1 個" in panel.note.text()
    assert not [c for c in calls if c[0] == "submit"]


@pytest.mark.parametrize("confirmed", [False, True])
def test_deleting_a_record_asks_first(ibm_gui, qtbot, monkeypatch, confirmed) -> None:
    from qcs.gui.widgets import hold_confirm

    gui, _kr = ibm_gui
    bell(gui)
    panel = panel_of(gui)
    panel.demo.setChecked(True)
    panel.load_backends()
    wait_idle(panel, qtbot)
    pick_backend(panel, "FakeManilaV2")
    _demo_submit(panel, qtbot)
    wait_idle(panel, qtbot)
    monkeypatch.setattr(hold_confirm, "_run_dialog", lambda _d: confirmed)
    panel.remove_selected()
    assert len(panel.store.jobs) == (0 if confirmed else 1)
    wait_idle(panel, qtbot)


def test_demo_mode_is_remembered(ibm_gui, qtbot) -> None:
    gui, _kr = ibm_gui
    panel = panel_of(gui)
    panel.demo.setChecked(True)
    fresh = type(panel)(gui.ctx, panel.store)  # 重開程式時面板重新建立
    assert fresh.demo.isChecked() and gui.ctx.settings.get(f"{PLUGIN}.demo") is True
    fresh.deleteLater()
