"""啟動的前半段：啟動畫面要在匯入重型套件之前就顯示，而且任何壞掉的設定都不能擋住它。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QColor

from qcs.app.paths import AppPaths, resolve_paths
from qcs.app.style.themes import BUILTIN_THEMES
from qcs.app.style.tokens import build_tokens
from qcs.gui.early import _read_values, splash_tokens
from qcs.gui.splash import SPLASH_H, SPLASH_W, Splash, draw_splash

pytestmark = pytest.mark.gui

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def isolated(tmp_path: Path) -> AppPaths:
    return resolve_paths(program=tmp_path)


def write_settings(paths: AppPaths, values: dict) -> None:
    paths.data.mkdir(parents=True, exist_ok=True)
    paths.settings_file.write_text(json.dumps({"values": values}), encoding="utf-8")


def test_early_module_does_not_import_the_heavy_packages() -> None:
    """這是整個設計的重點：匯入前半段只花約 0.2 秒、不碰 qiskit／matplotlib／numpy。
    （在另一個行程裡測：目前行程的 sys.modules 早就被其他測試弄髒了。）"""
    code = (
        "import sys, qcs.gui.early\n"
        "heavy = [m for m in ('qiskit', 'qiskit_aer', 'qiskit_ibm_runtime', 'matplotlib', 'numpy')"
        " if m in sys.modules]\n"
        "print('HEAVY:' + ','.join(heavy))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env={"PYTHONPATH": str(ROOT), "SYSTEMROOT": "C:\\Windows", "PATH": ""},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.stdout.strip() == "HEAVY:", out.stdout + out.stderr


def test_splash_tokens_follow_the_theme_and_accent_in_settings(isolated) -> None:
    write_settings(isolated, {"appearance.theme": "dark", "appearance.accent": "#ff0000"})
    dark = splash_tokens(isolated, _read_values(isolated.settings_file))
    write_settings(isolated, {"appearance.theme": "light"})
    light = splash_tokens(isolated, _read_values(isolated.settings_file))
    assert dark["mode"] == "dark" and light["mode"] == "light"
    assert dark["color.card"] != light["color.card"]
    assert dark["color.accent"] != light["color.accent"]  # 指定的強調色有影響


@pytest.mark.parametrize("theme", ["dark", "clay-light"])
def test_splash_ignores_saved_manual_accent_only_when_following(isolated, theme) -> None:
    values = {"appearance.theme": theme}
    original = splash_tokens(isolated, values)
    values.update({"appearance.accent": "#13579b", "appearance.accent_mode": "theme"})
    assert splash_tokens(isolated, values) == original
    values["appearance.accent_mode"] = "manual"
    # 深色主題會調整過暗的強調色，應比對調整後的填色。
    expected = build_tokens(BUILTIN_THEMES[theme].mode, "#13579b")["color.accent"]
    assert expected != original["color.accent"]
    assert splash_tokens(isolated, values)["color.accent"] == expected


def test_splash_tokens_read_user_themes_by_id_not_by_file_name(isolated) -> None:
    isolated.themes_dir.mkdir(parents=True, exist_ok=True)
    theme = {"id": "ocean", "title": "海洋", "base": "dark", "tokens": {"color.card": "#112233"}}
    (isolated.themes_dir / "whatever-name.json").write_text(json.dumps(theme), encoding="utf-8")
    write_settings(isolated, {"appearance.theme": "ocean"})
    tokens = splash_tokens(isolated, _read_values(isolated.settings_file))
    assert tokens["color.card"] == "#112233" and tokens["mode"] == "dark"


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json",
        "[]",
        '{"values": 3}',
        '{"values": {"appearance.theme": 5, "appearance.accent": [1]}}',
    ],
)
def test_broken_settings_never_block_the_splash(isolated, content: str) -> None:
    isolated.data.mkdir(parents=True, exist_ok=True)
    isolated.settings_file.write_text(content, encoding="utf-8")
    tokens = splash_tokens(isolated, _read_values(isolated.settings_file))
    assert tokens["mode"] in ("light", "dark")  # 退回預設主題，不丟例外


def test_missing_settings_and_unknown_theme_fall_back_to_the_default(isolated) -> None:
    assert _read_values(isolated.settings_file) == {}
    write_settings(isolated, {"appearance.theme": "no-such-theme"})
    tokens = splash_tokens(isolated, _read_values(isolated.settings_file))
    assert tokens["mode"] == "light"


def test_splash_widget_api_matches_what_startup_uses(qapp, isolated) -> None:
    tokens = splash_tokens(isolated, {})
    splash = draw_splash(tokens, "Qircuit Studio", "量子電路編輯與模擬")
    assert isinstance(splash, Splash)
    assert (splash.width(), splash.height()) == (SPLASH_W, SPLASH_H)
    assert not splash.pixmap().isNull()
    splash.showMessage("載入外掛…", color=QColor("#888888"))
    assert splash.message() == "載入外掛…"
    splash.show()
    qapp.processEvents()
    assert splash.isVisible()
    splash.finish(None)
    assert not splash.isVisible()
    splash.deleteLater()


# ── 啟動各階段的耗時（日誌）──────────────────────────────
def test_the_timeline_text_shows_each_phase_and_the_total() -> None:
    from qcs.gui.early import timeline_text

    text = timeline_text(
        {"splash": 0.4, "imports": 2.7, "theme": 3.2, "plugins": 3.25, "window": 4.3, "shown": 4.6}
    )
    # 每段是自己花的秒數（累計值相減），最後是總共
    assert (
        text
        == "啟動畫面 0.40 · 匯入套件 2.30 · 設定與主題 0.50 · 外掛 0.05 · 建立主視窗 1.05 · 顯示視窗 0.30 · 共 4.60"
    )


def test_missing_phases_are_skipped_and_an_empty_timeline_still_reads() -> None:
    from qcs.gui.early import timeline_text

    assert timeline_text({"splash": 0.5, "shown": 2.0}) == "啟動畫面 0.50 · 顯示視窗 1.50 · 共 2.00"
    assert timeline_text({}) == "共 0.00"


def test_marks_accumulate_from_t0(isolated) -> None:
    import time

    from qcs.gui.early import EarlyStart

    early = EarlyStart(isolated, None, None, None, False, t0=time.perf_counter() - 1.0)
    early.mark("splash")
    assert 1.0 <= early.marks["splash"] < 3.0
    assert early.timeline_text().startswith("啟動畫面 1.")


# ── 啟動畫面改版：真實的階段進度、圓角、字標、電路背景、淡出、失敗狀態 ────────
def make(isolated, name="Qircuit Studio"):
    return draw_splash(splash_tokens(isolated, {}), name, "量子電路編輯與模擬")


def test_splash_is_720_by_360_with_transparent_rounded_corners(qapp, isolated) -> None:
    splash = make(isolated)
    assert (SPLASH_W, SPLASH_H) == (720, 360)
    image = splash.pixmap().toImage()
    assert image.pixelColor(0, 0).alpha() == 0  # 四個角是透明的（圓角）
    center = image.pixelColor(image.width() // 2, image.height() // 2)
    assert center.alpha() == 255
    splash.deleteLater()


def test_splash_progress_only_moves_forward_through_real_stages(qapp, isolated) -> None:
    from qcs.gui.splash import STAGES

    splash = make(isolated)
    assert splash.progress() == 0.0
    seen = []
    for stage in STAGES:
        splash.set_stage(stage, f"階段 {stage}")
        seen.append(splash.progress())
        assert splash.message() == f"階段 {stage}"
    assert seen == sorted(seen) and seen[-1] == 1.0
    splash.set_stage("qiskit")  # 回頭的階段不會讓進度條倒退
    assert splash.progress() == 1.0
    splash.deleteLater()


def test_stage_milestones_are_ordered_and_match_the_startup_steps() -> None:
    from qcs.gui.early import PRELOAD_STEPS
    from qcs.gui.splash import STAGES

    values = list(STAGES.values())
    assert values == sorted(values) and 0 < values[0] < 0.1 and values[-1] == 1.0
    # 預載的每一步都有對應的里程碑，而且順序一致
    keys = list(STAGES)
    stages = [step[0] for step in PRELOAD_STEPS]
    assert stages == [key for key in keys if key in stages]
    assert "plots" not in stages  # pyplot 只在需要輸出圖時才載入


def test_circuit_background_assembles_as_the_startup_progresses(qapp, isolated) -> None:
    from qcs.gui.splash import CIRCUIT_STEPS, STAGES

    splash = make(isolated)
    assert splash.visible_circuit_layers() == 1  # 還沒開始：只有量子線與格線，一個閘都還沒有
    counts = []
    for stage in STAGES:
        splash.set_stage(stage)
        counts.append(splash.visible_circuit_layers())
    assert counts == sorted(counts)
    assert counts[-1] == 1 + len(CIRCUIT_STEPS)  # 最後 Bell 態整個接好
    assert counts[0] < counts[-1]
    splash.deleteLater()


def test_the_status_text_and_progress_are_painted(qapp, isolated) -> None:
    splash = make(isolated)
    splash.set_stage("window", "建立主視窗…")
    splash.show()
    qapp.processEvents()
    image = splash.grab().toImage()
    scale = image.devicePixelRatio()
    y = round((SPLASH_H - 32) * scale)
    done = image.pixelColor(round(60 * scale), y)  # 已完成的部分：強調色
    todo = image.pixelColor(round((SPLASH_W - 60) * scale), y)  # 還沒做的：軌道色
    assert done != todo
    splash.finish(None)
    splash.deleteLater()


def test_the_wordmark_is_split_into_a_main_name_and_a_secondary_name(qapp, isolated) -> None:
    """名稱是「Qircuit Studio」：第一個字是字標主體，其餘是次要識別；只有一個字也要畫得出來。"""
    for name in ("Qircuit Studio", "Qircuit"):
        splash = make(isolated, name)
        assert not splash.pixmap().isNull()
        splash.deleteLater()


def test_a_failed_start_shows_the_reason_and_the_log_path(qapp, isolated) -> None:
    splash = make(isolated)
    splash.set_stage("ui", "載入介面…")
    splash.show()
    qapp.processEvents()
    splash.fail("啟動失敗：ImportError: x　詳見 D:/data/logs/qcs.log")
    assert splash.failed() and "ImportError" in splash.message() and "qcs.log" in splash.message()
    # 失敗後不再蓋在最上層，錯誤對話框才看得到
    from PySide6.QtCore import Qt

    assert not (splash.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
    splash.finish(object())  # 失敗的畫面不會自己淡出關掉
    qapp.processEvents()
    assert splash.isVisible()
    splash.close()
    splash.deleteLater()


def test_the_excepthook_writes_the_error_on_the_splash(qapp, isolated, monkeypatch) -> None:
    from qcs.gui import early

    splash = make(isolated)
    splash.show()
    qapp.processEvents()

    class Catalog:
        def tr(self, key, **kw):
            return f"{key}|{kw['reason']}|{kw['path']}"

    monkeypatch.setitem(early._ACTIVE, "splash", splash)
    monkeypatch.setitem(early._ACTIVE, "catalog", Catalog())
    early._fail_splash(ValueError, ValueError("壞掉了"), "D:/logs/qcs.log")
    assert splash.failed()
    assert "ValueError: 壞掉了" in splash.message() and "qcs.log" in splash.message()
    splash.close()
    splash.deleteLater()


def test_finish_fades_out_after_the_minimum_display_time(
    qapp, qtbot, isolated, monkeypatch
) -> None:
    from qcs.gui import splash as splash_module

    monkeypatch.setattr(splash_module, "MIN_SHOW_MS", 150)
    monkeypatch.setattr(splash_module, "FADE_MS", 60)
    splash = make(isolated)
    splash.show()
    qapp.processEvents()
    splash.finish(object())  # 有主視窗：不會馬上關
    assert splash.isVisible()
    qtbot.waitUntil(lambda: not splash.isVisible(), timeout=3000)
    splash.deleteLater()


def test_the_splash_eases_out_instead_of_blinking_away(qapp, isolated) -> None:
    """淡出前段慢：看得出是在退場，不是一閃就不見（主視窗早就能操作，不會拖慢啟動）。"""
    splash = make(isolated)
    splash.show()
    splash._fade_out()
    fade = splash._fade
    assert 240 <= fade.duration() <= 280
    fade.pause()
    fade.setCurrentTime(fade.duration() // 5)
    assert splash.windowOpacity() > 0.9
    fade.setCurrentTime(fade.duration() // 2)
    assert abs(splash.windowOpacity() - 0.5) < 0.02
    fade.setCurrentTime(fade.duration() * 4 // 5)
    assert splash.windowOpacity() < 0.1
    fade.setCurrentTime(fade.duration())
    splash.close()
    splash.deleteLater()


def test_preload_updates_the_splash_one_real_step_at_a_time(qapp, isolated, monkeypatch) -> None:
    import importlib

    from qcs.gui import early

    imported: list[str] = []
    monkeypatch.setattr(importlib, "import_module", lambda name: imported.append(name))
    splash = make(isolated)

    class Fake:
        pass

    fake = Fake()
    fake.splash = splash

    class Catalog:
        def tr(self, key, **kw):
            return key

    fake.catalog = Catalog()
    seen: list[tuple[float, str]] = []
    original = splash.set_stage

    def spy(stage, message=None):
        original(stage, message)
        seen.append((splash.progress(), splash.message()))

    monkeypatch.setattr(splash, "set_stage", spy)
    early.preload_modules(fake)
    assert imported == [step[2] for step in early.PRELOAD_STEPS]
    assert [m for _p, m in seen] == [step[1] for step in early.PRELOAD_STEPS]
    assert [p for p, _m in seen] == sorted(p for p, _m in seen)
    splash.deleteLater()


def test_frontend_and_noise_metadata_load_without_qiskit() -> None:
    """在獨立行程封鎖模擬套件，避免介面或雜訊參數表偷偷同步匯入。"""
    code = """
import sys
from importlib.abc import MetaPathFinder

class BlockEngines(MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'qiskit', 'qiskit_aer', 'qiskit_ibm_runtime'}:
            raise AssertionError(f'eager import of {fullname}')

sys.meta_path.insert(0, BlockEngines())
from qcs.gui.early import preload_modules
preload_modules(None)
from qcs.core.noise.channels import NOISE_CHANNELS, channel_params
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtWidgets import QApplication
from qcs.app.paths import resolve_paths
from qcs.gui.app import build_context
from qcs.gui.main_window import MainWindow
from qcs.gui.theme.engine import ThemeEngine

app = QApplication([])
app.setStyle('Fusion')
with TemporaryDirectory() as directory:
    paths = resolve_paths(Path(directory))
    ctx, _host = build_context(paths, gui=True)
    theme = ThemeEngine(app, ctx)
    theme.apply()
    win = MainWindow(ctx, restore_layout=False)
    panel = win.docking.docks['code.view'].widget()
    assert panel.qiskit_edit.toPlainText() == ctx.tr('code.loading')
    assert 'QuantumCircuit(' in panel.qiskit_circuit_edit.toPlainText()
    panel.tabs.setCurrentWidget(panel.qiskit_edit)
    assert not panel.copy_button.isEnabled()
    panel.tabs.setCurrentWidget(panel.qiskit_circuit_edit)
    assert panel.copy_button.isEnabled()
    win.close()
    theme.shutdown()
assert {spec.id for spec in NOISE_CHANNELS} >= {
    'depolarizing', 'amplitude_damping', 'phase_damping', 'thermal_relaxation',
    'bit_flip', 'phase_flip', 'pauli', 'readout',
}
assert channel_params(NOISE_CHANNELS.get('amplitude_damping'), {}) == {'gamma': 0.0}
"""
    proc = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=ROOT,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_qiskit_loads_on_main_thread_and_qt_keeps_running_while_loading_aer(
    qapp, monkeypatch
) -> None:
    import importlib
    from threading import Event, get_ident
    from types import SimpleNamespace

    from PySide6.QtCore import QTimer

    from qcs.gui.early import prepare_application

    main_thread = get_ident()
    ui_responded = Event()
    imports = []
    real_import = importlib.import_module

    def delayed_import(name):
        if name == "qiskit":
            imports.append(name)
            assert get_ident() == main_thread
            return None
        if name == "qiskit_aer":
            assert imports == ["qiskit"]
            assert get_ident() != main_thread
            assert ui_responded.wait(5.0), "Qt events stopped while Aer loaded"
            raise ModuleNotFoundError("simulated missing Aer")
        return real_import(name)

    monkeypatch.setattr(importlib, "import_module", delayed_import)
    QTimer.singleShot(0, ui_responded.set)
    with pytest.raises(ModuleNotFoundError, match="simulated missing Aer"):
        prepare_application(SimpleNamespace(splash=None, catalog=None))
    assert ui_responded.is_set()


def test_background_thread_cannot_own_qiskit_initialization() -> None:
    from concurrent.futures import ThreadPoolExecutor

    from qcs.gui.startup import load_qiskit

    with ThreadPoolExecutor(max_workers=1) as pool, pytest.raises(RuntimeError, match="主執行緒"):
        pool.submit(load_qiskit).result(timeout=5)


def test_gui_tests_load_qiskit_like_the_real_app_does() -> None:
    """單獨跑任何一個介面測試時，Qiskit 也要先由主執行緒載入。

    否則第一個算狀態向量的 QThread 會變成載入者，它結束後下一個 QThread 一用 Qiskit 整個行程就當掉
    （見 load_qiskit 的說明）。這種當掉只在「行程裡第一個用到 Qiskit 的是背景工作」時出現，時有時無。"""
    assert "qiskit._accelerate" in sys.modules


def test_native_qiskit_extension_first_load_belongs_to_main_thread() -> None:
    """冷啟動才測得出首次載入者。不要在已有 Qiskit 的 pytest 行程裡猜測。"""
    code = """
import sys
import threading
from types import SimpleNamespace

owners = {}
class Trace:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in ('qiskit', 'qiskit._accelerate', 'qiskit_aer'):
            owners.setdefault(fullname, threading.current_thread() is threading.main_thread())
        return None

sys.meta_path.insert(0, Trace())
from PySide6.QtWidgets import QApplication
from qcs.gui.early import prepare_application
app = QApplication([])
prepare_application(SimpleNamespace(splash=None, catalog=None))
assert owners.get('qiskit') and owners.get('qiskit._accelerate'), owners
assert 'qiskit_aer' in sys.modules
"""
    done = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=ROOT,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_complete_qiskit_script_appears_only_when_engine_ready(gui) -> None:
    ctx = gui.ctx
    panel = gui.window.docking.docks["code.view"].widget()
    panel.tabs.setCurrentWidget(panel.qiskit_edit)
    assert panel.qiskit_edit.toPlainText() == ctx.tr("code.loading")
    assert not panel.copy_button.isEnabled()
    ctx.qiskit_ready = True
    ctx.qiskit_ready_changed.emit()
    assert "from qiskit_aer" in panel.qiskit_edit.toPlainText()
    assert panel.copy_button.isEnabled()
