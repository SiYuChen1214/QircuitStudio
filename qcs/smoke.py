"""冒煙測試（smoke test）：確認「這份程式能不能正常跑」，打包成 .exe 之後尤其需要。

用法：`main.py --smoke [--smoke-out 檔案.json]`（打包後是 `QircuitStudio.exe --smoke ...`）。

為什麼需要：PyInstaller 打包最常見的失敗是「漏包東西」——語言檔、主題檔、Qiskit 的資料、Aer 的
原生函式庫、工作行程要 import 的模組。這些在原始碼底下一定找得到，打包後才會少，而且少的時候
程式常常不會當掉，只是某個功能默默壞掉。所以這裡把每一類東西都實際用一次，每一項都記錄
「通過／沒通過」與原因，最後寫成 JSON，結束代碼 0＝全部通過、1＝有失敗。

只用暫存的 data\\ 資料夾（不碰真正的設定），但外掛從真正的程式資料夾找（才驗得到打包版有沒有附
plugins\\）。不連網路、不碰 IBM 帳號與 keyring 裡的任何內容。
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from qcs.gui.main_window import MainWindow

Check = Callable[[], str]  # 回傳一句「看到了什麼」；不通過就丟例外


def _version(name: str) -> str:
    from importlib import metadata

    return metadata.version(name)


def check_versions() -> str:
    import matplotlib
    import numpy
    import PySide6

    # PySide6、numpy、matplotlib 直接問模組：打包版不一定帶著它們的套件資訊（metadata）
    # 套件資訊只在 Qiskit 系列用得到（它們靠 entry point 找外掛，spec 有特地帶進來）
    names = ("qiskit", "qiskit-aer", "qiskit-ibm-runtime")
    return ", ".join(
        [
            f"PySide6 {PySide6.__version__}",
            f"numpy {numpy.__version__}",
            f"matplotlib {matplotlib.__version__}",
            *(f"{n} {_version(n)}" for n in names),
        ]
    )


def check_startup() -> str:
    """在任何量子運算之前走正式的預載路徑，避免只測到快取的模組。"""
    from PySide6.QtWidgets import QApplication

    from qcs.gui.early import prepare_application

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    prepare_application()
    if not {"qiskit", "qiskit._accelerate", "qiskit_aer"} <= sys.modules.keys():
        raise AssertionError("啟動後缺少 Qiskit 原生模組或 Aer")
    return "主執行緒載入 Qiskit，Aer 和介面已就緒"


def check_bell_simulation() -> str:
    """作業驗收的實驗：本機 Aer 的計數、雜訊保真度要和解析值一致。"""
    from qcs.core.analysis import probabilities
    from qcs.core.model import homework_experiment
    from qcs.core.sim import SimRequest, run_simulation
    from qcs.core.templates import TEMPLATES

    model = TEMPLATES.get("bell.phi_plus").build()
    exp = homework_experiment()
    result = run_simulation(SimRequest(model.snapshot(), exp, revision=1))
    ideal = result.bases["Z"].ideal_counts
    if set(ideal) != {"00", "11"} or sum(ideal.values()) != exp.shots:
        raise AssertionError(f"理想計數不對：{ideal}")
    # F = (1-p2)(1-p1/2) + p2/4：從公式推導的值，不是從輸出抄來的
    expected = (1 - 0.05) * (1 - 0.01 / 2) + 0.05 / 4
    if abs(result.fidelity - expected) > 1e-9:
        raise AssertionError(f"保真度 {result.fidelity} ≠ {expected}")
    p = probabilities(result.bases["Z"].noisy_counts)
    if not {"00", "01", "10", "11"} <= set(p):
        raise AssertionError(f"雜訊計數少了結果：{p}")
    return f"理想計數 {dict(sorted(ideal.items()))}，保真度 {result.fidelity:.5f}"


def check_worker_process() -> str:
    """常駐工作行程（spawn）：行程裡算出的計數要和主行程完全相等。打包版的 spawn 最容易出事。"""
    from qcs.core.model import homework_experiment
    from qcs.core.sim import SimRequest, run_simulation
    from qcs.core.sim.worker import WorkerProcess
    from qcs.core.templates import TEMPLATES

    request = SimRequest(
        TEMPLATES.get("bell.phi_plus").build().snapshot(), homework_experiment(), revision=1
    )
    local = run_simulation(request)
    worker = WorkerProcess()
    try:
        remote = worker.run_blocking("qcs.core.sim.service:run_simulation", (request,))
    finally:
        worker.stop()
    for basis in local.bases:
        if local.bases[basis].noisy_counts != remote.bases[basis].noisy_counts:
            raise AssertionError(f"{basis} 基底：工作行程與主行程的計數不一樣")
    return "工作行程與主行程的計數完全相等"


def check_resources() -> str:
    """資料檔（語言檔、訊息、主題、樣式範本）有沒有一起打包進來。"""
    from qcs.app.i18n import catalog
    from qcs.app.style.themes import BRAND_ORDER, load_brand_themes
    from qcs.core import messages
    from qcs.gui import qt_language
    from qcs.gui.theme.engine import TEMPLATE_PATH

    langs = catalog.available_languages()
    if not {"zh_TW", "en"} <= set(langs):
        raise AssertionError(f"介面語言檔不齊：{langs}")
    for code in ("zh_TW", "en"):
        c = catalog.Catalog(code)
        if c.tr("app.name") != "Qircuit Studio":
            raise AssertionError(f"{code} 的 app.name 不對：{c.tr('app.name')!r}")
    msg_langs = messages.available_languages()
    if not {"zh_TW", "en"} <= set(msg_langs):
        raise AssertionError(f"訊息語言檔不齊：{msg_langs}")
    messages.set_language("en")
    try:
        text = messages.lmsg("core.sim.transpile_view.05")
    finally:
        messages.set_language(messages.DEFAULT_LANGUAGE)
    if text == "core.sim.transpile_view.05":
        raise AssertionError("英文訊息檔讀不到")
    qt_text = qt_language.translation_file("zh_TW")
    if not qt_text.is_file():  # 少了它不會有錯誤，只是按鈕和右鍵選單變成英文
        raise AssertionError(f"找不到 Qt 的中文翻譯檔：{qt_text}")
    themes = load_brand_themes()
    missing = [theme_id for theme_id in BRAND_ORDER if theme_id not in themes]
    if missing:
        raise AssertionError(f"缺少內建風格主題：{', '.join(missing)}")
    if not Path(TEMPLATE_PATH).is_file():
        raise AssertionError(f"找不到樣式範本：{TEMPLATE_PATH}")
    from qcs.gui.app_icon import ICON_ICO, ICON_PNG

    for icon in (ICON_ICO, ICON_PNG):
        if not icon.is_file():
            raise AssertionError(f"找不到圖示檔：{icon}")
    return f"語言檔 {len(langs)} 種、品牌主題 {len(themes)} 個、樣式範本與圖示檔都在"


def check_fake_backend() -> str:
    """假後端（qiskit-ibm-runtime 的 fake_provider 校正資料）能列出，也能拿來做雜訊模擬。"""
    from qcs.core.model import Experiment, NoiseProfile
    from qcs.core.noise.fake import fake_backend_names, source_for
    from qcs.core.sim import SimRequest, run_simulation
    from qcs.core.templates import TEMPLATES

    names = fake_backend_names()
    if len(names) < 10 or "FakeManilaV2" not in names:
        raise AssertionError(f"假後端名單不對（{len(names)} 個）")
    noise = NoiseProfile(True, 0.0, 0.0, 0.0, source=source_for("FakeManilaV2"))
    exp = Experiment(bases=("Z",), shots=256, seed=7, noise=noise)
    result = run_simulation(
        SimRequest(TEMPLATES.get("bell.phi_plus").build().snapshot(), exp, revision=1)
    )
    counts = result.bases["Z"].noisy_counts
    if sum(counts.values()) != 256:
        raise AssertionError(f"shots 加起來不是 256：{counts}")
    if not {"00", "11"} <= set(counts):
        raise AssertionError(f"雜訊計數怪怪的：{counts}")
    return f"{len(names)} 個假後端；FakeManilaV2 雜訊模擬 {dict(sorted(counts.items()))}"


def check_transpile_view() -> str:
    from qcs.core.sim.transpile_view import (
        TranspileRequest,
        TranspileSetup,
        run_transpile_view,
    )
    from qcs.core.templates import TEMPLATES

    request = TranspileRequest(
        TEMPLATES.get("bell.phi_plus").build().snapshot(),
        TranspileSetup(basis_gates=("cx", "rz", "sx", "x")),
        levels=(0, 1),
    )
    result = run_transpile_view(request)
    if len(result.levels) != 2 or any(level.equivalent is False for level in result.levels):
        raise AssertionError("轉譯結果的等價檢查沒通過")
    return "轉譯檢視核心可以執行，轉譯前後等價"


def check_qasm3_import() -> str:
    """OpenQASM 3 的解析器在執行時才從磁碟載入，打包時最容易漏掉。"""
    from qcs.core.io.qasm import from_qasm, to_qasm3

    source = """OPENQASM 3.0;
include "stdgates.inc";
qubit[2] q;
bit[2] c;
h q[0];
cx q[0], q[1];
c = measure q;
"""
    model = from_qasm(source).model
    gates = [(op.gate, tuple(op.qubits)) for op in model.operations]
    if gates[:2] != [("h", (0,)), ("cx", (0, 1))]:
        raise AssertionError(f"匯入的電路不對：{gates}")
    again = from_qasm(to_qasm3(model)).model
    if [(op.gate, tuple(op.qubits)) for op in again.operations] != gates:
        raise AssertionError("匯出再匯入後，電路和原本不同")
    return f"OpenQASM 3 可以匯入，匯出再匯入後 {len(gates)} 個操作相同"


def check_figure_formats() -> str:
    """matplotlib 存檔時才依格式載入輸出模組，打包時最容易漏掉：每種格式都真的存一張。"""
    from matplotlib.figure import Figure

    from qcs.core.io.latex import to_latex
    from qcs.core.templates import TEMPLATES
    from qcs.core.viz.figures import save_figure

    headers = {"png": b"\x89PNG", "svg": b"<?xml", "pdf": b"%PDF"}
    with tempfile.TemporaryDirectory(prefix="qcs-smoke-figure-") as tmp:
        for fmt, header in headers.items():
            fig = Figure(figsize=(2.0, 1.5))
            fig.add_subplot().plot([0, 1], [0, 1])
            path = Path(tmp) / f"figure.{fmt}"
            save_figure(fig, path, 100)
            if not path.read_bytes().startswith(header):
                raise AssertionError(f"{fmt.upper()} 檔案的內容不對")
        # 需要真的跑無主控台 exe，才能檢查含條件閘的 LaTeX 會不會因缺少標準輸出失敗。
        tex = Path(tmp) / "teleport.tex"
        tex.write_text(to_latex(TEMPLATES.get("teleport").build()), encoding="utf-8")
        source = tex.read_text(encoding="utf-8")
        if not all(token in source for token in (r"\Qcircuit", r"\meter", "If_else")):
            raise AssertionError("量子遙傳電路的 LaTeX 匯出缺少測量或條件操作")
    return "圖片可以存成 PNG、SVG、PDF，含條件操作的電路可以匯出 LaTeX"


def check_plugins(temp_data: Path) -> str:
    """打包版有沒有附 plugins\\：能找到內建的範例外掛，並且真的能啟用。"""
    from qcs.app.paths import AppPaths, program_dir
    from qcs.gui.app import build_context

    paths = AppPaths(program_dir(), temp_data, used_fallback=False)
    paths.ensure_dirs()
    _ctx, host = build_context(paths, gui=False)
    found = {info.id: info for info in host.discover()}
    hello = "com.qcircuitstudio.example-hello"
    wanted = {hello, "com.qcircuitstudio.ibm-quantum"}
    if not wanted <= set(found):
        raise AssertionError(f"找不到內建外掛（{paths.builtin_plugins_dir}）：{sorted(found)}")
    info = host.enable(hello)
    if info.status != "enabled":
        raise AssertionError(f"範例外掛啟用失敗：{info.status} {info.error}")
    host.disable(hello)
    return f"找到 {len(found)} 個外掛，範例外掛可以啟用"


def check_keyring() -> str:
    """只確認 keyring 套件與 Windows 認證管理員的後端載得起來。不讀、不寫任何內容。"""
    import keyring

    backend = keyring.get_keyring()
    name = f"{type(backend).__module__}.{type(backend).__name__}"
    if "fail" in name.lower() or "null" in name.lower():
        raise AssertionError(f"keyring 沒有可用的後端：{name}")
    return f"keyring 後端：{name}"


def _check_bell_workflow(window: MainWindow, folder: Path) -> None:
    """透過正式命令走一次 README 的流程，只有檔案選擇器改用測試路徑。"""
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtGui import QImage

    from qcs.gui.export import ExportOptions, export_figures

    ctx, files = window.ctx, window.files
    if not ctx.run_command("ui.mode.beginner") or not ctx.run_command(
        "template.load.bell.phi_plus"
    ):
        raise AssertionError("無法切換入門模式或載入 Bell 範本")
    if window.workspaces.current != "builtin.beginner":
        raise AssertionError("沒有切到入門工作區")
    snapshot = ctx.document.model.snapshot()
    if [op.gate for op in ctx.document.model.operations] != ["h", "cx"]:
        raise AssertionError("Bell 範本的閘不正確")
    project = folder / "Bell 測試.qcs"
    files.pick_save_path = lambda *_args, **_kwargs: project
    if not files.save():
        raise AssertionError("無法儲存專案")
    if json.loads(project.read_text(encoding="utf-8"))["format_version"] != 8:
        raise AssertionError("一般專案未保留第 8 版相容性")
    files.new()
    files.open(project)
    if ctx.project_path != project or ctx.document.model.snapshot() != snapshot:
        raise AssertionError("重新開啟的電路與儲存前不同")

    if not ctx.run_command("sim.run"):
        raise AssertionError("無法執行模擬")
    if ctx.results.running:
        loop = QEventLoop()
        disconnect = ctx.results.run_state_changed.connect(
            lambda: loop.quit() if not ctx.results.running else None
        )
        try:
            QTimer.singleShot(120_000, loop, loop.quit)
            loop.exec()
        finally:
            disconnect()
    if ctx.result_state() != "valid":
        raise AssertionError(f"模擬未完成或結果失效（{ctx.result_state()}）")
    result = ctx.results.result
    counts = result.bases["Z"].ideal_counts
    if set(counts) != {"00", "11"} or sum(counts.values()) != result.shots:
        raise AssertionError(f"開檔後理想計數不對：{counts}")
    _check_bell_bars(window, "prob")
    _check_script_export(window, folder)
    figures = export_figures(ctx, ExportOptions(("circuit_own", "hist_z"), dpi=96, folder=folder))
    if len(figures) != 2 or any(QImage(str(path)).isNull() for path in figures):
        raise AssertionError("電路或直方圖的 PNG 無法讀回")
    if not ctx.run_command("ui.mode.research") or ctx.document.model.snapshot() != snapshot:
        raise AssertionError("切回完整模式時電路沒有保留")
    _check_bell_bars(window, "counts")


def _check_bell_bars(window: MainWindow, mode: str) -> None:
    """直接檢查面板。匯出的 PNG 正確時，少位元電路在面板裡仍可能顯示成點圖。"""
    from PySide6.QtWidgets import QApplication

    window.docking.show_panel("results.histogram")
    QApplication.processEvents()
    panel = window.docking.docks["results.histogram"].widget()
    if not panel.isVisible() or panel.mode_control.value != mode:
        raise AssertionError(f"機率直方圖未顯示預期的單位 {mode}")
    panel.figure.canvas.draw()
    ax = panel.figure.figure.axes[0]
    states = ["00", "01", "10", "11"]
    if ax.collections or [t.get_text() for t in ax.get_xticklabels()] != states:
        raise AssertionError("Bell 直方圖沒有依照測量結果排列長條")
    result = window.ctx.results.result
    basis = result.bases["Z"]
    groups = [basis.ideal_counts]
    if basis.noisy_counts is not None:
        groups.append(basis.noisy_counts)
    divisor = result.shots if mode == "prob" else 1
    for bars, group in zip(ax.containers, groups, strict=True):
        expected = [group.get(state[::-1], 0) / divisor for state in states]
        if bars.orientation != "vertical" or list(bars.datavalues) != expected:
            raise AssertionError("Bell 直方圖的長條方向或數值有誤")


def _check_script_export(window: MainWindow, folder: Path) -> None:
    """檢查打包版的套件版本與剛執行的結果一致，目標電腦不必安裝 Python。"""
    from qcs.core.io.run_record import HASH_LENGTH

    result = window.ctx.results.result
    path = folder / "Bell 完整腳本.py"
    window.files.pick_save_path = lambda *_args, **_kwargs: path
    if not window.ctx.run_command("file.export_script") or not path.is_file():
        raise AssertionError("無法另存完整腳本")
    script = path.read_text(encoding="utf-8")
    compile(script, path, "exec")
    for name in ("qiskit", "qiskit-aer"):
        version = _version(name)
        if result.versions.get(name) != version or f"{name}=={version}" not in script:
            raise AssertionError(f"執行紀錄或腳本的 {name} 版本不符")
    if not result.config_hash or result.config_hash[:HASH_LENGTH] not in script:
        raise AssertionError("腳本沒有附上這次執行的設定指紋")
    if f"SEED = {result.seed}\n" not in script or f"SHOTS = {result.shots}\n" not in script:
        raise AssertionError("腳本與實際的種子或取樣次數不符")


def _check_mps_project(window: MainWindow, folder: Path) -> None:
    """透過模型面板跨過第 8 版的邊界，再用開回來的模型檢查 Aer MPS。"""
    from qcs.app.physics_model import model_of
    from qcs.core.physics.mps import evolve_mps

    window.docking.show_panel("physics.model")
    panel = window.docking.docks["physics.model"].widget()
    panel.method.setCurrentIndex(panel.method.findData("mps"))
    panel.qubits.setValue(17)
    panel.h.setValue(0.71)
    path = folder / "MPS 測試.qcs"
    files = window.files
    files.pick_save_path = lambda *_args, **_kwargs: path
    if not window.ctx.document.dirty or not files.save_as():
        raise AssertionError("大型模型的修改沒有儲存")
    if json.loads(path.read_text(encoding="utf-8"))["format_version"] != 9:
        raise AssertionError("大型模型需要第 9 版格式")
    files.new()
    files.open(path)
    spec = model_of(window.ctx).spec
    if spec is None or spec.qubits != 17 or spec.h != 0.71 or panel.qubits.value() != 17:
        raise AssertionError("大型模型重新開啟後與原本不同")
    result = evolve_mps(spec, [0.0, 0.1], initial="1" + "0" * 16, steps=2)
    if abs(result.magnetization_z[0] - 15 / 17) > 1e-10 or not -1 <= result.site_z[1, 0] < 0:
        raise AssertionError("MPS 的磁化或 q0 局域期望值異常")


def check_main_window(temp_data: Path) -> str:
    """離屏（offscreen）建立完整的主視窗：所有面板都建得起來、主題套得上、Bell 範本載得進去。"""
    from PySide6.QtWidgets import QApplication

    from qcs.app.paths import AppPaths, program_dir
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context
    from qcs.gui.builtin import PANELS
    from qcs.gui.main_window import MainWindow
    from qcs.gui.theme.engine import ThemeEngine

    app = QApplication.instance() or QApplication(sys.argv[:1])
    paths = AppPaths(program_dir(), temp_data, used_fallback=False)
    ctx, host = build_context(paths, gui=True)
    load_user_data(ctx)
    theme = ThemeEngine(app, ctx, watch=False)
    theme.apply()
    host.discover()
    host.load_all()
    window = MainWindow(ctx, restore_layout=False)
    try:
        window.show()
        app.processEvents()
        window.show_engine_versions()
        if not ctx.qiskit_ready:
            raise AssertionError("主視窗未收到引擎就緒通知")
        missing = [pid for pid, *_ in PANELS if pid not in window.docking.docks]
        if missing:
            raise AssertionError(f"這些面板沒建出來：{missing}")
        if not theme.stylesheet:
            raise AssertionError("樣式表是空的")
        _check_bell_workflow(window, temp_data)
        _check_mps_project(window, temp_data)
        return (
            f"{len(PANELS)} 個面板，Bell 範本、.qcs 第 8／9 版、MPS、模擬、"
            "機率與計數長條圖、執行紀錄與腳本、PNG 匯出與模式切換通過"
        )
    finally:
        window.files.prompt_unsaved = lambda: "discard"
        window.close()
        theme.shutdown()
        app.processEvents()


def _run(name: str, check: Check, results: list[dict[str, Any]]) -> None:
    start = time.perf_counter()
    try:
        detail, ok = check(), True
    except BaseException as exc:  # 一項失敗不能擋住其他項
        detail, ok = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}", False
    elapsed = round(time.perf_counter() - start, 2)
    results.append({"name": name, "ok": ok, "detail": detail, "seconds": elapsed})
    print(
        f"[{'通過' if ok else '失敗'}] {name}（{elapsed} 秒）：{detail.splitlines()[0]}", flush=True
    )


def run_smoke(out: Path | None = None) -> int:
    """跑完所有檢查，回傳結束代碼（0＝全部通過）。"""
    # 離屏：不需要真的顯示視窗，也不會在使用者桌面閃一下
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    for stream in (sys.stdout, sys.stderr):  # 主控台預設編碼不是 UTF-8 時，中文會變亂碼
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="qcs-smoke-") as tmp:
        data = Path(tmp) / "data"
        checks: list[tuple[str, Check]] = [
            ("版本", check_versions),
            ("啟動與引擎載入", check_startup),
            ("Bell 模擬（Aer 與解析值）", check_bell_simulation),
            ("工作行程（spawn）", check_worker_process),
            ("資源檔（語言、主題、樣式）", check_resources),
            ("假後端與雜訊模擬", check_fake_backend),
            ("轉譯檢視核心", check_transpile_view),
            ("OpenQASM 3 匯入", check_qasm3_import),
            ("圖片匯出格式", check_figure_formats),
            ("外掛探索與啟用", lambda: check_plugins(data)),
            ("keyring 後端", check_keyring),
            ("主視窗與面板", lambda: check_main_window(data)),
        ]
        for name, check in checks:
            _run(name, check, results)
    failed = [r["name"] for r in results if not r["ok"]]
    report = {
        "frozen": bool(getattr(sys, "frozen", False)),
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "ok": not failed,
        "failed": failed,
        "checks": results,
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("冒煙測試：全部通過" if not failed else f"冒煙測試：失敗 {failed}", flush=True)
    return 0 if not failed else 1
