"""介面測試：在無視窗（offscreen）模式執行，只測行為，不比對像素。"""

from __future__ import annotations

import os

# 必須在建立 QApplication 之前設定
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator
from dataclasses import dataclass, replace

import pytest
from PySide6.QtCore import QCoreApplication, QEvent

from qcs.app.context import AppContext
from qcs.app.paths import AppPaths

pytestmark = pytest.mark.gui


@pytest.fixture(autouse=True)
def flush_widget_deletions() -> Iterator[None]:
    yield
    # pytest-qt 已對視窗呼叫 deleteLater。離屏測試沒有持續的事件迴圈，
    # 須送出延遲刪除事件，下一個測試套用樣式時才不會連舊視窗一起重畫。
    if QCoreApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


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


@pytest.fixture
def themed(qapp, paths) -> Iterator[tuple]:
    """只套用主題、不建主視窗（比 gui 快很多）。測完把樣式表清掉，不影響後面的測試。"""
    from qcs.app.startup import load_user_data
    from qcs.gui.app import build_context
    from qcs.gui.theme.engine import ThemeEngine

    qapp.setStyle("Fusion")
    ctx, _host = build_context(paths, gui=True)
    load_user_data(ctx)
    theme = ThemeEngine(qapp, ctx)
    theme.apply()
    yield ctx, theme
    theme.shutdown()
    qapp.setStyleSheet("")
