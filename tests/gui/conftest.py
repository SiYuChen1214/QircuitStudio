"""介面測試：在無視窗（offscreen）模式執行，只測行為，不比對像素。"""

from __future__ import annotations

import gc
import itertools
import json
import os
import sys

# 必須在建立 QApplication 之前設定
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, NamedTuple

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QRect, QStandardPaths
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QComboBox, QStyle, QStyleOptionComboBox

from qcs.app.context import AppContext
from qcs.app.paths import AppPaths
from qcs.core.sim import SimCancelled
from qcs.core.sim.truncation import MpsFidelity

if TYPE_CHECKING:
    from qcs.gui.jobs.runner import JobRunner
    from qcs.gui.theme.engine import ThemeEngine

pytestmark = pytest.mark.gui


@pytest.fixture(autouse=True)
def forget_last_scroll(qapp) -> None:
    """滾輪過濾器掛在整個 QApplication 上，會記住上次捲動面板時滑鼠的位置。不清掉的話，前一個測試
    在相同座標捲過面板，下一個測試的欄位就收不到滾輪（結果依測試分到哪個行程而定）。"""
    from qcs.gui.theme.engine import RoundedPopupFilter

    popup_filter = qapp.findChild(RoundedPopupFilter)
    if popup_filter is not None:
        popup_filter._scrolled_at = None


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
def load_qiskit_on_the_main_thread() -> None:
    """和正式程式同一個預載順序。沒有這一步，第一個算狀態向量的 QThread 會成為 Qiskit 的載入者，
    它結束後下一個 QThread 一用 Qiskit，整個測試行程就當掉（原因見 load_qiskit）。"""
    from qcs.gui.startup import load_qiskit

    load_qiskit()


@pytest.fixture(scope="session", autouse=True)
def collect_garbage_on_the_gui_thread(qapp) -> None:
    """和正式程式一樣。前一個測試留下的計時器與元件若在背景執行緒被回收，整個測試行程會當掉。"""
    from qcs.gui import garbage

    collector = garbage.install(qapp)
    # 停下來三秒就重新整理的話，會走訪前面所有測試留下的物件。改由下面的 fixture 在測試之間做
    collector.CROWD = collector.SETTLE_CHECKS = sys.maxsize


_tests = itertools.count(1)


@pytest.fixture(autouse=True)
def examine_old_objects_only_between_tests(collect_garbage_on_the_gui_thread) -> Iterator[None]:
    """測試行程會累積上百萬個前面測試留下的物件，完整回收一次要停半秒到一秒多。剛好落在測試途中，
    看時間的測試就會以為介面卡住，或以為使用者已經停下來。正式程式在啟動完成時凍結長期物件，
    沒有這個問題。這裡也先凍結，途中只檢查這個測試自己建立的物件；舊的每十個測試收一次。"""
    if next(_tests) % 10 == 0:
        gc.collect()
    gc.freeze()
    yield
    gc.unfreeze()  # 這個行程還要開很多視窗，不能永久留下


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

    def __init__(self, *, keep_blas_threads: bool = False) -> None:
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
    # 否則它會在下一個測試期間才觸發，去更新已經不存在的面板。
    # 引擎本身也要刪：它的訊號連線握著每個面板，面板又經由 ctx 握著引擎，繞成一圈，
    # 垃圾回收看不到 C++ 那一段，整個視窗的 Python 物件會一直留到行程結束（一個行程要開四百多個）
    window.destroyed.connect(lambda *_: (theme.shutdown(), theme.deleteLater()))
    qtbot.addWidget(window)
    window.show()
    gc.freeze()  # 正式程式也是視窗出現時凍結，之後的完整回收才不會走訪整個主視窗
    return Gui(ctx, window, theme)


@pytest.fixture
def gui(qapp, qtbot, paths) -> Gui:
    return make_gui(qapp, qtbot, paths)


@pytest.fixture(scope="module")
def layout_font(qapp) -> Iterator[None]:
    """Windows 的離屏 Qt 有時一個字型都沒有，連英文字母也用全形方塊量寬。
    量寬度的測試用這個 fixture 借用系統字型，不能靠放寬尺寸或略過測試來掩蓋溢位。
    """
    if QFontDatabase.families():
        yield
        return
    for name in ("NotoSansTC-VF.ttf", "IBMPlexSansTC-Regular.ttf", "msjh.ttc", "segoeui.ttf"):
        path = QStandardPaths.locate(QStandardPaths.StandardLocation.FontsLocation, name)
        if path and (font_id := QFontDatabase.addApplicationFont(path)) >= 0:
            try:
                yield
            finally:
                QFontDatabase.removeApplicationFont(font_id)
            return
    pytest.fail("Qt 找不到可用字型，無法測量停靠區寬度")


def combo_text_rect(box: QComboBox) -> QRect:
    """下拉選單裡可以寫字的範圍（不含內距和右邊的箭頭）。"""
    option = QStyleOptionComboBox()
    box.initStyleOption(option)
    return box.style().subControlRect(
        QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, box
    )


class Themed(NamedTuple):
    ctx: AppContext
    theme: ThemeEngine


@contextmanager
def themed_context(qapp, paths: AppPaths, **values) -> Iterator[Themed]:
    """只套用主題、不建主視窗（比 gui 快很多）。測完把樣式表清掉，不影響後面的測試。

    values：開程式之前就寫在設定檔裡的值，例如 {"ui.language": "en"}（語言要重開才會換）。"""
    from qcs.app.settings import SETTINGS_FORMAT_VERSION
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context
    from qcs.gui.theme.engine import ThemeEngine

    if values:
        paths.data.mkdir(parents=True, exist_ok=True)
        content = {"format_version": SETTINGS_FORMAT_VERSION, "values": values}
        paths.settings_file.write_text(json.dumps(content), encoding="utf-8")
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


@pytest.fixture
def themed(qapp, paths) -> Iterator[Themed]:
    with themed_context(qapp, paths) as context:
        yield context
