"""自動儲存與當機復原的核心（不依賴 Qt）：寫、讀、壞檔、復原進編輯器。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from qcs.app.edits import AddOperation
from qcs.app.physics_model import model_of
from qcs.app.project import new_project, save_project_to
from qcs.app.recovery import (
    BAD_NAME,
    FILE_NAME,
    FORMAT_VERSION,
    RecoveryStore,
    restore_into,
)
from qcs.core.io.migrations import FormatError
from qcs.core.physics.hamiltonian import HamiltonianSpec

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def store(paths) -> RecoveryStore:
    return RecoveryStore(paths.recovery_dir)


def gate_names(ctx) -> list[str]:
    return [op.gate for op in ctx.document.model.operations]


def test_recovery_dir_is_inside_the_data_folder(paths) -> None:
    assert paths.recovery_dir == paths.data / "recovery"


def test_nothing_to_read_when_there_is_no_file(store) -> None:
    assert not store.exists()
    assert store.read() is None


def test_write_then_read_round_trips_circuit_and_experiment(ctx, store) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("ry", (1,), params=("pi/3",)))
    ctx.settings.set("sim.shots", 777)
    store.write(ctx)
    info = store.read()
    assert info is not None
    assert [op.gate for op in info.project.model.operations] == ["h", "ry"]
    assert info.project.model.operations[1].params == ("pi/3",)
    assert info.project.experiment.shots == 777
    assert info.project_path is None  # 還沒存過的新電路
    assert (info.num_qubits, info.num_gates) == (2, 2)
    assert len(info.saved_at_text) == 19  # 2026-11-26 12:34:56


def test_the_file_carries_format_versions(ctx, store) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    store.write(ctx)
    data = json.loads(store.path.read_text(encoding="utf-8"))
    assert data["format_version"] == FORMAT_VERSION
    assert data["kind"] == "autosave"
    assert data["project"]["format_version"] >= 1  # 專案檔自己的版本


def test_write_leaves_no_temp_file_and_creates_the_folder(ctx, store) -> None:
    assert not store.folder.exists() or not list(store.folder.iterdir())
    ctx.document.execute(AddOperation("h", (0,)))
    store.write(ctx)
    assert sorted(p.name for p in store.folder.iterdir()) == [FILE_NAME]


def test_failed_write_keeps_the_previous_good_file(ctx, store, monkeypatch) -> None:
    """寫到一半失敗（改名這一步出錯）：上一份好的復原檔不能壞。"""
    ctx.document.execute(AddOperation("h", (0,)))
    store.write(ctx)
    good = store.path.read_bytes()
    ctx.document.execute(AddOperation("x", (1,)))

    def boom(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.write(ctx)
    monkeypatch.undo()
    assert store.path.read_bytes() == good
    assert [op.gate for op in store.read().project.model.operations] == ["h"]


def test_recovery_never_touches_the_users_project_file(ctx, store, tmp_path) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    saved = save_project_to(ctx, tmp_path / "mine.qcs")
    before = saved.read_bytes()
    ctx.document.execute(AddOperation("x", (1,)))
    store.write(ctx)
    assert saved.read_bytes() == before  # 使用者按「儲存」才會寫回原檔
    assert store.read().project_path == saved  # 但記得它是在編輯哪個檔


def test_clear_is_idempotent_and_removes_leftover_temp(ctx, store) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    store.write(ctx)
    leftover = store.path.with_name(store.path.name + ".tmp")
    leftover.write_text("{", encoding="utf-8")
    store.clear()
    store.clear()
    assert not store.exists() and not leftover.exists()


@pytest.mark.parametrize(
    "content",
    [
        "不是 JSON",
        "[1, 2]",
        '{"format_version": 1, "kind": "something-else"}',
        '{"format_version": 99, "kind": "autosave"}',
        '{"format_version": 1, "kind": "autosave"}',  # 缺 saved_at 與 project
    ],
)
def test_unreadable_files_raise_format_error(store, content) -> None:
    store.folder.mkdir(parents=True)
    store.path.write_text(content, encoding="utf-8")
    with pytest.raises(FormatError):
        store.read()


def test_a_circuit_with_an_unknown_gate_is_rejected_with_a_plain_message(ctx, store) -> None:
    """例如外掛的閘，而那個外掛現在停用了：要說得清楚，不能讓程式當掉。"""
    ctx.document.execute(AddOperation("h", (0,)))
    store.write(ctx)
    data = json.loads(store.path.read_text(encoding="utf-8"))
    data["project"]["circuit"]["operations"][0]["gate"] = "no-such-gate"
    store.path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FormatError):
        store.read()


def test_quarantine_keeps_a_copy_and_replaces_an_older_bad_file(store) -> None:
    store.folder.mkdir(parents=True)
    store.bad_path.write_text("older", encoding="utf-8")
    store.path.write_text("newer", encoding="utf-8")
    assert store.quarantine() == store.folder / BAD_NAME
    assert not store.exists()
    assert store.bad_path.read_text(encoding="utf-8") == "newer"


def test_restore_puts_everything_back_and_marks_it_unsaved(ctx, store) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    ctx.document.execute(AddOperation("ry", (1,), params=("pi/3",)))
    ctx.settings.set("sim.shots", 777)
    store.write(ctx)
    info = store.read()
    # 模擬「重新開啟程式」：乾淨的新電路、設定也變了
    new_project(ctx)
    ctx.settings.set("sim.shots", 1)
    restore_into(ctx, info)
    assert gate_names(ctx) == ["h", "ry"]
    assert ctx.settings.get("sim.shots") == 777
    assert ctx.document.dirty  # 它還沒存進任何檔案
    assert not ctx.document.can_undo  # 載入進來的內容沒有復原歷史
    assert ctx.project_path is None


def test_restore_brings_back_a_model_above_16_qubits(ctx, store) -> None:
    spec = HamiltonianSpec("transverse", 40, h=0.7)
    model_of(ctx).set(spec)
    store.write(ctx)
    info = store.read()
    new_project(ctx)
    restore_into(ctx, info)
    assert model_of(ctx).spec == spec


def test_restore_reconnects_to_the_original_file_only_if_it_still_exists(
    ctx, store, tmp_path
) -> None:
    ctx.document.execute(AddOperation("h", (0,)))
    saved = save_project_to(ctx, tmp_path / "mine.qcs")
    ctx.document.execute(AddOperation("x", (1,)))
    store.write(ctx)
    info = store.read()
    restore_into(ctx, info)
    assert ctx.project_path == saved and ctx.document.dirty
    saved.unlink()  # 原檔被刪了
    restore_into(ctx, info)
    assert ctx.project_path is None  # 當成沒存過的新電路，讓使用者重新選位置


def test_mark_dirty_and_mark_saved(ctx) -> None:
    assert not ctx.document.dirty
    ctx.document.mark_dirty()
    assert ctx.document.dirty
    ctx.document.mark_saved()
    assert not ctx.document.dirty


def test_the_file_survives_a_real_process_kill(tmp_path) -> None:
    """真的把程序殺掉（os._exit：不做任何收尾，和當機、斷電一樣）：復原檔還在，下一個程序讀得回來。"""
    code = (
        "import os, sys\n"
        "from pathlib import Path\n"
        "from qcs.app.edits import AddOperation\n"
        "from qcs.app.paths import resolve_paths\n"
        "from qcs.app.recovery import RecoveryStore\n"
        "from qcs.app.startup import load_user_data\n"
        "from qcs.gui.app import build_context\n"
        "paths = resolve_paths(program=Path(sys.argv[1]))\n"
        "ctx, _ = build_context(paths, gui=False)\n"
        "load_user_data(ctx)\n"
        "ctx.document.execute(AddOperation('h', (0,)))\n"
        "ctx.document.execute(AddOperation('cx', (0, 1)))\n"
        "RecoveryStore(paths.recovery_dir).write(ctx)\n"
        "os._exit(1)\n"
    )
    program = tmp_path / "program"
    (program / "plugins").mkdir(parents=True)
    done = subprocess.run(
        [sys.executable, "-c", code, str(program)], cwd=ROOT, capture_output=True, timeout=120
    )
    assert done.returncode == 1, done.stderr.decode("utf-8", "replace")
    info = RecoveryStore(program / "data" / "recovery").read()
    assert info is not None
    assert [op.gate for op in info.project.model.operations] == ["h", "cx"]


@pytest.mark.parametrize(("key", "value"), [("project_path", 123), ("project", None)])
def test_invalid_recovery_metadata_is_reported_as_format_error(ctx, store, key, value) -> None:
    store.write(ctx)
    data = json.loads(store.path.read_text(encoding="utf-8"))
    data[key] = value
    store.path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(FormatError):
        store.read()
