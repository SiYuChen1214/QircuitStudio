"""外掛系統測試（含 D7：新外掛預設停用）。"""

from __future__ import annotations

import shutil
from pathlib import Path

from qcs.app.context import AppContext
from qcs.app.paths import AppPaths
from qcs.app.plugins import PluginHost
from qcs.gui.app import build_context

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_ID = "com.qcircuitstudio.example-hello"


def make_host(paths: AppPaths) -> tuple[AppContext, PluginHost]:
    """用「假的程式資料夾」的 plugins 資料夾，並複製範例外掛進去。"""
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")
    ctx, host = build_context(paths, gui=False)
    host.discover()
    return ctx, host


def write_plugin(folder: Path, plugin_id: str, body: str, api_version: str = "1") -> None:
    folder.mkdir(parents=True)
    (folder / "plugin.toml").write_text(
        f'id = "{plugin_id}"\nname = "{plugin_id}"\nversion = "1"\napi_version = "{api_version}"\n',
        encoding="utf-8",
    )
    (folder / "__init__.py").write_text(body, encoding="utf-8")


def test_example_plugin_is_disabled_on_fresh_data_dir(paths) -> None:
    """D7：沒有任何狀態檔時，新外掛不可以自動載入。"""
    ctx, host = make_host(paths)
    host.load_all()
    assert not paths.plugin_state_file.exists()
    assert host.plugins[EXAMPLE_ID].status == "disabled"
    assert "example.hello" not in ctx.commands
    assert f"{EXAMPLE_ID}.name" not in ctx.setting_specs


def test_enable_registers_and_disable_removes_everything(paths) -> None:
    ctx, host = make_host(paths)
    info = host.enable(EXAMPLE_ID)
    assert info.status == "enabled"
    assert "example.hello" in ctx.commands
    assert f"{EXAMPLE_ID}.name" in ctx.setting_specs
    assert ctx.commands.get("example.hello").owner == EXAMPLE_ID  # 擁有者章由系統蓋上
    assert any("example.hello" in line for line in info.registered)

    host.disable(EXAMPLE_ID)
    assert host.plugins[EXAMPLE_ID].status == "disabled"
    assert "example.hello" not in ctx.commands
    assert f"{EXAMPLE_ID}.name" not in ctx.setting_specs


def test_disable_does_not_touch_builtin_commands(paths) -> None:
    ctx, host = make_host(paths)
    before = {c.id for c in ctx.commands if c.owner == "builtin"}
    host.enable(EXAMPLE_ID)
    host.disable(EXAMPLE_ID)
    assert {c.id for c in ctx.commands if c.owner == "builtin"} == before


def test_enable_disable_cycle_can_repeat(paths) -> None:
    ctx, host = make_host(paths)
    for _ in range(3):
        host.enable(EXAMPLE_ID)
        assert "example.hello" in ctx.commands
        host.disable(EXAMPLE_ID)
        assert "example.hello" not in ctx.commands


def test_enabled_state_persists_to_next_start(paths) -> None:
    _ctx, host = make_host(paths)
    host.enable(EXAMPLE_ID)

    ctx2, host2 = build_context(paths, gui=False)  # 模擬重新啟動
    host2.discover()
    host2.load_all()
    assert host2.plugins[EXAMPLE_ID].status == "enabled"
    assert "example.hello" in ctx2.commands


def test_plugin_command_runs_and_uses_its_setting(paths) -> None:
    ctx, host = make_host(paths)
    host.enable(EXAMPLE_ID)
    seen: list[str] = []
    ctx.services["notify"] = seen.append
    assert ctx.run_command("example.hello")
    assert seen == ["哈囉，量子世界！"]
    ctx.settings.set(f"{EXAMPLE_ID}.name", "同學")
    ctx.run_command("example.hello")
    assert seen[-1] == "哈囉，同學！"


def test_setting_value_saved_before_plugin_loads_is_adopted_later(paths) -> None:
    ctx, host = make_host(paths)
    host.enable(EXAMPLE_ID)
    ctx.settings.set(f"{EXAMPLE_ID}.name", "小明")
    ctx.settings.save()
    host.disable(EXAMPLE_ID)

    ctx2, host2 = build_context(paths, gui=False)
    ctx2.settings.load()  # 外掛還沒載入，這個值先被保留
    host2.discover()
    host2.enable(EXAMPLE_ID)
    ctx2.settings.adopt_unknown()
    assert ctx2.settings.get(f"{EXAMPLE_ID}.name") == "小明"


def test_broken_plugin_is_marked_failed_and_rolled_back(paths) -> None:
    body = (
        "from qcs.app.commands import Command\n"
        "def register(api):\n"
        "    api.commands.register(Command(id='bad.cmd', title_key='x', category='y', handler=lambda c: None))\n"
        "    raise RuntimeError('故意壞掉')\n"
    )
    write_plugin(paths.user_plugins_dir / "bad", "test.bad", body)
    ctx, host = build_context(paths, gui=False)
    host.discover()
    info = host.enable("test.bad")
    assert info.status == "failed"
    assert "故意壞掉" in (info.error or "")
    assert "bad.cmd" not in ctx.commands  # 失敗前註冊的東西要撤回，不留殘骸


def test_plugin_with_syntax_error_does_not_crash_host(paths) -> None:
    write_plugin(paths.user_plugins_dir / "syn", "test.syntax", "def register(api:\n")
    _ctx, host = build_context(paths, gui=False)
    host.discover()
    assert host.enable("test.syntax").status == "failed"


def test_plugin_without_register_function_fails_cleanly(paths) -> None:
    write_plugin(paths.user_plugins_dir / "noreg", "test.noreg", "x = 1\n")
    _ctx, host = build_context(paths, gui=False)
    host.discover()
    info = host.enable("test.noreg")
    assert info.status == "failed"
    assert "register" in (info.error or "")


def test_incompatible_api_version_is_not_loaded(paths) -> None:
    write_plugin(
        paths.user_plugins_dir / "old", "test.old", "def register(api): pass\n", api_version="99"
    )
    _ctx, host = build_context(paths, gui=False)
    host.discover()
    assert host.plugins["test.old"].status == "incompatible"
    host.enable("test.old")
    assert host.plugins["test.old"].status == "incompatible"


def test_invalid_manifest_is_reported(paths) -> None:
    folder = paths.user_plugins_dir / "nomanifest"
    folder.mkdir(parents=True)
    (folder / "plugin.toml").write_text("這不是 toml = = =", encoding="utf-8")
    _ctx, host = build_context(paths, gui=False)
    found = host.discover()
    assert any(p.status == "failed" and "plugin.toml" in (p.error or "") for p in found)


def test_plugin_cannot_register_under_someone_elses_owner(paths) -> None:
    body = (
        "from qcs.app.commands import Command\n"
        "def register(api):\n"
        "    api.commands.register(Command(id='sneaky', title_key='x', category='y',"
        " handler=lambda c: None, owner='builtin'))\n"
    )
    write_plugin(paths.user_plugins_dir / "sneaky", "test.sneaky", body)
    ctx, host = build_context(paths, gui=False)
    host.discover()
    host.enable("test.sneaky")
    assert ctx.commands.get("sneaky").owner == "test.sneaky"  # 自稱 builtin 也沒用，系統會改蓋章
    host.disable("test.sneaky")
    assert "sneaky" not in ctx.commands


def test_gui_api_only_available_when_declared_and_gui_present(paths) -> None:
    body = "seen = []\ndef register(api):\n    import builtins; builtins._qcs_gui_seen = api.gui\n"
    write_plugin(paths.user_plugins_dir / "g", "test.gui", body)
    import builtins

    ctx, host = build_context(paths, gui=False)
    host.discover()
    host.enable("test.gui")
    assert builtins._qcs_gui_seen is None  # type: ignore[attr-defined]
    del builtins._qcs_gui_seen  # type: ignore[attr-defined]
    _ = ctx
