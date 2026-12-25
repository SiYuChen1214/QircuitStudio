"""自動儲存的介面層：計時、設定、清除的時機、關閉視窗、啟動時問要不要復原。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from qcs.app.edits import AddOperation
from qcs.app.project import new_project, save_project_to
from qcs.gui.autosave import DISCARD, RESTORE, AutosaveController


@pytest.fixture
def autosave(ctx, qtbot) -> AutosaveController:
    """計時、設定與檔案測試只需要真實的 Qt 計時器及暫存的設定目錄。"""
    window = QWidget()
    qtbot.addWidget(window)
    return AutosaveController(window, ctx)


def recovery_file(g):
    return g.ctx.paths.recovery_dir / "autosave.json"


def gates(g) -> list[str]:
    return [op.gate for op in g.ctx.document.model.operations]


def test_defaults_are_on_and_thirty_seconds(ctx) -> None:
    assert ctx.settings.get("files.autosave") is True
    assert ctx.settings.get("files.autosave_interval") == 30


def test_first_edit_starts_the_timer_and_flush_writes(autosave) -> None:
    assert not autosave._timer.isActive()  # 沒有變更：什麼都不做
    autosave.ctx.document.execute(AddOperation("h", (0,)))
    assert autosave._timer.isActive() and autosave._timer.interval() == 30_000
    assert not autosave.store.path.exists()  # 還沒到時間
    autosave.flush()
    assert autosave.store.path.exists()
    data = json.loads(autosave.store.path.read_text(encoding="utf-8"))
    assert data["project"]["circuit"]["operations"][0]["gate"] == "h"


@pytest.mark.parametrize("enabled", [True, False])
def test_f5_checkpoints_unsaved_changes_before_the_job_starts(
    gui, tmp_path, monkeypatch, enabled
) -> None:
    from qcs.gui.jobs.runner import SimJob

    ctx = gui.ctx
    auto = gui.window.autosave
    ctx.settings.set("files.autosave", enabled)
    ctx.settings.set("files.autosave_interval", 600)
    ctx.document.execute(AddOperation("h", (0,)))
    original = save_project_to(ctx, tmp_path / "原始電路.qcs")
    saved = original.read_bytes()
    ctx.document.execute(AddOperation("cx", (0, 1)))
    assert not auto.store.exists()
    captured = []
    monkeypatch.setattr(SimJob, "start", lambda _job: captured.append(auto.store.read()))
    try:
        assert ctx.run_command("sim.run")
        assert len(captured) == 1
        if enabled:
            info = captured[0]
            assert info is not None and info.num_gates == 2 and info.project_path == original
            assert info.project.model.snapshot() == ctx.document.model.snapshot()
        else:
            assert captured == [None] and not auto.store.exists()
        assert ctx.document.dirty and original.read_bytes() == saved
    finally:
        ctx.results.set_running(False)


def test_changed_experiment_is_recovered_even_without_another_gate_edit(autosave) -> None:
    ctx = autosave.ctx
    ctx.document.execute(AddOperation("h", (0,)))
    autosave._timer.stop()
    autosave.flush()
    ctx.settings.set("sim.shots", 321)
    assert autosave._timer.isActive()
    autosave.flush()
    assert autosave.store.read().project.experiment.shots == 321


def test_enabling_autosave_after_an_edit_schedules_the_existing_changes(autosave) -> None:
    ctx = autosave.ctx
    ctx.settings.set("files.autosave", False)
    ctx.document.execute(AddOperation("h", (0,)))
    assert not autosave._timer.isActive()
    ctx.settings.set("files.autosave", True)
    assert autosave._timer.isActive()
    ctx.settings.set("files.autosave_interval", 90)
    assert autosave._timer.interval() == 90_000
    ctx.settings.set("files.autosave", False)
    assert not autosave._timer.isActive()


def test_an_unchanged_revision_is_not_written_twice(autosave, monkeypatch) -> None:
    revisions = []
    write = autosave.store.write

    def record(ctx):
        revisions.append(ctx.document.version_key)
        write(ctx)

    monkeypatch.setattr(autosave.store, "write", record)
    doc = autosave.ctx.document
    doc.execute(AddOperation("h", (0,)))
    first = doc.version_key
    autosave.flush()
    autosave.flush()
    assert revisions == [first]
    doc.execute(AddOperation("x", (1,)))
    autosave.flush()
    assert revisions == [first, doc.version_key] and autosave.store.read().num_gates == 2


def test_interval_follows_the_setting(autosave) -> None:
    autosave.ctx.settings.set("files.autosave_interval", 7)
    autosave.ctx.document.execute(AddOperation("h", (0,)))
    assert autosave._timer.interval() == 7_000


def test_disabled_autosave_never_writes(autosave) -> None:
    autosave.ctx.settings.set("files.autosave", False)
    autosave.ctx.document.execute(AddOperation("h", (0,)))
    assert not autosave._timer.isActive()
    autosave.flush()
    assert not autosave.store.path.exists()


def test_saving_clears_the_recovery_file(autosave, tmp_path) -> None:
    autosave.ctx.document.execute(AddOperation("h", (0,)))
    autosave.flush()
    assert autosave.store.path.exists()
    save_project_to(autosave.ctx, tmp_path / "a.qcs")
    assert not autosave.store.path.exists()
    assert not autosave._timer.isActive()


def test_undo_keeps_the_file_because_the_document_still_counts_as_modified(gui) -> None:
    """「有未存變更」看的是版本號：復原（Undo）也會讓版本號加一，視窗標題照樣顯示 *。
    自動儲存跟著這個行為走，才不會標題說「還沒存」、復原檔卻已經被刪掉。"""
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.window.autosave.flush()
    gui.ctx.document.undo()
    assert gui.ctx.document.dirty and "*" in gui.window.windowTitle()
    assert recovery_file(gui).exists()
    gui.window.autosave.flush()  # 內容變了（回到空電路），復原檔也要跟著更新
    info = gui.window.autosave.store.read()
    assert info is not None and info.num_gates == 0


def test_new_project_clears_it(autosave) -> None:
    autosave.ctx.document.execute(AddOperation("h", (0,)))
    autosave.flush()
    new_project(autosave.ctx)
    assert not autosave.store.path.exists()


def test_a_failing_write_does_not_interrupt_the_user(autosave, monkeypatch) -> None:
    def boom(_ctx) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(autosave.store, "write", boom)
    autosave.ctx.document.execute(AddOperation("h", (0,)))
    autosave.flush()  # 不能丟例外
    assert autosave._written_revision is None  # 沒寫成：下次還會再試


def test_closing_with_discard_removes_it_but_cancel_keeps_it(gui) -> None:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.window.autosave.flush()
    gui.window.files.prompt_unsaved = lambda: "cancel"
    gui.window.close()
    assert recovery_file(gui).exists()  # 取消：還在編輯，復原檔要留著
    gui.window.files.prompt_unsaved = lambda: "discard"
    gui.window.close()
    assert not recovery_file(gui).exists()  # 選「不儲存」＝正常結束


# ── 啟動時的復原 ──────────────────────────────────────
def make_pending(gui) -> AutosaveController:
    gui.ctx.document.execute(AddOperation("h", (0,)))
    gui.ctx.document.execute(AddOperation("cx", (0, 1)))
    gui.ctx.settings.set("sim.shots", 321)
    gui.window.autosave.flush()
    saved = recovery_file(gui).read_bytes()
    new_project(gui.ctx)  # 乾淨的新電路
    gui.ctx.settings.set("sim.shots", 4096)
    recovery_file(gui).parent.mkdir(parents=True, exist_ok=True)
    recovery_file(gui).write_bytes(saved)  # 上次沒正常結束留下來的
    # 視窗原本那個控制器還連著文件：讓它不動作，只留下面這個「剛啟動、還在等回答」的
    gui.window.autosave._timer.stop()
    gui.window.autosave._holding = True
    return AutosaveController(gui.window, gui.ctx)


def test_restore_brings_the_circuit_back_as_unsaved(gui) -> None:
    auto = make_pending(gui)
    asked: list[str] = []

    def answer(info) -> str:
        asked.append(f"{info.num_qubits}/{info.num_gates}")
        return RESTORE

    auto.prompt_restore = answer
    assert auto.offer_restore() is True
    assert asked == ["2/2"]
    assert gates(gui) == ["h", "cx"]
    assert gui.ctx.settings.get("sim.shots") == 321
    assert gui.ctx.document.dirty and "*" in gui.window.windowTitle()
    assert auto._timer.isActive()  # 復原後繼續自動儲存


def test_discard_deletes_the_file_and_leaves_the_circuit_alone(gui) -> None:
    auto = make_pending(gui)
    auto.prompt_restore = lambda info: DISCARD
    assert auto.offer_restore() is False
    assert not recovery_file(gui).exists()
    assert gates(gui) == [] and not gui.ctx.document.dirty


def test_nothing_is_written_or_cleared_before_the_user_answers(gui) -> None:
    """還沒回答「要不要復原」之前，編輯器一動，不能把還沒問過的復原檔蓋掉或刪掉。"""
    auto = make_pending(gui)
    before = recovery_file(gui).read_bytes()
    gui.ctx.document.execute(AddOperation("z", (0,)))  # 這時還在等回答
    auto.flush()
    assert recovery_file(gui).read_bytes() == before
    new_project(gui.ctx)  # 乾淨的狀態也不能把它刪掉
    assert recovery_file(gui).exists()


def must_not_ask(_info) -> str:
    raise AssertionError("不該問")


def test_offer_does_nothing_when_there_is_no_recovery_file(autosave) -> None:
    autosave.prompt_restore = must_not_ask
    assert autosave.offer_restore() is False


def test_a_broken_file_is_quarantined_and_explained(gui) -> None:
    auto = make_pending(gui)
    recovery_file(gui).write_text("壞掉了", encoding="utf-8")
    auto.prompt_restore = must_not_ask
    errors = []
    gui.ctx.error_occurred.connect(errors.append)
    assert auto.offer_restore() is False
    assert not recovery_file(gui).exists()
    assert (gui.ctx.paths.recovery_dir / "autosave.bad.json").read_text(
        encoding="utf-8"
    ) == "壞掉了"
    assert len(errors) == 1  # 走白話的錯誤說明，不是當掉
    gui.ctx.document.execute(AddOperation("h", (0,)))  # 解開之後，自動儲存恢復正常
    assert auto._timer.isActive()


def test_only_an_explicit_discard_may_remove_the_recovery(gui, monkeypatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    auto = make_pending(gui)
    monkeypatch.setattr(QMessageBox, "exec", lambda _box: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda _box: None)
    assert auto.offer_restore()
    assert gates(gui) == ["h", "cx"] and auto.store.exists()


def test_the_prompt_dialog_has_restore_as_the_default(gui, monkeypatch) -> None:
    """真的建出對話框（不顯示）：預設按鈕是「復原」，誤按 Enter 不會丟掉東西。"""
    from PySide6.QtWidgets import QMessageBox

    auto = make_pending(gui)
    info = auto.store.read()
    seen = {}

    def fake_exec(box) -> int:
        seen["default"] = box.defaultButton().text()
        seen["escape"] = box.escapeButton().text()
        seen["text"] = box.text()
        seen["clicked"] = box.defaultButton()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda box: seen["clicked"])
    assert auto.prompt_restore(info) == RESTORE
    assert seen["default"] == gui.ctx.tr("file.recover.restore")
    assert seen["escape"] == seen["default"]
    assert "2" in seen["text"] and info.saved_at_text in seen["text"]


# ── 接線：app.run() 啟動流程真的會問 ─────────────────────
class _FakeInstance:
    def release(self) -> None:
        pass


def run_startup(
    qapp, qtbot, paths, monkeypatch, answer: str, *, safe_mode: bool = False, screen=None
):
    from qcs.gui import app as app_module
    from qcs.gui.early import EarlyStart
    from qcs.gui.main_window import MainWindow

    asked: list[int] = []

    def fake_prompt(self, info) -> str:
        asked.append(info.num_gates)
        return answer

    monkeypatch.setattr(AutosaveController, "prompt_restore", fake_prompt)
    # 保留真實啟動流程與背景接線，但測試不連到 PyPI。
    monkeypatch.setattr(MainWindow, "_update_finder", staticmethod(lambda: ([], False)))
    # exec() 馬上回傳：run() 會跑完整個啟動流程，而不會卡在事件迴圈
    monkeypatch.setattr(QApplication, "exec", staticmethod(lambda: 0))
    early = EarlyStart(paths, qapp, _FakeInstance(), None, safe_mode, splash_screen=screen)
    assert app_module.run(early=early) == 0
    window = early.shown[0]
    qtbot.addWidget(window)
    window.files.prompt_unsaved = lambda: "discard"  # 收尾關視窗時不要跳對話框
    return window, asked


def leave_recovery_file(ctx, paths) -> None:
    from qcs.app.recovery import RecoveryStore

    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("cx", (0, 1)))
    RecoveryStore(paths.recovery_dir).write(ctx)


def test_startup_asks_and_restores_the_leftover_circuit(
    qapp, qtbot, paths, ctx, monkeypatch
) -> None:
    leave_recovery_file(ctx, paths)
    window, asked = run_startup(qapp, qtbot, paths, monkeypatch, RESTORE)
    try:
        assert asked == [2]  # 啟動時問了一次
        assert window.findChild(QWidget, "FirstRunDialog") is None
        assert [op.gate for op in window.ctx.document.model.operations] == ["h", "cx"]
        assert window.ctx.document.dirty
    finally:
        window.close()


def test_startup_does_not_ask_when_the_last_exit_was_normal(
    qapp, qtbot, paths, monkeypatch
) -> None:
    window, asked = run_startup(qapp, qtbot, paths, monkeypatch, RESTORE)
    try:
        assert asked == []
        assert not window.ctx.document.dirty
    finally:
        window.close()


def test_timer_retries_transient_failure_without_another_edit(autosave, monkeypatch) -> None:
    write = autosave.store.write
    attempts = []

    def fail_once(ctx):
        attempts.append(ctx.document.revision)
        if len(attempts) == 1:
            raise OSError("disk full")
        write(ctx)

    monkeypatch.setattr(autosave.store, "write", fail_once)
    autosave.ctx.document.execute(AddOperation("h", (0,)))
    autosave._timer.stop()  # A single-shot timer is inactive when the timeout fires.
    autosave._timer.timeout.emit()
    assert autosave._timer.isActive() and not autosave.store.exists()
    autosave._timer.stop()
    autosave._timer.timeout.emit()
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert not autosave._timer.isActive() and autosave.store.read().num_gates == 1
