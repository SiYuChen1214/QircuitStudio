"""「IBM Quantum」面板：示範模式走完整流程、token 的處理、真機流程（用戶端用假的）、輪詢、英文介面。

不連網路、不碰真正的 Windows 認證管理員（用記憶體版的 keyring）。
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPushButton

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
    assert job.circuit == gui.ctx.document.model.snapshot()  # 存下當時送出的電路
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
