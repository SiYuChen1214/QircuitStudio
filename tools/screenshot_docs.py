r"""補文件（docs\使用說明.md）裡「待補」的截圖，存到 docs\screenshots。

用法（在專案資料夾。Windows 離屏擷取時，將 QT_QPA_FONTDIR 設為 C:/Windows/Fonts）：

    .venv\Scripts\python.exe tools\screenshot_docs.py            # 全部
    .venv\Scripts\python.exe tools\screenshot_docs.py advanced info   # 只做這幾張
    .venv\Scripts\python.exe tools\screenshot_docs.py beginner        # 首次啟動與兩種介面

和 tools\screenshot.py（一次一個階段）不同：這支一個畫面一個函式，個別失敗不影響其他張。
用「暫存的 data\」（不碰你的設定），外掛從專案的 plugins\ 找；IBM 的 keyring 換成記憶體版
（示範模式不需要帳號，也不該去讀你真正的認證管理員）。
"""

from __future__ import annotations

import random
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QApplication, QMessageBox

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "screenshots"

IBM = "com.qcircuitstudio.ibm-quantum"
SAMPLER = "com.qcircuitstudio.example-basic-sampler"
QUIRK = "com.qcircuitstudio.example-quirk-export"


class MemoryKeyring:
    """記憶體版的 keyring（和測試用的一樣）：截圖時不碰真正的 Windows 認證管理員。"""

    class PasswordDeleteError(Exception):
        pass

    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}

    def get_password(self, service, account):
        return self.data.get((service, account))

    def set_password(self, service, account, password):
        self.data[(service, account)] = password

    def delete_password(self, service, account):
        if (service, account) not in self.data:
            raise self.PasswordDeleteError("not found")
        del self.data[(service, account)]


@dataclass
class Env:
    app: QApplication
    ctx: Any
    host: Any
    window: Any


def pump(app: QApplication, seconds: float = 0.4) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def wait_until(env: Env, cond: Callable[[], bool], timeout: float = 120.0, what: str = "") -> None:
    end = time.time() + timeout
    while not cond():
        if time.time() > end:
            raise TimeoutError(f"等太久了：{what}")
        env.app.processEvents()
        time.sleep(0.03)


def boot(*, empty: bool = False) -> Env:
    from qcs.app.paths import AppPaths
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context
    from qcs.gui.early import prepare_application
    from qcs.gui.main_window import MainWindow
    from qcs.gui.qt_language import translate_qt
    from qcs.gui.theme.engine import ThemeEngine
    from tests.preset import apply_bell_noise_preset

    sys.modules["keyring"] = MemoryKeyring()  # type: ignore[assignment]
    data = Path(tempfile.mkdtemp(prefix="qcs-shots-")) / "data"
    paths = AppPaths(ROOT, data, used_fallback=False)  # 外掛用專案的 plugins\，設定放暫存
    paths.ensure_dirs()
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    prepare_application()
    ctx, host = build_context(paths, gui=True)
    load_user_data(ctx)
    translate_qt(app, ctx.catalog.language)
    ThemeEngine(app, ctx, watch=False).apply()
    host.discover()
    host.load_all()
    window = MainWindow(ctx, restore_layout=False)
    window.resize(1360, 820)
    window.show()
    window.show_engine_versions()
    env = Env(app, ctx, host, window)
    if empty:
        return env
    apply_bell_noise_preset(ctx)
    ctx.run_command("sim.run")
    wait_until(env, lambda: ctx.results.result is not None, 120, "第一次模擬")
    pump(app, 1.0)
    return env


def show_panel(env: Env, panel_id: str) -> Any:
    dock = env.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.raise_()
    pump(env.app, 0.5)
    return dock.widget()


def float_panel(env: Env, panel_id: str, size: tuple[int, int] = (1100, 720)) -> Any:
    """把面板浮動出來、放大到舒適的尺寸，回傳面板本身的 widget。

    只截面板、不截整個主視窗：主視窗的版面（功能區多高、結果區多大）會隨介面改版而變，
    整個視窗的截圖很快就過時；面板自己的樣子才是文件要講的。"""
    dock = env.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.setFloating()
    container = dock.floatingDockContainer()
    container.resize(*size)
    container.move(40, 40)
    container.show()
    pump(env.app, 0.8)
    return dock.widget()


def save(widget: Any, name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    pixmap = widget.grab()
    if pixmap.isNull() or pixmap.width() < 50:
        raise RuntimeError(f"{name} 抓到空白")
    if not pixmap.save(str(OUT / name)):
        raise OSError(f"無法儲存截圖 {name}")
    print(f"  已存：{name}（{pixmap.width()}×{pixmap.height()}）")


# ── 每一張圖 ───────────────────────────────────────────────
def beginner(env: Env) -> None:
    """示範入門模式與同一個 Bell 電路在完整模式的結果。"""
    from qcs.gui.dialogs.first_run import FirstRunDialog

    env.ctx.settings.set("appearance.motion", "off")
    dialog = FirstRunDialog(env.ctx, env.window)
    dialog.open()
    pump(env.app)
    save(dialog, "choose-interface.png")
    dialog.reject()
    env.ctx.run_command("ui.mode.beginner")
    show_panel(env, "results.histogram")
    pump(env.app, 1.0)
    save(env.window, "beginner-bell.png")
    env.ctx.selection.set({env.ctx.document.model.operations[-1].id})
    env.ctx.run_command("view.toggle_gate_matrices")
    pump(env.app)
    save(env.window.docking.docks["gate.inspector"].widget(), "beginner-matrix.png")
    env.ctx.selection.set(set())
    env.ctx.run_command("view.toggle_gate_matrices")
    env.ctx.run_command("ui.mode.research")
    show_panel(env, "results.histogram")
    pump(env.app, 1.0)
    save(env.window, "full-bell-light.png")
    env.ctx.settings.set("appearance.theme", "studio-dark")
    pump(env.app, 1.0)
    save(env.window, "full-bell-dark.png")
    env.ctx.settings.set("appearance.theme", "studio-light")
    env.ctx.run_command("ui.mode.beginner")
    panel = float_panel(env, "results.statevector", (1024, 600))
    pump(env.app, 0.7)
    save(panel, "beginner-probabilities.png")


def advanced(env: Env) -> None:
    panel = float_panel(env, "results.advanced")
    for kind, name in (("qsphere", "phase4-advanced.png"), ("city", "phase4-advanced-city.png")):
        panel.set_kind(kind)
        pump(env.app, 2.0)
        save(panel, name)


def info(env: Env) -> None:
    panel = float_panel(env, "results.info", (900, 900))
    panel.source.set_value("noisy")  # 文件講的是作業雜訊的數字（含雜訊的態）
    panel.refresh()  # 用程式切換不會觸發重畫（只有使用者按按鈕才會）
    pump(env.app, 3.0)
    save(panel, "phase4-info.png")


def run_record(env: Env) -> None:
    """數值分頁下方的執行紀錄，以及程式碼面板的「另存 .py」。"""
    env.ctx.run_command("ui.mode.research")
    panel = float_panel(env, "results.numbers", (900, 620))
    save(panel, "run-record.png")
    code = float_panel(env, "code.view", (900, 560))
    code.tabs.setCurrentWidget(code.qiskit_edit)
    pump(env.app, 1.5)  # 等切換分頁的淡出結束，不然上一頁的字會殘留在圖裡
    save(code, "code-script.png")


def noise_panel_shot(env: Env) -> None:
    from qcs.core.model.experiment import NoiseRule
    from qcs.gui.panels import noise_panel

    noise_panel.set_rules(
        env.ctx,
        [
            NoiseRule.make("amplitude_damping", gamma=0.1),
            NoiseRule.make("bit_flip", p=0.02),
        ],
    )
    panel = float_panel(env, "noise.editor", (700, 900))
    pump(env.app, 1.0)
    save(panel, "phase5-noise-panel.png")
    noise_panel.set_rules(env.ctx, [])


def fake_backend(env: Env) -> None:
    from qcs.gui.panels import noise_panel

    show_panel(env, "noise.editor")
    dialog = noise_panel.pick_fake_backend(env.ctx, env.window)
    pump(env.app, 1.0)
    dialog.search.setText("manila")
    dialog.list.setCurrentRow(dialog.names.index("FakeManilaV2"))
    pump(env.app, 0.6)
    save(dialog, "phase5-fake-backend.png")
    dialog.reject()


def mitigation(env: Env) -> None:
    env.ctx.settings.set("sim.mitigate_readout", True)
    panel = float_panel(env, "results.histogram", (1000, 700))
    pump(env.app, 3.0)
    save(panel, "phase5-mitigation.png")
    env.ctx.settings.set("sim.mitigate_readout", False)


def compare(env: Env) -> None:
    panel = float_panel(env, "results.compare", (1100, 800))
    before = panel._result
    if not panel.run():
        raise RuntimeError("比較面板不能執行")
    wait_until(env, lambda: not panel.running and panel._result is not before, 120, "比較")
    pump(env.app, 1.5)
    save(panel, "phase5-compare.png")


def scan(env: Env) -> None:
    panel = float_panel(env, "results.scan", (1100, 800))
    panel.axis_box.setCurrentIndex(panel._axes.index(("noise", "p2")))
    panel.points.setValue(11)
    before = panel._result
    if not panel.run():
        raise RuntimeError(panel.note.text())
    wait_until(env, lambda: not panel.running and panel._result is not before, 120, "掃描")
    pump(env.app, 1.5)
    save(panel, "phase5-scan.png")


def transpile(env: Env) -> None:
    panel = float_panel(env, "results.transpile", (1200, 850))
    panel.use_backend("FakeManilaV2")
    pump(env.app, 0.5)
    wait_until(env, lambda: not panel.running, 60, "轉譯")
    pump(env.app, 1.5)
    save(panel, "phase6-transpile.png")


def export_dialog(env: Env) -> None:
    from qcs.gui.dialogs.export_dialog import ExportDialog

    dialog = ExportDialog(env.ctx, env.window)
    # 預設位置是使用者的桌面。這裡不顯示這台電腦真正的路徑（也不是桌面），換成一般的樣子
    dialog.folder.setText(r"C:\Users\你的名字\Desktop")
    dialog.show()
    pump(env.app, 1.0)
    save(dialog, "export-figures.png")
    dialog.close()


def plugin_backend(env: Env) -> None:
    if env.host.enable(SAMPLER).status != "enabled":
        raise RuntimeError("取樣後端範例外掛沒有啟用成功")
    card = show_panel(env, "experiment.card")
    pump(env.app, 1.0)
    save(card, "phase6-plugin-backend.png")
    env.host.disable(SAMPLER)


def plugin_export(env: Env) -> None:
    if env.host.enable(QUIRK).status != "enabled":
        raise RuntimeError("Quirk 匯出範例外掛沒有啟用成功")
    env.ctx.run_command("view.command_palette")
    pump(env.app, 0.4)
    palette = env.window._palette
    palette.input.setText("匯出")
    pump(env.app, 0.6)
    save(palette, "phase6-plugin-export.png")
    palette.close()
    env.host.disable(QUIRK)


def ibm_demo(env: Env) -> None:
    if env.host.enable(IBM).status != "enabled":
        raise RuntimeError("IBM Quantum 外掛沒有啟用成功")
    panel = float_panel(env, f"{IBM}.panel", (1100, 900))
    panel.demo.setChecked(True)
    if not panel.load_backends():
        raise RuntimeError("示範模式載入後端清單失敗")
    wait_until(env, lambda: not panel.busy, 60, "載入後端")
    panel.backend.setCurrentIndex(panel.backend.findData("FakeManilaV2"))
    pump(env.app, 0.4)
    if not panel.submit():
        raise RuntimeError(panel.note.text())
    wait_until(env, lambda: panel.table.rowCount() >= 1 and not panel.busy, 90, "示範送出")
    panel.table.selectRow(0)
    wait_until(env, lambda: not panel.busy, 90, "比較")
    pump(env.app, 2.5)
    save(panel, "phase7-ibm-demo.png")
    env.host.disable(IBM)


def autosave_restore(env: Env) -> None:
    """啟動時的「找到自動儲存的電路」視窗。它平常是 exec() 阻塞的，這裡改成只截圖不顯示。"""
    from qcs.app.recovery import RecoveryStore
    from qcs.gui.autosave import AutosaveController

    store = RecoveryStore(Path(tempfile.mkdtemp(prefix="qcs-shots-recovery-")))
    store.write(env.ctx)
    info = store.read()
    controller = AutosaveController(env.window, env.ctx, store)
    shown: list[Any] = []
    original = QMessageBox.exec

    def capture(box: QMessageBox) -> int:
        box.show()
        pump(env.app, 0.5)
        save(box, "autosave-restore.png")
        shown.append(box)
        return 0

    QMessageBox.exec = capture  # type: ignore[method-assign]
    try:
        controller.prompt_restore(info)
    finally:
        QMessageBox.exec = original  # type: ignore[method-assign]
    for box in shown:
        box.close()


def _inspector(env: Env) -> Any:
    panel = float_panel(env, "results.steps", (1100, 640))
    insp = panel.insp
    wait_until(
        env,
        lambda: insp.status == "ready" and insp.timeline is not None and insp.timeline.has_noisy,
        90,
        "逐步時間軸",
    )
    return panel


def _show_page(env: Env, panel: Any, page: str) -> None:
    panel.page_control.set_value(page)
    panel._page_changed(page)
    pump(env.app, 0.6)


def step_overview(env: Env) -> None:
    """前／後（README 也用這張）：Bell 電路的 CNOT 之後，指標頁。"""
    panel = _inspector(env)
    env.ctx.run_command("inspect.mode_before_after")
    env.ctx.run_command("inspect.step_end")
    _show_page(env, panel, "metrics")
    pump(env.app, 1.5)
    save(panel, "step-inspector.png")


def step_phase(env: Env) -> None:
    """相位頁：在 Bell 態後面加一個 S，|11⟩ 的相位是 π/2，轉盤才看得出角度。"""
    from qcs.app.edits import AddOperation

    env.ctx.document.execute(AddOperation("s", (1,)))
    panel = _inspector(env)
    env.ctx.run_command("inspect.mode_before_after")
    env.ctx.run_command("inspect.step_end")
    _show_page(env, panel, "phase")
    panel.phase_table.selectRow(panel.phase_table.rowCount() - 1)
    pump(env.app, 1.5)
    save(panel, "step-inspector-phase.png")
    env.ctx.run_command("edit.undo")


def step_pinned(env: Env) -> None:
    """固定基準（階段 5f）：基準＝初始態 |00⟩，游標＝Bell 態，指標頁。"""
    panel = _inspector(env)
    env.ctx.run_command("inspect.step_reset")
    env.ctx.run_command("inspect.pin_base")
    env.ctx.run_command("inspect.step_end")
    _show_page(env, panel, "metrics")
    pump(env.app, 1.5)
    save(panel, "step-inspector-pinned.png")


def step_entangle(env: Env) -> None:
    """糾纏頁（階段 5f）：Bell 電路、作業雜訊，理想與含雜訊兩條子系統熵曲線。"""
    panel = _inspector(env)
    env.ctx.run_command("inspect.mode_before_after")
    env.ctx.run_command("inspect.curve_entropy")
    env.ctx.run_command("inspect.step_end")
    _show_page(env, panel, "entangle")
    wait_until(env, panel.insp.curve_ready, 90, "糾纏曲線")
    _show_page(env, panel, "entangle")
    pump(env.app, 1.5)
    save(panel, "step-inspector-entangle.png")


def step_checks(env: Env) -> None:
    """檢查頁（階段 5f 第 2 批）：一個條件斷點、一個閘斷點、一個過和一個失敗的斷言。"""
    from qcs.core.inspector import checks

    panel = _inspector(env)
    insp = panel.insp
    env.ctx.run_command("inspect.mode_before_after")
    insp.add_condition("P(|11⟩) > 0.4")
    insp.set_step(1)
    insp.toggle_gate_breakpoint()
    bell_text = r"\frac{1}{\sqrt{2}}(|00\rangle+|11\rangle)"
    insp.add_assertion(2, checks.EXPECTED_TEXT, bell_text)
    insp.add_assertion(1, checks.EXPECTED_TEXT, bell_text)
    insp.set_step(0)
    insp.set_playing(True)
    for _ in range(3):  # 播放到條件第一次成立的那一步，會自己停下
        insp.tick()
    _show_page(env, panel, "checks")
    pump(env.app, 1.5)
    save(panel, "step-inspector-checks.png")


def step_optimize(env: Env) -> None:
    """最佳化頁（階段 5f 第 3 批）：兩組可抵消、一組可合併，點一列時畫布上那兩個閘被選取。"""
    from qcs.app.edits import AddOperation

    panel = _inspector(env)
    extra = (
        ("h", (0,), None), ("h", (0,), None), ("rz", (1,), ("0.25",)), ("rz", (1,), ("pi/4",)),
        ("s", (0,), None), ("sdg", (0,), None), ("cx", (0, 1), None),
    )  # fmt: skip
    for gate, qubits, params in extra:
        env.ctx.document.execute(AddOperation(gate, qubits, params=params))
    pump(env.app, 1.0)
    _show_page(env, panel, "optimize")
    panel.optimize_page.table.selectRow(1)
    pump(env.app, 1.5)
    save(panel, "step-inspector-optimize.png")
    for _ in extra:  # 還原成 Bell 電路，後面的圖才不會多出這些閘
        env.ctx.run_command("edit.undo")


def snippets(env: Env) -> None:
    """樣式片段管理頁：已套用、已套用有提醒、有問題已略過、已關閉四種狀態。"""
    engine = env.ctx.services["theme"]
    engine.snippets_dir.mkdir(parents=True, exist_ok=True)
    files = {
        "10-headings.qss": 'QLabel[qcsRole="heading"] { color: {{color.accent-text}}; }',
        "20-segments.qss": 'QPushButton[qcsRole="segment"] { font-weight: 600; }',
        "30-gates.tokens.json": '{"radius.gate": 4}',
        "40-broken.qss": "QLabel { color: red;",
        "50-typo.qss": "QLabel { colour: red; }",
        "60-unused.qss": "QPushButton { font-weight: 600; }",
    }
    for name, text in files.items():
        (engine.snippets_dir / name).write_text(text, encoding="utf-8")
        engine.set_snippet_enabled(name, name != "60-unused.qss")
    env.ctx.run_command("settings.snippets")
    dialog = env.ctx.services["snippets_dialog"]
    dialog.reload()
    dialog.message.clear()
    dialog.select("40-broken.qss")
    pump(env.app, 1.0)
    save(dialog, "phase3b-snippets-manager.png")
    dialog.reject()
    engine.disable_all_snippets()


def mps_notice(env: Env) -> None:
    """取樣失真提示：14 個位元的隨機電路，糾纏超過 Aer MPS 的鍵維度上限。會換掉電路，所以排在最後。"""
    from qcs.core.model.circuit import CircuitModel
    from qcs.core.sim.backends import MPS_BACKEND

    rng = random.Random(1)
    model = CircuitModel(num_qubits=14)
    for _ in range(6):
        order = rng.sample(range(14), 14)
        for q in order:
            angles = tuple(f"{rng.uniform(0, 6.28):.3f}" for _ in range(3))
            model.operations.append(model.new_operation("u", (q,), angles))
        for pair in zip(order[::2], order[1::2], strict=True):
            model.operations.append(model.new_operation("cx", pair))
    env.ctx.run_command("ui.mode.research")
    env.ctx.settings.set("sim.backend", MPS_BACKEND)
    env.ctx.settings.set("sim.shots", 64)  # 含雜訊的 MPS 每次取樣都要重新演化，次數少一點才不用等
    env.ctx.document.load(model.snapshot())
    env.ctx.run_command("sim.run")
    wait_until(env, lambda: env.ctx.result_state() == "valid", 120, "MPS 取樣")
    panel = float_panel(env, "results.histogram", (900, 760))
    if panel.mps_notice.isHidden():
        raise RuntimeError("這次取樣沒有失真提示")
    pump(env.app, 1.0)
    save(panel, "mps-notice.png")


SHOTS: dict[str, Callable[[Env], None]] = {
    "advanced": advanced,
    "info": info,
    "run_record": run_record,
    "noise": noise_panel_shot,
    "fake_backend": fake_backend,
    "mitigation": mitigation,
    "compare": compare,
    "scan": scan,
    "transpile": transpile,
    "export": export_dialog,
    "plugin_backend": plugin_backend,
    "plugin_export": plugin_export,
    "ibm_demo": ibm_demo,
    "autosave": autosave_restore,
    "snippets": snippets,
    "step_overview": step_overview,
    "step_phase": step_phase,
    "step_pinned": step_pinned,
    "step_entangle": step_entangle,
    "step_checks": step_checks,
    "step_optimize": step_optimize,
    "beginner": beginner,
    "mps_notice": mps_notice,
}


def main(names: list[str]) -> int:
    unknown = [n for n in names if n not in SHOTS]
    if unknown:
        print("不認得的名稱：", unknown, "；可用：", ", ".join(SHOTS))
        return 2
    env = boot()
    failed: list[str] = []
    for name in names or list(SHOTS):
        print(f"[{name}]")
        try:
            SHOTS[name](env)
        except BaseException:  # 一張失敗不能擋住其他張
            failed.append(name)
            traceback.print_exc()
    env.window.files.prompt_unsaved = lambda: "discard"
    env.window.close()
    print("失敗：", failed or "無")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
