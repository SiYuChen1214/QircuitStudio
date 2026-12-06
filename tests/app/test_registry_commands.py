from dataclasses import dataclass

import pytest

from qcs.app.commands import Command
from qcs.app.registry import Registry


@dataclass
class Thing:
    id: str
    owner: str = "builtin"


def test_duplicate_id_is_rejected() -> None:
    reg: Registry[Thing] = Registry("東西")
    reg.register(Thing("a"))
    with pytest.raises(ValueError, match="已經被註冊"):
        reg.register(Thing("a"))


def test_unregister_owner_removes_only_that_owners_items() -> None:
    reg: Registry[Thing] = Registry("東西")
    reg.register(Thing("a"))
    reg.register(Thing("b", owner="plugin.x"))
    reg.register(Thing("c", owner="plugin.x"))
    fired = []
    reg.changed.connect(lambda: fired.append(1))
    assert reg.unregister_owner("plugin.x") == 2
    assert [t.id for t in reg] == ["a"]
    assert fired == [1]


def test_command_run_executes_handler(ctx) -> None:
    before = ctx.document.model.num_qubits
    assert ctx.run_command("circuit.add_qubit")
    assert ctx.document.model.num_qubits == before + 1


def test_command_with_false_when_does_not_run(ctx) -> None:
    assert not ctx.commands.is_enabled("edit.undo", ctx.command_context)
    assert not ctx.run_command("edit.undo")


def test_failing_command_is_reported_not_raised(ctx) -> None:
    def boom(_):
        raise RuntimeError("命令壞掉")

    ctx.commands.register(Command(id="test.boom", title_key="x", category="y", handler=boom))
    errors = []
    ctx.error_occurred.connect(errors.append)
    assert ctx.run_command("test.boom") is False
    assert len(errors) == 1
    assert errors[0].title_key == "error.unexpected.title"


def test_invalid_value_error_gets_friendly_message(ctx) -> None:
    ctx.document.model.num_qubits = 1
    errors = []
    ctx.error_occurred.connect(errors.append)
    # 移除命令的 when 條件已經擋掉這個情況，所以直接用 handler 驗證錯誤轉換
    ctx.commands.register(
        Command(
            id="test.remove",
            title_key="x",
            category="y",
            handler=lambda c: c.app.document.execute(
                __import__("qcs.app.edits", fromlist=["x"]).RemoveLastQubit()
            ),
        )
    )
    assert not ctx.run_command("test.remove")
    assert errors[0].title_key == "error.invalid.title"
    assert "至少要保留" in errors[0].detail


def test_every_builtin_command_has_a_title_and_category_in_catalog(ctx) -> None:
    missing = []
    for cmd in ctx.commands:
        for key in (cmd.title_key, cmd.category):
            if not ctx.catalog.has(key):
                missing.append(f"{cmd.id}: {key}")
    assert not missing, missing


def test_default_keys_do_not_conflict(ctx) -> None:
    assert ctx.keymap.conflicts() == {}
