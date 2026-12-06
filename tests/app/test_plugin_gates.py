"""外掛註冊的閘：加入、移除、還在用就不能停用、計算與雜訊。"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

from qcs.app.edits import AddOperation, CreateCompositeGate, RemoveOperations
from qcs.app.plugins import PluginInUseError
from qcs.core.gates import GATES
from qcs.core.model import Experiment, NoiseProfile
from qcs.core.sim import SimRequest, compute_statevector, run_simulation
from qcs.gui.app import build_context

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = "com.qcircuitstudio.example-gate-panel"


@pytest.fixture
def host(paths):
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")
    ctx, host = build_context(paths, gui=False)
    host.discover()
    yield ctx, host
    for pid in list(host.plugins):  # 不要把外掛的閘留給別的測試
        GATES.unregister_owner(pid)


def write_plugin(folder: Path, plugin_id: str, register_body: str, extra: dict | None = None):
    folder.mkdir(parents=True)
    (folder / "plugin.toml").write_text(
        f'id = "{plugin_id}"\nname = "{plugin_id}"\nversion = "1"\napi_version = "1"\n',
        encoding="utf-8",
    )
    (folder / "__init__.py").write_text(register_body, encoding="utf-8")
    for name, text in (extra or {}).items():
        (folder / name).write_text(text, encoding="utf-8")


def test_the_example_is_found_and_disabled_by_default(host) -> None:
    _ctx, h = host
    assert h.plugins[PLUGIN].status == "disabled"
    assert "dcx" not in GATES


def test_enabling_registers_the_gate_with_the_plugin_as_owner_and_disabling_removes_it(
    host,
) -> None:
    ctx, h = host
    h.enable(PLUGIN)
    spec = GATES.get("dcx")
    assert spec is not None and spec.owner == PLUGIN
    assert "閘：dcx" in h.plugins[PLUGIN].registered
    assert ctx.document.model.spec("dcx") is spec  # 電路模型也認得
    h.disable(PLUGIN)
    assert GATES.get("dcx") is None
    assert ctx.document.model.spec("dcx") is None


def test_the_panel_is_only_registered_when_a_gui_is_present(host) -> None:
    ctx, h = host
    h.enable(PLUGIN)
    assert not ctx.panels.owned_by(PLUGIN)  # build_context(gui=False)：沒有介面，只註冊閘
    assert "dcx" in GATES


def test_enable_disable_can_repeat_and_registry_listeners_are_told(host) -> None:
    _ctx, h = host
    calls: list[int] = []
    GATES.changed.connect(lambda: calls.append(1))
    for _ in range(3):
        h.enable(PLUGIN)
        assert "dcx" in GATES
        h.disable(PLUGIN)
        assert "dcx" not in GATES
    assert len(calls) >= 6  # 每次啟用、停用都通知（閘清單靠它重建）


def test_a_plugin_gate_that_clashes_with_a_builtin_fails_and_everything_is_rolled_back(
    paths,
) -> None:
    _ctx, h = build_context(paths, gui=False)
    write_plugin(
        paths.builtin_plugins_dir / "clash",
        "clash",
        "from qcs.core.gates import GateSpec\n"
        "def register(api):\n"
        "    api.gates.register(GateSpec(id='dcxx', label='D', category='multi', num_qubits=2,"
        " qiskit_class='DCXGate'))\n"
        "    api.gates.register(GateSpec(id='h', label='H', category='clifford', num_qubits=1,"
        " qiskit_class='HGate'))\n",
    )
    h.discover()
    info = h.enable("clash")
    assert info.status == "failed" and "已經被註冊" in info.error
    assert "dcxx" not in GATES  # 失敗前註冊到一半的也要收回
    assert GATES.get("h").owner == "builtin"  # 內建的 H 沒被動到


# ── 還在電路裡的閘，不能停用 ─────────────────────────────
def test_disabling_is_refused_while_the_circuit_uses_the_gate(host, paths) -> None:
    ctx, h = host
    h.enable(PLUGIN)
    ctx.document.execute(AddOperation("dcx", (0, 1)))
    with pytest.raises(PluginInUseError, match="dcx") as exc:
        h.disable(PLUGIN)
    assert "請先" in str(exc.value) and "範例外掛：閘與面板" in str(exc.value)
    assert h.plugins[PLUGIN].status == "enabled"  # 什麼都沒動
    assert "dcx" in GATES and h.is_enabled(PLUGIN)
    ctx.document.undo()  # 把閘拿掉之後就可以停用了
    h.disable(PLUGIN)
    assert "dcx" not in GATES


def test_the_guard_also_sees_gates_hidden_inside_a_custom_gate_definition(host) -> None:
    ctx, h = host
    h.enable(PLUGIN)
    add = AddOperation("dcx", (0, 1))
    ctx.document.execute(add)
    ctx.document.execute(CreateCompositeGate("wrapped", {add.created_id}))
    # 原本的 dcx 被包進自訂閘；電路本身看不到 dcx，但自訂閘的定義裡有
    assert all(op.gate != "dcx" for op in ctx.document.model.operations)
    with pytest.raises(PluginInUseError, match="dcx"):
        h.disable(PLUGIN)


def test_disabling_clears_the_undo_history_and_the_clipboard_of_that_gate(host) -> None:
    ctx, h = host
    h.enable(PLUGIN)
    add = AddOperation("dcx", (0, 1))
    ctx.document.execute(add)
    ctx.clipboard = [("dcx", (0, 1), (), (), None), ("h", (0,), (), (), None)]
    ctx.document.execute(RemoveOperations({add.created_id}))
    assert ctx.document.can_undo  # 復原會把 dcx 帶回來
    h.disable(PLUGIN)
    assert not ctx.document.can_undo and not ctx.document.can_redo
    assert [item[0] for item in ctx.clipboard] == ["h"]


def test_the_history_is_left_alone_when_the_plugin_has_no_gates(host) -> None:
    ctx, h = host
    ctx.document.execute(AddOperation("h", (0,)))
    # 沒有閘的外掛（範例的「打招呼」）：停用不能動到使用者的復原歷史
    h.enable("com.qcircuitstudio.example-hello")
    h.disable("com.qcircuitstudio.example-hello")
    assert ctx.document.can_undo


# ── 外掛的子模組也要重新讀 ───────────────────────────────
def test_plugin_submodules_are_forgotten_so_reenabling_picks_up_code_changes(paths) -> None:
    ctx, h = build_context(paths, gui=False)
    write_plugin(
        paths.builtin_plugins_dir / "sub",
        "sub",
        "from . import helper\ndef register(api):\n    api.add_strings({'sub.v': helper.VALUE})\n",
        {"helper.py": "VALUE = 'one'\n"},
    )
    h.discover()

    def helper_loaded() -> bool:
        return any(n.startswith("qcs_plugin_") and n.endswith(".helper") for n in sys.modules)

    h.enable("sub")
    assert ctx.tr("sub.v") == "one" and helper_loaded()
    h.disable("sub")
    assert not helper_loaded()
    (paths.builtin_plugins_dir / "sub" / "helper.py").write_text("VALUE = 'two'\n", "utf-8")
    h.enable("sub")
    assert ctx.tr("sub.v") == "two"


# ── 計算：外掛的閘和內建的閘一樣被正確模擬 ─────────────────
def _dcx_expected(psi: np.ndarray) -> np.ndarray:
    """獨立的手算：DCX(0, 1) = 先 CX(控制 q0, 目標 q1)，再 CX(控制 q1, 目標 q0)。
    little-endian：基底 |q1 q0⟩ 的索引 = 2·q1 + q0。"""
    out = np.zeros_like(psi)
    for index in range(4):
        q0, q1 = index & 1, index >> 1
        q1 ^= q0  # CX(0→1)
        q0 ^= q1  # CX(1→0)
        out[2 * q1 + q0] += psi[index]
    return out


def test_the_plugin_gate_simulates_like_its_textbook_definition(host) -> None:
    ctx, h = host
    h.enable(PLUGIN)
    model = ctx.document.model
    for edit in (
        AddOperation("ry", (0,), params=("0.7",)),
        AddOperation("ry", (1,), params=("1.9",)),
        AddOperation("rz", (1,), params=("0.4",)),
    ):
        ctx.document.execute(edit)
    before = compute_statevector(model.snapshot())
    ctx.document.execute(AddOperation("dcx", (0, 1)))
    after = compute_statevector(model.snapshot())
    assert abs(np.vdot(_dcx_expected(before), after)) == pytest.approx(1.0, abs=1e-12)
    # 控制與目標的順序也要對：DCX(1, 0) 是另一個閘
    ctx.document.undo()
    ctx.document.execute(AddOperation("dcx", (1, 0)))
    swapped = compute_statevector(model.snapshot())
    assert abs(np.vdot(_dcx_expected(before), swapped)) < 0.99


def test_the_plugin_gate_gets_its_noise_exactly_once(host) -> None:
    """Aer 沒有 DCX：不處理的話會被拆成兩個 CX、雜訊套兩次。保真度必須是解析值 (1−p)+p/4。"""
    ctx, h = host
    h.enable(PLUGIN)
    ctx.document.execute(AddOperation("dcx", (0, 1)))
    p = 0.2
    experiment = Experiment(("Z",), 16, 3, NoiseProfile(True, p, p, 0.0))
    result = run_simulation(SimRequest(ctx.document.model.snapshot(), experiment))
    assert result.fidelity == pytest.approx((1 - p) + p / 4, abs=1e-12)


def test_a_plugins_setting_value_survives_disabling_and_a_restart(host, paths) -> None:
    """停用外掛不能弄丟使用者設過的值：同一次執行中重新啟用、關掉程式再開都要回來。"""
    from qcs.app.startup import load_user_data

    hello = "com.qcircuitstudio.example-hello"
    key = f"{hello}.name"
    ctx, h = host
    load_user_data(ctx)  # 接上「設定一改就存檔」，和正式程式一樣
    h.enable(hello)
    ctx.settings.set(key, "糾纏")
    h.disable(hello)
    assert key not in ctx.setting_specs
    assert ctx.settings.export_values()[key] == "糾纏"  # 還在，而且會被存進檔案
    h.enable(hello)
    assert ctx.settings.get(key) == "糾纏"
    h.disable(hello)

    ctx2, h2 = build_context(paths, gui=False)  # 重新啟動：外掛還沒載入時，值先保留著
    load_user_data(ctx2)
    h2.discover()
    assert ctx2.settings.export_values()[key] == "糾纏"
    h2.enable(hello)
    assert ctx2.settings.get(key) == "糾纏"


def test_the_noise_code_treats_a_plugin_gate_like_the_gates_aer_lacks(host) -> None:
    from qcs.core.convert.to_qiskit import aer_unsupported_gates

    _ctx, h = host
    assert "dcx" not in aer_unsupported_gates("automatic")
    h.enable(PLUGIN)
    assert "dcx" in aer_unsupported_gates("automatic")  # Aer 沒有 DCX：要換成矩陣閘，雜訊才套一次
    h.disable(PLUGIN)
    assert "dcx" not in aer_unsupported_gates("automatic")


def test_the_plugin_gate_also_gets_its_noise_exactly_once_in_the_channel(host) -> None:
    """過程保真度用的是 Aer 的 superop 方法（支援的閘不同）：DCX 的雜訊也只能套一次。"""
    from qcs.core.analysis import info
    from qcs.core.sim.channel import circuit_operator, noisy_channel

    ctx, h = host
    h.enable(PLUGIN)
    ctx.document.execute(AddOperation("dcx", (0, 1)))
    p = 0.2
    channel = noisy_channel(ctx.document.model, NoiseProfile(True, p, p, 0.0))
    fidelity = info.process_fidelity(channel, circuit_operator(ctx.document.model))
    assert fidelity == pytest.approx(1 - p + p / 16, abs=1e-10)


def test_plugin_module_name_comes_from_the_plugin_id_not_from_hash(paths) -> None:
    """hash() 每次啟動都不同，日誌裡的 logger 名稱（例如 qcs_plugin_3782…panel）就沒辦法對照。"""
    _ctx, h = build_context(paths, gui=False)
    write_plugin(
        paths.builtin_plugins_dir / "named",
        "my-cool.plugin",
        "def register(api):\n    pass\n",
    )
    h.discover()
    h.enable("my-cool.plugin")
    assert "qcs_plugin_my_cool_plugin" in sys.modules
    h.disable("my-cool.plugin")
    assert "qcs_plugin_my_cool_plugin" not in sys.modules
