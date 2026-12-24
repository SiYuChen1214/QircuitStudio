"""匯出格式與取樣後端兩個擴充點的介面部分：匯出命令的存檔流程、實驗卡片的後端選單、
選了外掛後端時模擬一律在執行緒裡跑、雜訊不支援時的白話說明、英文介面。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog

from qcs.app.edits import AddOperation
from qcs.core.exporters import EXPORTERS
from qcs.core.sim.backends import DEFAULT_BACKEND, SAMPLING_BACKENDS
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]
QUIRK = "com.qcircuitstudio.example-quirk-export"
SAMPLER = "com.qcircuitstudio.example-basic-sampler"
BACKEND_ID = f"{SAMPLER}.basic"
COMMAND = "export.format.quirk-json"


@pytest.fixture
def plug(gui, paths):
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")
    host = gui.ctx.plugins
    host.discover()
    yield gui, host
    for plugin_id in (QUIRK, SAMPLER):  # 註冊表是整個行程共用的
        if host.is_enabled(plugin_id):
            host.disable(plugin_id)


def bell(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))


def card(gui):
    dock = gui.window.docking.docks["experiment.card"]
    dock.toggleView(True)
    return dock.widget()


# ── 匯出命令：存檔視窗、寫檔、錯誤說明 ───────────────────────────────────
def test_the_export_command_asks_for_a_file_and_writes_the_quirk_json(plug, tmp_path, monkeypatch):
    gui, host = plug
    host.enable(QUIRK)
    bell(gui)
    target = tmp_path / "bell.json"
    asked: dict = {}

    def fake_dialog(parent, title, start, filter_text):
        asked.update(title=title, start=start, filter=filter_text)
        return str(target), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(fake_dialog))
    messages: list = []
    gui.ctx.services["notify_status"] = lambda key, **kw: messages.append((key, kw))
    assert gui.ctx.run_command(COMMAND)
    assert json.loads(target.read_text(encoding="utf-8")) == {"cols": [["H", 1], ["•", "X"]]}
    assert asked["start"].endswith(".json") and "Quirk JSON" in asked["title"]
    assert "*.json" in asked["filter"]
    assert messages == [("status.exported", {"title": "Quirk JSON", "path": str(target)})]


def test_cancelling_the_dialog_writes_nothing(plug, tmp_path, monkeypatch) -> None:
    gui, host = plug
    host.enable(QUIRK)
    bell(gui)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a: ("", "")))
    assert gui.window.files.export_format("quirk-json") is None
    assert not list(tmp_path.glob("*.json"))


def test_an_unsupported_circuit_is_explained_before_the_file_dialog_opens(
    plug, monkeypatch
) -> None:
    gui, host = plug
    host.enable(QUIRK)
    gui.ctx.document.execute(AddOperation("rx", (0,), params=("0.3",)))
    opened: list = []
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *a: opened.append(a) or ("", ""))
    )
    errors: list = []
    monkeypatch.setattr(gui.ctx, "report_error", lambda where, exc: errors.append(str(exc)))
    assert gui.window.files.export_format("quirk-json") is None
    assert opened == [] and len(errors) == 1 and "rx" in errors[0]


def test_the_export_command_is_in_the_file_menu_and_disappears_with_the_plugin(plug) -> None:
    gui, host = plug
    host.enable(QUIRK)
    assert COMMAND in gui.ctx.commands
    host.disable(QUIRK)
    assert COMMAND not in gui.ctx.commands and "quirk-json" not in EXPORTERS


# ── 實驗卡片的後端選單 ───────────────────────────────────────────────────
def test_the_backend_menu_only_appears_when_a_plugin_adds_a_backend(plug, qtbot) -> None:
    gui, host = plug
    c = card(gui)
    builtin_count = len(SAMPLING_BACKENDS)
    assert c._form.isRowVisible(c.backend) == (builtin_count > 1)
    assert c.backend.count() == builtin_count
    host.enable(SAMPLER)
    QApplication.processEvents()
    assert c._form.isRowVisible(c.backend) and c.backend.count() == builtin_count + 1
    assert c.backend.findData(BACKEND_ID) >= 0
    c.backend.setCurrentIndex(c.backend.findData(BACKEND_ID))
    assert gui.ctx.settings.get("sim.backend") == BACKEND_ID
    c.backend.setCurrentIndex(c.backend.findData(DEFAULT_BACKEND))
    assert gui.ctx.settings.get("sim.backend") == DEFAULT_BACKEND


def test_disabling_the_plugin_hides_the_menu_but_keeps_the_setting(plug) -> None:
    gui, host = plug
    c = card(gui)
    builtin_count = len(SAMPLING_BACKENDS)
    host.enable(SAMPLER)
    gui.ctx.settings.set("sim.backend", BACKEND_ID)
    host.disable(SAMPLER)
    QApplication.processEvents()
    assert c.backend.count() == builtin_count and c.backend.findData(BACKEND_ID) == -1
    assert gui.ctx.settings.get("sim.backend") == BACKEND_ID  # 重新啟用後自動回來
    host.enable(SAMPLER)
    QApplication.processEvents()
    assert c.backend.currentData() == BACKEND_ID


# ── 執行：外掛後端一律在執行緒裡跑 ───────────────────────────────────────
def run_and_wait(gui, qtbot) -> None:
    before = gui.ctx.results.result
    assert gui.window.runner.run_experiment()
    qtbot.waitUntil(
        lambda: (
            gui.ctx.results.result is not before
            and not gui.ctx.results.running
            and not gui.window.runner.job.isRunning()  # 執行緒完全結束前，不接受再執行
        ),
        timeout=120000,
    )


def test_a_run_with_the_plugin_backend_gives_counts_and_records_the_backend(plug, qtbot) -> None:
    gui, host = plug
    host.enable(SAMPLER)
    bell(gui)
    gui.ctx.settings.set("sim.backend", BACKEND_ID)
    gui.ctx.settings.set("sim.noise_enabled", False)
    run_and_wait(gui, qtbot)
    result = gui.ctx.results.result
    assert result.backend == BACKEND_ID
    assert set(result.bases["Z"].ideal_counts) <= {"00", "11"}
    # 換回 Aer：結果和設定不一致了（過期），重跑後記錄的是 Aer
    gui.ctx.settings.set("sim.backend", DEFAULT_BACKEND)
    assert gui.ctx.result_state() == "stale"
    run_and_wait(gui, qtbot)
    assert gui.ctx.results.result.backend == DEFAULT_BACKEND


def test_a_plugin_backend_never_runs_in_the_worker_process_even_for_big_circuits(
    plug, qtbot
) -> None:
    """外掛的程式碼在工作行程裡沒有載入。位元數超過「改用獨立行程」的門檻也要留在執行緒。"""
    gui, host = plug
    host.enable(SAMPLER)
    bell(gui)
    gui.ctx.settings.set("sim.backend", BACKEND_ID)
    gui.ctx.settings.set("sim.noise_enabled", False)
    gui.ctx.settings.set("sim.process_over_qubits", 2)  # 2 個位元就算「大電路」
    gui.window.runner.worker = None
    run_and_wait(gui, qtbot)
    assert gui.window.runner.job.worker is None  # 沒有交給工作行程
    assert gui.ctx.results.result.backend == BACKEND_ID
    # 對照：Aer 同樣的條件會用工作行程
    gui.ctx.settings.set("sim.backend", DEFAULT_BACKEND)
    from qcs.gui.jobs.runner import SimJob
    from tests.gui.conftest import FakeWorker

    seen: list = []
    original = SimJob.__init__

    def spy(self, request, worker, checker):
        seen.append(worker)
        original(self, request, None, checker)  # 測試不真的開行程，只看有沒有被要求用

    SimJob.__init__ = spy
    try:
        gui.window.runner.worker = FakeWorker()  # 不為 None 就表示「想用行程」
        gui.window.runner.run_experiment()
        qtbot.waitUntil(lambda: not gui.ctx.results.running, timeout=120000)
    finally:
        SimJob.__init__ = original
        gui.window.runner.worker = None
    assert seen and seen[0] is not None


def test_noise_with_a_backend_that_does_not_support_it_is_explained_before_the_job_starts(
    plug, qtbot, monkeypatch
) -> None:
    gui, host = plug
    host.enable(SAMPLER)
    bell(gui)
    gui.ctx.settings.set("sim.backend", BACKEND_ID)
    gui.ctx.settings.set("sim.noise_enabled", True)
    shown: list = []
    monkeypatch.setattr(
        gui.window.runner, "_notify", lambda title, text: shown.append((title, text))
    )
    assert gui.window.runner.run_experiment() is False
    assert gui.window.runner.job is None  # 工作根本沒開始
    assert len(shown) == 1 and "不支援雜訊" in shown[0][1]
    assert shown[0][0] == "sim.backend.title"


# ── 英文介面 ─────────────────────────────────────────────────────────────
def test_the_example_plugins_have_no_chinese_in_the_english_interface(qapp, qtbot, paths) -> None:
    import re

    from tests.gui.test_english_ui import chinese_in

    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(
        json.dumps({"format_version": 1, "values": {"ui.language": "en"}}), encoding="utf-8"
    )
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")
    gui = make_gui(qapp, qtbot, paths)
    host = gui.ctx.plugins
    host.discover()
    try:
        for plugin_id in (QUIRK, SAMPLER, "com.qcircuitstudio.example-gate-panel"):
            host.enable(plugin_id)
        QApplication.processEvents()
        for dock in gui.window.docking.docks.values():
            dock.toggleView(True)
            dock.raise_()
            QApplication.processEvents()
        bad = []
        for panel_id, dock in gui.window.docking.docks.items():
            if dock.widget() is not None:
                bad += [f"[{panel_id}] {p}" for p in chinese_in(dock.widget())]
        assert bad == []
        cjk = re.compile(r"[　-〿一-鿿＀-￯]")
        assert not cjk.search(gui.ctx.command_title(gui.ctx.commands.get(COMMAND)))
        assert gui.ctx.backend_title(SAMPLING_BACKENDS.get(BACKEND_ID)).startswith("BasicSimulator")
    finally:
        for plugin_id in list(host.plugins):
            if host.is_enabled(plugin_id):
                host.disable(plugin_id)
