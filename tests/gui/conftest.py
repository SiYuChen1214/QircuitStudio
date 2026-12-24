"""介面測試：在無視窗（offscreen）模式執行，只測行為，不比對像素。"""

from __future__ import annotations

import os
import sys

# 必須在建立 QApplication 之前設定
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, NamedTuple

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from qcs.app.context import AppContext
from qcs.app.paths import AppPaths
from qcs.core.sim import SimCancelled
from qcs.core.sim.truncation import MpsFidelity

if TYPE_CHECKING:
    from qcs.gui.jobs.runner import JobRunner
    from qcs.gui.theme.engine import ThemeEngine

pytestmark = pytest.mark.gui


@pytest.fixture(scope="session", autouse=True)
def reserve_offscreen_font_streams() -> None:
    _reserve_offscreen_font_streams(sys.platform, os.environ.get("QT_QPA_PLATFORM", ""))


def _reserve_offscreen_font_streams(system: str, qpa: str) -> None:
    """Windows 的離屏 FreeType 會替快取中的各字型保留 C 檔案串流。"""
    if system != "win32" or qpa.partition(":")[0] != "offscreen":
        return

    import ctypes

    # 預設 512 條用完時，載入後備字型會反覆失敗，pytest-qt 逐筆保留警告。
    # 只調高這個測試行程的容量，不關警告、不改記憶體斷言，也不降低原本較高的上限。
    crt = ctypes.CDLL("ucrtbase.dll")
    capacity = 2048
    if crt._getmaxstdio() < capacity and crt._setmaxstdio(capacity) != capacity:
        pytest.fail("無法增加 Windows 離屏測試的 C 檔案串流上限")


@pytest.fixture(scope="session", autouse=True)
def load_qiskit_on_main_thread() -> None:
    """和正式啟動一樣，先在主執行緒載入 Qiskit（見 docs/CONVENTIONS.md「冷啟動與原生模組」）。

    只跑一個測試時，第一次載入可能落在背景的 QThread，它結束後再建立電路就會當掉。跑整套時看不出來，
    因為別的測試檔在收集時就載入了。test_early_start.py 檢查載入順序時另開行程或攔截匯入，不受影響。"""
    from qcs.gui.startup import load_qiskit

    load_qiskit()


@pytest.fixture(autouse=True)
def flush_widget_deletions() -> Iterator[None]:
    yield
    # pytest-qt 已對視窗呼叫 deleteLater。離屏測試沒有持續的事件迴圈，
    # 須送出延遲刪除事件，下一個測試套用樣式時才不會連舊視窗一起重畫。
    if QCoreApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        # pytest-qt 會直接 deleteLater，既不等延後關窗，也不送 QApplication.aboutToQuit。
        # 與正式退出相同地收尾，防止只跑一個測試時在印完 passed 後銷毀執行中的 QThread。
        from qcs.gui.panels import quantum_info, transpile_panel

        for panel in (transpile_panel, quantum_info):
            if panel._JOBS:
                panel.wait_for_jobs()
                assert not any(job.isRunning() for job in list(panel._JOBS)), panel.__name__


@pytest.fixture(autouse=True)
def hold_confirm_is_auto_accepted(monkeypatch) -> Iterator[None]:
    """長按確認的對話框要有人按住按鈕才會過：測試沒有人，所以預設直接當成確認。
    要測對話框本身的測試直接建立 HoldConfirmDialog，不經過 `_run_dialog`。"""
    from qcs.gui.widgets import hold_confirm

    monkeypatch.setattr(hold_confirm, "_run_dialog", lambda _dialog: True)
    yield


@pytest.fixture(autouse=True)
def no_worker_processes_by_default(monkeypatch) -> Iterator[None]:
    """「比較」與「掃描」面板出現時會預先開一個常駐的工作行程。測試每個視窗都會建一份面板，
    行程沒人關就一個一個累積；每個行程會預訂不少「提交記憶體」（見 main.py），累積到 Windows 的
    提交上限就會讓整個工作階段當掉。所以測試預設用執行緒；要測行程版的測試自己把 USE_PROCESS 設成 True。"""
    from qcs.gui.panels.compare_panel import ComparePanel
    from qcs.gui.panels.scan_panel import ScanPanel

    monkeypatch.setattr(ComparePanel, "USE_PROCESS", False)
    monkeypatch.setattr(ScanPanel, "USE_PROCESS", False)
    yield


@pytest.fixture
def jobs(ctx, qapp) -> Iterator[JobRunner]:
    """只有背景工作、沒有主視窗。電路改了不會自動算狀態向量，要測的自己呼叫 `_start_state_job`。"""
    from qcs.gui.jobs.runner import JobRunner

    runner = JobRunner(ctx)
    runner._timer.stop()
    yield runner
    runner.shutdown()


class FakeWorker:
    """代替工作行程，不真的開行程：記下收到的工作。模擬與緩解就地算完；檢查截斷時依 `answer` 回答。"""

    @staticmethod
    def answer(_cancelled) -> MpsFidelity:
        return MpsFidelity(0.5, None)

    @staticmethod
    def mitigate(_cancelled, *args) -> object:
        from qcs.gui.jobs import runner

        return runner.mitigate_result(*args)

    def __init__(self) -> None:
        self.alive = False
        self.busy = False
        self.starts = 0
        self.calls: list[tuple[str, tuple]] = []

    def start(self) -> None:
        self.starts += not self.alive
        self.alive = True

    def stop(self) -> None:
        self.alive = False

    def run_blocking(self, path: str, args: tuple, *, cancelled, progress=None) -> object:
        from qcs.gui.jobs import runner

        self.start()
        self.calls.append((path, args))
        # 真的行程會把別的工作的訊息丟掉：兩件同時做，其中一邊會永遠等不到結果
        assert not self.busy, "一個行程一次只能做一件工作"
        self.busy = True
        try:
            if path.endswith(":run_simulation"):
                return runner.run_simulation(*args, progress=progress, cancelled=cancelled)
            if path.endswith(":mitigate_result"):
                return self.mitigate(cancelled, *args)
            return self.answer(cancelled)
        except SimCancelled:
            self.stop()  # 和真的一樣：取消就是結束行程
            raise
        finally:
            self.busy = False


@pytest.fixture
def fake(monkeypatch) -> type[FakeWorker]:
    from qcs.gui.jobs import runner

    monkeypatch.setattr(runner, "WorkerProcess", FakeWorker)
    # 測試會換掉 answer 與 mitigate，結束後要還原
    monkeypatch.setattr(FakeWorker, "answer", staticmethod(FakeWorker.answer))
    monkeypatch.setattr(FakeWorker, "mitigate", staticmethod(FakeWorker.mitigate))
    return FakeWorker


@dataclass
class Gui:
    ctx: AppContext
    window: object
    theme: object


def make_gui(
    qapp, qtbot, paths: AppPaths, *, restore_layout: bool = True, safe_mode: bool = False
) -> Gui:
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context
    from qcs.gui.main_window import MainWindow
    from qcs.gui.theme.engine import ThemeEngine

    qapp.setStyle("Fusion")
    ctx, _host = build_context(paths, gui=True)
    load_user_data(ctx)  # 和正式程式同一份接線
    # 動畫會讓對話框晚幾百毫秒才真的關閉，離屏測試沒有人等：把「預設值」改成關（不是寫進設定值，
    # 那會讓設定檔多出一筆，「操作面板不寫設定檔」這類測試就不準了）。要測動作的測試自己打開
    specs = ctx.settings.specs
    specs._items["appearance.motion"] = replace(specs.get("appearance.motion"), default="off")
    theme = ThemeEngine(qapp, ctx, safe_mode=safe_mode)
    theme.apply()
    window = MainWindow(ctx, restore_layout=restore_layout)
    # 離屏測試沒有人可以按對話框：預設「不儲存」直接關閉（要測提示的測試自己換掉它）
    window.files.prompt_unsaved = lambda: "discard"
    # 視窗被測試框架銷毀時，主題引擎也要收掉（尤其是片段資料夾的監看計時器），
    # 否則它會在下一個測試期間才觸發，去更新已經不存在的面板
    window.destroyed.connect(lambda *_: theme.shutdown())
    qtbot.addWidget(window)
    window.show()
    return Gui(ctx, window, theme)


@pytest.fixture
def gui(qapp, qtbot, paths) -> Gui:
    return make_gui(qapp, qtbot, paths)


class Themed(NamedTuple):
    ctx: AppContext
    theme: ThemeEngine


@pytest.fixture
def themed(qapp, paths) -> Iterator[Themed]:
    """只套用主題、不建主視窗（比 gui 快很多）。測完把樣式表清掉，不影響後面的測試。"""
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context
    from qcs.gui.theme.engine import ThemeEngine

    qapp.setStyle("Fusion")
    ctx, _host = build_context(paths, gui=True)
    load_user_data(ctx)
    theme = ThemeEngine(qapp, ctx)
    try:
        theme.apply()
        yield Themed(ctx, theme)
    finally:
        theme.shutdown()
        qapp.setStyleSheet("")
