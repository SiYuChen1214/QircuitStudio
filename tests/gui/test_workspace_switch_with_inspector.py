"""逐步檢視開著（含動畫、其他面板同步）時反覆切換工作區：不能報錯、不能留下東西。

這個測試抓到過兩個問題：
- 切換時 FolderOutline 對還不在面板區域裡的面板呼叫 mapTo，每次都印一則 Qt 警告（切換十幾次就上萬則）；
- 19 個量子位元時，「量子資訊」面板一顯示就要配置 4 TiB 的密度矩陣而丟出記憶體不足。
"""

from __future__ import annotations

import collections

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QtMsgType, qInstallMessageHandler
from PySide6.QtWidgets import QApplication

from qcs.app.edits import AddOperation
from qcs.app.info_report import MAX_INFO_QUBITS, build_report
from qcs.app.step_inspector import READY
from qcs.core.analysis.info import AnalysisError

pytestmark = pytest.mark.gui

IGNORED = ("propagateSizeHints",)  # 離屏（offscreen）平台外掛自己的訊息，和我們的程式無關


def flush() -> None:
    """真正的事件迴圈會處理的延遲刪除；離屏測試沒有，要自己送（否則舊的面板區域一直堆著）。"""
    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QApplication.processEvents()


def test_switching_workspaces_repeatedly_with_the_inspector_open(gui, qtbot) -> None:
    messages: list[str] = []

    def handler(kind, _context, message) -> None:
        bad = (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg)
        if kind in bad and not any(text in message for text in IGNORED):
            messages.append(message)

    previous = qInstallMessageHandler(handler)
    try:
        for gate, qs in [("h", (0,)), ("cx", (0, 1)), ("t", (1,))]:
            gui.ctx.document.execute(AddOperation(gate, qs))
        gui.ctx.settings.set("appearance.motion", "on")
        ws = gui.window.workspaces
        ws.switch("builtin.analysis")
        dock = gui.window.docking.docks["results.steps"]
        dock.toggleView(True)
        dock.raise_()
        insp = dock.widget().insp
        qtbot.waitUntil(
            lambda: insp.status == READY and insp.timeline.revision == gui.ctx.document.revision,
            timeout=60000,
        )
        insp.set_step(1)  # 其他面板同步中、箭頭動畫進行中
        counts: list[int] = []
        for i in range(4):
            for key in ("builtin.edit", "builtin.analysis", "builtin.report"):
                ws.switch(key)
                flush()
            insp.set_step(1 + (i % 3))
            flush()
            # 每輪仍快速連切三次。計數前等過場快照確實銷毀，避免把動畫時序當成洩漏。
            # 殘留快照會觸發逾時，完整元件總數仍須相等。
            qtbot.waitUntil(
                lambda: not any(w.objectName() == "MotionGhost" for w in QApplication.allWidgets()),
                timeout=5000,
            )
            flush()
            counts.append(len(QApplication.allWidgets()))
    finally:
        qInstallMessageHandler(previous)
    assert messages == [], collections.Counter(messages).most_common(3)
    assert counts[-1] == counts[1], counts  # 切換不會一直多出新的面板區域


def test_a_huge_state_gets_an_explanation_instead_of_a_memory_error() -> None:
    """19 個量子位元：量子資訊最多支援 10 個，要回說明，不能先去配置 4 TiB 的密度矩陣。"""
    state = np.zeros(2 ** (MAX_INFO_QUBITS + 9), dtype=complex)
    state[0] = 1.0
    with pytest.raises(AnalysisError):
        build_report(state)
