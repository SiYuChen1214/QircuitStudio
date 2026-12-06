"""看不到的結果面板不重畫，等切換出來時才畫（內容一樣是最新的）。

實測（修改前）：每次編輯後背景算完狀態向量，「狀態向量」分頁就算沒有顯示，也會在主執行緒重建
圖表與表格：2 位元 28 ms、5 位元 72 ms、20 位元 204 ms。"""

from __future__ import annotations

import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

pytestmark = pytest.mark.gui

S = 1 / np.sqrt(2)


def settle(gui) -> None:
    """等背景對「目前電路」的狀態向量計算送達，免得它晚到、蓋掉測試注入的資料。"""
    ctx = gui.ctx
    deadline = time.time() + 30
    while ctx.results.statevector_revision != ctx.document.revision and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)


def inject(gui, vector) -> None:
    ctx = gui.ctx
    rev = ctx.document.revision
    assert ctx.results.accept_statevector(rev, np.asarray(vector, dtype=complex), rev)
    QApplication.processEvents()


def show(gui, panel_id: str):
    dock = gui.window.docking.docks[panel_id]
    dock.toggleView(True)
    dock.raise_()
    QApplication.processEvents()
    return dock.widget()


def count_refreshes(panel, monkeypatch) -> list[int]:
    calls: list[int] = []
    original = panel.refresh

    def counted() -> None:
        calls.append(1)
        original()

    monkeypatch.setattr(panel, "refresh", counted)
    return calls


def test_a_hidden_panel_does_not_redraw_when_new_data_arrives(gui, monkeypatch) -> None:
    settle(gui)
    show(gui, "results.bloch")  # 狀態向量和布洛赫球在同一區：布洛赫球在前面，狀態向量就看不到
    sv = gui.window.docking.docks["results.statevector"].widget()
    assert not sv.isVisible()
    calls = count_refreshes(sv, monkeypatch)
    inject(gui, [S, 0, 0, S])
    inject(gui, [1, 0, 0, 0])
    assert calls == []  # 兩次新資料都沒有重畫


def test_the_hidden_panel_draws_the_latest_data_when_it_is_shown(gui, monkeypatch) -> None:
    settle(gui)
    show(gui, "results.bloch")
    sv = gui.window.docking.docks["results.statevector"].widget()
    calls = count_refreshes(sv, monkeypatch)
    inject(gui, [S, 0, 0, S])
    inject(gui, [0, 0, 0, 1])  # 最新的資料
    show(gui, "results.statevector")
    assert calls == [1]  # 切換出來時畫一次（不是補畫每一筆）
    assert sv.table.item(3, 2).text() == "1.0000"  # |11⟩ 的機率：是最新那一筆


def test_a_visible_panel_redraws_immediately(gui, monkeypatch) -> None:
    settle(gui)
    bloch = show(gui, "results.bloch")
    calls = count_refreshes(bloch, monkeypatch)
    inject(gui, [S, 0, 0, S])
    assert calls == [1]


def test_a_theme_change_also_waits_for_hidden_panels(gui, qtbot, monkeypatch) -> None:
    settle(gui)
    show(gui, "results.bloch")
    sv = gui.window.docking.docks["results.statevector"].widget()
    calls = count_refreshes(sv, monkeypatch)
    gui.ctx.settings.set("appearance.theme", "light")
    qtbot.wait(300)
    assert calls == []
    show(gui, "results.statevector")
    assert calls == [1]
