"""外掛的「匯出格式」與「取樣後端」兩個擴充點，以及兩個範例外掛（Quirk JSON、BasicSimulator）。

驗收（階段 6）：範例外掛四種齊全（閘、面板、匯出、後端）。這裡測匯出與後端：
啟用／停用乾乾淨淨、結果正確（Quirk JSON 用 Quirk 的欄位控制規則讀回來，和原電路比 Operator；
後端的計數和 Qiskit 原生 BasicSimulator 同種子完全相等）、不支援的情況有白話說明、雙語。
"""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from qiskit import QuantumCircuit, transpile
from qiskit.circuit.library import (
    HGate,
    SdgGate,
    SGate,
    SwapGate,
    SXdgGate,
    SXGate,
    TdgGate,
    TGate,
    XGate,
    YGate,
    ZGate,
)
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.quantum_info import Operator

from qcs.app.experiment import experiment_from_settings
from qcs.app.i18n import Catalog
from qcs.core.convert import to_qiskit
from qcs.core.exporters import EXPORTERS, export_text
from qcs.core.model import CircuitModel, Experiment, NoiseProfile
from qcs.core.sim import SimRequest, run_simulation
from qcs.core.sim.backends import (
    DEFAULT_BACKEND,
    SAMPLING_BACKENDS,
    BackendError,
    check_supported,
    effective_backend_id,
    resolve_backend,
)
from qcs.core.sim.compare import CompareEntry, run_comparison
from qcs.core.templates import TEMPLATES
from qcs.gui.app import build_context

ROOT = Path(__file__).resolve().parents[2]
QUIRK = "com.qcircuitstudio.example-quirk-export"
SAMPLER = "com.qcircuitstudio.example-basic-sampler"
BACKEND_ID = f"{SAMPLER}.basic"
FORMAT_ID = "quirk-json"
COMMAND_ID = f"export.format.{FORMAT_ID}"


@pytest.fixture
def host_ctx(paths):
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")
    ctx, host = build_context(paths, gui=False)
    host.discover()
    yield ctx, host
    for plugin_id in (QUIRK, SAMPLER):  # 註冊表是整個行程共用的：測完一定要收乾淨
        if host.is_enabled(plugin_id):
            host.disable(plugin_id)


def model_of(n: int, ops: list[tuple]) -> CircuitModel:
    m = CircuitModel(num_qubits=n)
    for gate, qubits, *rest in ops:
        m.operations.append(m.new_operation(gate, tuple(qubits), **(rest[0] if rest else {})))
    return m


BELL = TEMPLATES.get("bell.phi_plus").build()


# ── 匯出：啟用與停用 ─────────────────────────────────────────────────────
def test_enabling_the_exporter_adds_the_format_and_a_command_and_disabling_removes_both(
    host_ctx,
) -> None:
    ctx, host = host_ctx
    assert FORMAT_ID not in EXPORTERS and COMMAND_ID not in ctx.commands
    info = host.enable(QUIRK)
    assert info.status == "enabled", info.error
    assert FORMAT_ID in EXPORTERS and COMMAND_ID in ctx.commands
    assert EXPORTERS.get(FORMAT_ID).owner == QUIRK  # 擁有者章由系統蓋上
    assert ctx.commands.get(COMMAND_ID).owner == QUIRK
    assert any(FORMAT_ID in line for line in info.registered)  # 外掛管理頁看得到
    host.disable(QUIRK)
    assert FORMAT_ID not in EXPORTERS and COMMAND_ID not in ctx.commands
    assert host.plugins[QUIRK].registered == []


def test_enable_and_disable_five_times_leaves_nothing_behind(host_ctx) -> None:
    ctx, host = host_ctx
    before = (len(EXPORTERS), len(ctx.commands), len(SAMPLING_BACKENDS))
    for _ in range(5):
        host.enable(QUIRK)
        host.enable(SAMPLER)
        host.disable(QUIRK)
        host.disable(SAMPLER)
    assert (len(EXPORTERS), len(ctx.commands), len(SAMPLING_BACKENDS)) == before


def test_the_command_title_follows_the_interface_language(host_ctx, paths) -> None:
    ctx, host = host_ctx
    host.enable(QUIRK)
    assert ctx.command_title(ctx.commands.get(COMMAND_ID)) == "匯出：Quirk JSON…"
    host.disable(QUIRK)
    # 語言在啟動時決定、之後不會變：英文介面下啟用，命令名稱就是英文
    ctx.catalog.load("en")
    host.enable(QUIRK)
    assert ctx.command_title(ctx.commands.get(COMMAND_ID)) == "Export: Quirk JSON…"


def test_the_command_does_nothing_without_a_gui_service_and_calls_it_with_one(host_ctx) -> None:
    ctx, host = host_ctx
    host.enable(QUIRK)
    assert ctx.run_command(COMMAND_ID)  # 沒有介面服務：不當掉
    called: list[str] = []
    ctx.services["export_format"] = called.append
    ctx.run_command(COMMAND_ID)
    assert called == [FORMAT_ID]


# ── 匯出：內容正確 ───────────────────────────────────────────────────────
def test_bell_exports_to_the_known_quirk_circuit(host_ctx) -> None:
    _ctx, host = host_ctx
    host.enable(QUIRK)
    assert json.loads(export_text(FORMAT_ID, BELL)) == {"cols": [["H", 1], ["•", "X"]]}


def quirk_to_qiskit(text: str, n: int) -> QuantumCircuit:
    """依 Quirk 的規則把 Circuit JSON 讀回 Qiskit 電路（第 i 個位置＝q_i）：
    同一欄裡的「•」控制那一欄所有其他的閘；兩個 Swap 交換那兩條線。"""
    singles = {
        "H": HGate(), "X": XGate(), "Y": YGate(), "Z": ZGate(), "Z^½": SGate(), "Z^-½": SdgGate(),
        "T": TGate(), "T^-1": TdgGate(), "X^½": SXGate(), "X^-½": SXdgGate(),
    }  # fmt: skip
    qc = QuantumCircuit(n)
    for col in json.loads(text)["cols"]:
        controls = [i for i, e in enumerate(col) if e == "•"]
        swaps = [i for i, e in enumerate(col) if e == "Swap"]
        for i, entry in enumerate(col):
            if entry in singles:
                gate = singles[entry]
                qc.append(gate.control(len(controls)) if controls else gate, [*controls, i])
        if swaps:
            assert len(swaps) == 2
            gate = SwapGate()
            qc.append(gate.control(len(controls)) if controls else gate, [*controls, *swaps])
    return qc


def test_every_supported_gate_exports_to_an_equivalent_circuit(host_ctx) -> None:
    """用 Quirk 的規則把匯出的 JSON 讀回來，和原電路比 Operator（忽略全域相位）。"""
    _ctx, host = host_ctx
    host.enable(QUIRK)
    ops = [
        ("h", (0,)), ("x", (1,)), ("y", (2,)), ("z", (3,)), ("s", (0,)), ("sdg", (1,)),
        ("t", (2,)), ("tdg", (3,)), ("sx", (0,)), ("sxdg", (1,)),
        ("cx", (0, 1)), ("cy", (2, 3)), ("cz", (1, 2)), ("ch", (3, 0)), ("ccx", (0, 1, 2)),
        ("swap", (1, 3)), ("cswap", (0, 2, 3)), ("h", (2,)), ("cx", (3, 1)),
    ]  # fmt: skip
    model = model_of(4, ops)
    exported = quirk_to_qiskit(export_text(FORMAT_ID, model), 4)
    assert Operator(exported).equiv(Operator(to_qiskit(model)))


def test_a_controlled_gate_never_shares_a_column_with_another_gate(host_ctx) -> None:
    """Quirk 的「•」會控制那一欄所有的閘：CX(0,1) 旁邊的 H(2) 若放同一欄就變成受控 H。"""
    _ctx, host = host_ctx
    host.enable(QUIRK)
    model = model_of(3, [("h", (2,)), ("cx", (0, 1)), ("x", (2,))])
    cols = json.loads(export_text(FORMAT_ID, model))["cols"]
    for col in cols:
        if "•" in col or "Swap" in col:
            assert sum(1 for e in col if e != 1) == (2 if "Swap" in col or "•" in col else 1)
    exported = quirk_to_qiskit(export_text(FORMAT_ID, model), 3)
    assert Operator(exported).equiv(Operator(to_qiskit(model)))


@pytest.mark.parametrize("seed", range(8))
def test_random_circuits_export_to_equivalent_circuits(host_ctx, seed) -> None:
    _ctx, host = host_ctx
    host.enable(QUIRK)
    rng = np.random.default_rng(seed)
    n = 4
    singles = ["h", "x", "y", "z", "s", "sdg", "t", "tdg", "sx", "sxdg"]
    ops: list[tuple] = []
    for _ in range(25):
        kind = rng.integers(0, 4)
        q = [int(v) for v in rng.permutation(n)]
        if kind == 0:
            ops.append((str(rng.choice(singles)), (q[0],)))
        elif kind == 1:
            ops.append((str(rng.choice(["cx", "cy", "cz", "ch", "swap"])), (q[0], q[1])))
        elif kind == 2:
            ops.append((str(rng.choice(["ccx", "cswap"])), (q[0], q[1], q[2])))
        else:
            ops.append((str(rng.choice(singles)), (q[0],)))
    model = model_of(n, ops)
    exported = quirk_to_qiskit(export_text(FORMAT_ID, model), n)
    assert Operator(exported).equiv(Operator(to_qiskit(model)))


def test_the_wire_count_is_kept_even_when_the_last_wire_is_idle(host_ctx) -> None:
    _ctx, host = host_ctx
    host.enable(QUIRK)
    cols = json.loads(export_text(FORMAT_ID, model_of(3, [("h", (0,))])))["cols"]
    assert cols == [["H", 1, 1]]


def test_measure_is_exported_and_unsupported_things_are_explained_in_plain_words(host_ctx) -> None:
    _ctx, host = host_ctx
    host.enable(QUIRK)
    measured = model_of(2, [("h", (0,)), ("measure", (0,), {"clbits": (0,)})])
    assert json.loads(export_text(FORMAT_ID, measured))["cols"] == [["H", 1], ["Measure", 1]]
    with pytest.raises(ValueError, match="rx"):
        export_text(FORMAT_ID, model_of(1, [("rx", (0,), {"params": ("0.3",)})]))
    cond = model_of(
        2,
        [("h", (0,)), ("measure", (0,), {"clbits": (0,)}), ("x", (1,), {"condition": (0, 1)})],
    )
    with pytest.raises(ValueError, match="條件"):
        export_text(FORMAT_ID, cond)


def test_exporter_error_messages_follow_the_language_the_plugin_was_enabled_in(paths) -> None:
    shutil.copytree(ROOT / "plugins" / "examples", paths.builtin_plugins_dir / "examples")
    ctx, host = build_context(paths, gui=False)
    ctx.catalog.load("en")
    host.discover()
    try:
        host.enable(QUIRK)
        with pytest.raises(ValueError, match="cannot convert these gates"):
            export_text(FORMAT_ID, model_of(1, [("rx", (0,), {"params": ("0.3",)})]))
    finally:
        host.disable(QUIRK)


def test_unknown_format_and_bad_extension_are_plain_errors() -> None:
    from qcs.core.exporters import ExportFormat

    with pytest.raises(ValueError, match="沒有這個匯出格式"):
        export_text("no-such-format", BELL)
    with pytest.raises(ValueError, match="副檔名"):
        ExportFormat("x", "k", "json", lambda m: "")


# ── 取樣後端：啟用與停用 ─────────────────────────────────────────────────
def test_enabling_the_sampler_adds_a_backend_and_disabling_removes_it(host_ctx) -> None:
    _ctx, host = host_ctx
    assert list(SAMPLING_BACKENDS) and BACKEND_ID not in SAMPLING_BACKENDS
    info = host.enable(SAMPLER)
    assert info.status == "enabled", info.error
    backend = SAMPLING_BACKENDS.get(BACKEND_ID)
    assert backend.owner == SAMPLER and not backend.supports_noise
    assert any(BACKEND_ID in line for line in info.registered)
    host.disable(SAMPLER)
    assert BACKEND_ID not in SAMPLING_BACKENDS
    assert DEFAULT_BACKEND in SAMPLING_BACKENDS  # 內建的 Aer 一直都在


def test_the_chosen_backend_falls_back_to_aer_when_the_plugin_is_off_and_comes_back(
    host_ctx,
) -> None:
    ctx, host = host_ctx
    ctx.settings.set("sim.backend", BACKEND_ID)
    assert experiment_from_settings(ctx.settings).backend == DEFAULT_BACKEND  # 外掛還沒啟用
    host.enable(SAMPLER)
    assert experiment_from_settings(ctx.settings).backend == BACKEND_ID
    host.disable(SAMPLER)
    assert experiment_from_settings(ctx.settings).backend == DEFAULT_BACKEND
    assert ctx.settings.get("sim.backend") == BACKEND_ID  # 設定的值不動，重新啟用後自動回來
    assert effective_backend_id("whatever") == DEFAULT_BACKEND


def test_switching_backend_makes_the_result_stale(host_ctx) -> None:
    ctx, host = host_ctx
    host.enable(SAMPLER)
    before = ctx.current_config_hash()
    ctx.settings.set("sim.backend", BACKEND_ID)
    assert ctx.current_config_hash() != before


# ── 取樣後端：計數正確 ───────────────────────────────────────────────────
def run(model, backend: str, *, noise: bool = False, shots: int = 2000, seed: int = 5):
    exp = Experiment(
        bases=("Z",), shots=shots, seed=seed, noise=NoiseProfile(enabled=noise), backend=backend
    )
    return run_simulation(SimRequest(model.snapshot(), exp, 1))


def test_the_plugin_backend_counts_equal_native_basic_simulator_with_the_same_seed(
    host_ctx,
) -> None:
    """參考比對：同電路、同 seed、同轉譯設定，計數要和 Qiskit 原生的 BasicSimulator 完全相等。"""
    _ctx, host = host_ctx
    host.enable(SAMPLER)
    result = run(BELL, BACKEND_ID)
    qc = to_qiskit(BELL)
    qc.measure_all()
    sim = BasicSimulator()
    native = (
        sim.run(transpile(qc, sim, optimization_level=0), shots=2000, seed_simulator=5)
        .result()
        .get_counts()
    )
    got = result.bases["Z"].ideal_counts
    assert got == {k.replace(" ", ""): v for k, v in native.items()}
    assert set(got) <= {"00", "11"} and sum(got.values()) == 2000  # Bell：只有 00 和 11
    assert result.backend == BACKEND_ID
    assert run(BELL, BACKEND_ID).bases["Z"].ideal_counts == got  # 同 seed 可重現


def test_the_plugin_backend_agrees_with_aer_statistically_and_exact_state_still_uses_aer(
    host_ctx,
) -> None:
    _ctx, host = host_ctx
    host.enable(SAMPLER)
    plug, aer = run(BELL, BACKEND_ID, shots=20000), run(BELL, DEFAULT_BACKEND, shots=20000)
    p_plug = plug.bases["Z"].ideal_counts["00"] / 20000
    p_aer = aer.bases["Z"].ideal_counts["00"] / 20000
    assert abs(p_plug - 0.5) < 0.02 and abs(p_aer - 0.5) < 0.02  # 4σ 以內
    assert np.allclose(plug.statevector, aer.statevector)  # 精確態不經過取樣後端


def test_the_builtin_aer_path_is_unchanged(host_ctx) -> None:
    """沒選外掛後端時，結果和直接用 Aer 的完全相等（鐵則：計數同 seed 要完全相等）。"""
    from qiskit_aer import AerSimulator

    qc = to_qiskit(BELL)
    qc.measure_all()
    sim = AerSimulator()
    native = (
        sim.run(transpile(qc, sim, optimization_level=0), shots=2000, seed_simulator=5)
        .result()
        .get_counts()
    )
    assert run(BELL, DEFAULT_BACKEND).bases["Z"].ideal_counts == native


def test_x_basis_and_mid_circuit_measurement_work_with_the_plugin_backend(host_ctx) -> None:
    _ctx, host = host_ctx
    host.enable(SAMPLER)
    exp = Experiment(
        bases=("X",), shots=1000, seed=3, noise=NoiseProfile(False), backend=BACKEND_ID
    )
    result = run_simulation(SimRequest(BELL.snapshot(), exp, 1))
    assert set(result.bases["X"].ideal_counts) <= {"00", "11"}  # |Φ⁺⟩ 的 X 基底：偶宇稱
    measured = model_of(2, [("h", (0,)), ("measure", (0,), {"clbits": (0,)}), ("x", (1,))])
    counts = run(measured, BACKEND_ID).bases["Z"].ideal_counts
    assert sum(counts.values()) == 2000 and set(counts) <= {"0", "1"}


# ── 取樣後端：不支援的情況 ───────────────────────────────────────────────
def test_noise_with_a_backend_that_does_not_support_it_is_refused_in_plain_words(host_ctx) -> None:
    _ctx, host = host_ctx
    host.enable(SAMPLER)
    with pytest.raises(BackendError, match="不支援雜訊"):
        check_supported(BACKEND_ID, noise_enabled=True, num_qubits=2, title="BasicSimulator")
    check_supported(BACKEND_ID, noise_enabled=False, num_qubits=2)  # 沒雜訊就可以
    check_supported(DEFAULT_BACKEND, noise_enabled=True, num_qubits=2)  # Aer 支援雜訊


def test_too_many_qubits_for_the_plugin_backend_is_refused(host_ctx) -> None:
    _ctx, host = host_ctx
    host.enable(SAMPLER)
    limit = resolve_backend(BACKEND_ID).max_qubits
    with pytest.raises(BackendError, match=str(limit)):
        check_supported(BACKEND_ID, noise_enabled=False, num_qubits=limit + 1)


def test_a_condition_gets_a_plain_message_not_a_qiskit_traceback(host_ctx) -> None:
    _ctx, host = host_ctx
    host.enable(SAMPLER)
    cond = model_of(
        2,
        [("h", (0,)), ("measure", (0,), {"clbits": (0,)}), ("x", (1,), {"condition": (0, 1)})],
    )
    with pytest.raises(ValueError, match="條件"):
        run(cond, BACKEND_ID)


def test_an_unknown_backend_is_a_plain_error(host_ctx) -> None:
    """工作行程裡沒有載入外掛：選了外掛後端卻送進去，要得到白話的錯誤，不是別的例外。"""
    with pytest.raises(BackendError, match="找不到取樣後端"):
        run(BELL, "no.such.backend")


def test_comparison_always_uses_the_builtin_aer_even_if_a_plugin_backend_is_chosen() -> None:
    """比較模式在工作行程裡算，那裡沒有外掛：固定用 Aer，不會因為選了外掛後端就出錯。"""
    exp = Experiment(bases=("Z",), shots=500, seed=1, backend="no.such.backend")
    request = SimRequest(BELL.snapshot(), exp, 1)
    result = run_comparison(request, [CompareEntry("a", NoiseProfile(True, 0.01, 0.05, 0.03))])
    assert result.rows  # 有算出來


def test_plugin_strings_can_be_per_language() -> None:
    cat = Catalog("zh_TW")
    cat.add({"p.k": "中"}, language="zh_TW")
    cat.add({"p.k": "EN"}, language="en")
    cat.add({"p.only": "共用"})
    assert cat.tr("p.k") == "中" and cat.tr("p.only") == "共用"
    cat.load("en")
    assert cat.tr("p.k") == "EN" and cat.tr("p.only") == "共用"  # 沒指定語言的每種語言都用
    cat.add({"p.k": "later"}, language="en")  # 後加的指定語言字串，立刻生效
    assert cat.tr("p.k") == "later"


def test_the_plugin_api_exposes_the_interface_language(paths) -> None:
    from qcs.app.plugins import PluginAPI

    ctx, _host = build_context(paths, gui=False)
    ctx.catalog.load("en")
    assert PluginAPI(ctx, "x", gui=False).language == "en"
    _ = replace


def test_the_guides_tutorial_plugin_works_as_written(paths) -> None:
    """《擴充指南》外掛第 10 節的教學：把文件裡的 plugin.toml 與程式碼原封不動存成外掛，
    啟用後匯出的內容要和文件寫的一樣（文件裡的範例不能是壞的）。"""
    import re

    guide = (ROOT / "docs" / "擴充指南.md").read_text(encoding="utf-8")
    section = guide[guide.index("### 10. 教學") : guide.index("### 11. ")]
    blocks = re.findall(r"```(\w*)\n(.*?)```", section, re.S)
    toml = next(body for lang, body in blocks if lang == "toml")
    code = next(body for lang, body in blocks if lang == "python" and "def register" in body)
    expected = next(body for lang, body in blocks if lang == "" and body.startswith("step,gate"))
    folder = paths.user_plugins_dir / "my-csv"
    folder.mkdir(parents=True)
    (folder / "plugin.toml").write_text(toml, encoding="utf-8")
    (folder / "__init__.py").write_text(code, encoding="utf-8")
    ctx, host = build_context(paths, gui=False)
    host.discover()
    try:
        info = host.enable("com.example.my-csv")
        assert info.status == "enabled", info.error
        assert export_text("my-csv", BELL) == expected
        assert "export.format.my-csv" in ctx.commands
    finally:
        host.disable("com.example.my-csv")
    assert "my-csv" not in EXPORTERS
