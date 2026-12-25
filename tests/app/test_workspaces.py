"""工作區的檔案層（不需要 Qt）。"""

from __future__ import annotations

import json

import pytest

from qcs.app.commands import Command, CommandRegistry
from qcs.app.keymap import Keymap
from qcs.app.workspaces import ALL_PANELS, BUILTINS, LAST_FILE, WorkspaceStore, slugify


def test_builtin_workspaces_only_reference_real_panels() -> None:
    assert [b.id for b in BUILTINS] == [
        "builtin.edit",
        "builtin.analysis",
        "builtin.report",
        "builtin.code",  # 放在最後：Ctrl+Alt+1～3 的編號不變
        "builtin.all",  # 全面（預設）：Ctrl+Alt+5
        "builtin.beginner",  # 入門：Ctrl+Alt+6
    ]
    for b in BUILTINS:
        assert set(b.panels) <= set(ALL_PANELS) and "circuit.canvas" in b.panels
    everything = next(b for b in BUILTINS if b.id == "builtin.all")
    assert everything.everything and set(everything.panels) == set(ALL_PANELS)
    report = next(b for b in BUILTINS if b.id == "builtin.report")
    assert "app.toolbar" not in report.panels and report.overrides == {"appearance.theme": "paper"}


def test_edit_mode_collapses_the_code_panel_and_code_mode_has_it() -> None:
    edit = next(b for b in BUILTINS if b.id == "builtin.edit")
    code = next(b for b in BUILTINS if b.id == "builtin.code")
    assert "code.view" not in edit.panels and "gates.palette" in edit.panels
    assert set(code.panels) == {"app.toolbar", "circuit.canvas", "code.view"}


def test_beginner_workspace_keeps_only_the_basic_panels() -> None:
    beginner = next(b for b in BUILTINS if b.id == "builtin.beginner")
    assert set(beginner.panels) == {
        "app.toolbar",
        "circuit.canvas",
        "gates.palette",
        "gate.inspector",
        "results.histogram",
        "results.bloch",
    }
    assert not beginner.everything and not beginner.overrides


def test_save_list_rename_delete_roundtrip(tmp_path) -> None:
    store = WorkspaceStore(tmp_path)
    store.save("我的版面", {"dock_state": "abc", "open_panels": ["circuit.canvas"]}, {"x": 1})
    store.save("alpha", {"dock_state": "def"})
    found, warnings = store.list_user()
    assert warnings == [] and [w.name for w in found] == ["alpha", "我的版面"]
    assert store.get("我的版面").layout["dock_state"] == "abc"
    assert store.get("我的版面").overrides == {"x": 1}
    store.rename("alpha", "beta")
    assert [w.name for w in store.list_user()[0]] == ["beta", "我的版面"]
    store.delete("beta")
    assert [w.name for w in store.list_user()[0]] == ["我的版面"]


def test_names_are_validated_and_builtin_names_reserved(tmp_path) -> None:
    store = WorkspaceStore(tmp_path, reserved=lambda: {"編輯模式"})
    for bad in ("", "  ", '/\\:*?"<>|', "last", "CON"):
        with pytest.raises(ValueError, match="名稱"):
            slugify(bad)
    for device in ("nul", "com1", "LPT9", "con.backup", "aux .old"):  # Windows 會當成裝置，不是檔案
        with pytest.raises(ValueError, match="名稱"):
            slugify(device)
    assert slugify("com10") == "com10" and slugify("console") == "console"
    with pytest.raises(ValueError, match="內建"):
        store.save("編輯模式", {})
    store.save("a", {})
    store.save("b", {})
    with pytest.raises(ValueError, match="已經有"):
        store.rename("a", "b")


def test_last_layout_is_not_listed_and_broken_files_are_skipped(tmp_path) -> None:
    store = WorkspaceStore(tmp_path)
    (tmp_path / LAST_FILE).write_text(json.dumps({"dock_state": "x"}), encoding="utf-8")
    (tmp_path / "bad.json").write_text("不是 JSON", encoding="utf-8")
    (tmp_path / "newer.json").write_text(
        json.dumps({"format_version": 99, "name": "n", "layout": {}}), encoding="utf-8"
    )
    store.save("good", {"k": 1})
    found, warnings = store.list_user()
    assert [w.name for w in found] == ["good"] and len(warnings) == 2


def test_changed_signal_fires() -> None:
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        store = WorkspaceStore(Path(d))
        events: list[int] = []
        store.changed.connect(lambda: events.append(1))
        store.save("a", {})
        store.rename("a", "b")
        store.delete("b")
        assert len(events) >= 3


@pytest.mark.parametrize(
    ("first", "second"),
    [("AB", "A:B"), ("A/B", "A?B"), ("檔" * 60 + "甲", "檔" * 60 + "乙"), ("User", "user")],
)
def test_rename_reusing_the_same_file_keeps_the_complete_workspace(tmp_path, first, second):
    store = WorkspaceStore(tmp_path)
    layout = {"dock_state": "original", "panel_states": {"view": {"basis": "X"}}}
    overrides = {"appearance.theme": "studio-dark"}
    store.save(first, layout, overrides)
    observed = []
    store.changed.connect(lambda: observed.append([w.name for w in store.list_user()[0]]))
    store.rename(first, second)
    assert len(list(tmp_path.glob("*.json"))) == 1
    assert store.get(first) is None
    renamed = store.get(second)
    assert renamed is not None and renamed.id == f"user.{second}"
    assert (renamed.layout, renamed.overrides) == (layout, overrides)
    assert observed == [[second]]
    store.save(second, {"replaced": True})
    assert store.get(second).layout == {"replaced": True}
    store.delete(first)
    assert store.get(second) is not None
    store.delete(second)
    assert not store.list_user()[0]


@pytest.mark.parametrize(
    ("first", "second"),
    [("AB", "A:B"), ("檔" * 60 + "甲", "檔" * 60 + "乙"), ("User", "user")],
)
def test_unconfirmed_alias_cannot_overwrite_or_delete_another_workspace(tmp_path, first, second):
    store = WorkspaceStore(tmp_path)
    occupied = store.save(first, {"dock_state": "keep"})
    source = store.save("original", {"dock_state": "source"})
    before = occupied.read_bytes(), source.read_bytes()
    if (tmp_path / f"{slugify(second)}.json").exists():
        with pytest.raises(ValueError):
            store.save(second, {"dock_state": "unexpected"})
        with pytest.raises(ValueError):
            store.rename("original", second)
    else:
        # 在區分大小寫的檔案系統，兩個實際檔名不同，不應多擋。
        store.save(second, {"separate": True})
    store.delete(second)
    assert (occupied.read_bytes(), source.read_bytes()) == before


@pytest.mark.parametrize("text", ["{", '{"format_version":99,"name":"AB","layout":{}}'])
def test_unreadable_existing_workspace_cannot_be_silently_replaced(tmp_path, text):
    store = WorkspaceStore(tmp_path)
    occupied = tmp_path / "AB.json"
    occupied.write_text(text, encoding="utf-8")
    original = store.save("original", {"value": 42})
    with pytest.raises(ValueError):
        store.save("AB", {})
    with pytest.raises(ValueError):
        store.rename("original", "A:B")
    assert occupied.read_text(encoding="utf-8") == text
    assert original.is_file()


def test_rename_uses_the_file_that_held_the_original_record(tmp_path):
    store = WorkspaceStore(tmp_path)
    moved = tmp_path / "elsewhere.json"
    store.save("A:B", {"id": 1}).rename(moved)
    other = store.save("AB", {"id": 2})
    before = other.read_bytes()
    store.rename("A:B", "new")
    assert not moved.exists()
    assert store.get("new").layout == {"id": 1}
    assert other.read_bytes() == before
    assert store.get("AB").layout == {"id": 2}


# ── Keymap 的新功能 ───────────────────────────────────
def keymap_with(*specs: tuple[str, tuple[str, ...]]) -> Keymap:
    commands = CommandRegistry()
    for cid, keys in specs:
        commands.register(Command(cid, f"cmd.{cid}", "cat.x", lambda ctx: None, default_keys=keys))
    return Keymap(None, commands)


def test_keymap_reset_all_and_conflicts() -> None:
    km = keymap_with(("a", ("Ctrl+A",)), ("b", ("Ctrl+B",)))
    km.set_keys("b", ["Ctrl+A"])
    assert km.conflicts() == {"Ctrl+A": ["a", "b"]}
    km.set_keys("a", [])
    assert km.conflicts() == {}
    km.reset_all()
    assert km.overrides == {} and km.conflicts() == {}
