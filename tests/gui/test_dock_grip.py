"""貼在視窗最下面的面板（閘屬性、實驗設定、結果面板）：下緣要能拖曳調整高度。

這些面板的下緣是視窗邊緣，沒有「面板之間的縫」可以抓，所以另外有 BottomGrip。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from qcs.gui.docking.host import BottomGrip, _cpp_id

pytestmark = pytest.mark.gui

BOTTOM_PANELS = ["gate.inspector", "experiment.card", "results.bloch"]
NOT_BOTTOM_PANELS = ["gates.palette", "code.view", "circuit.canvas", "app.toolbar"]


def grip_of(gui, panel_id: str) -> BottomGrip:
    area = gui.window.docking.docks[panel_id].dockAreaWidget()
    grips = [g for g in area.findChildren(BottomGrip) if g.parentWidget() is area]
    assert len(grips) == 1
    grips[0].sync()
    return grips[0]


def send(grip, kind, dy: float, buttons, base=None, button=Qt.MouseButton.LeftButton) -> None:
    """送一個滑鼠事件。base 是按下時算好的全域座標：真實滑鼠的座標是絕對的，
    不能每一步都用「把手現在的位置」重算（面板一變，把手的位置也會跟著變）。"""
    if base is None:
        base = grip.mapToGlobal(QPoint(grip.width() // 2, grip.height() // 2))
    glob = QPointF(base.x(), base.y() + dy)
    local = QPointF(grip.mapFromGlobal(QPoint(int(glob.x()), int(glob.y()))))
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else button
    event = QMouseEvent(kind, local, glob, button, buttons, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(grip, event)


def drag(grip, dy: float) -> None:
    left = Qt.MouseButton.LeftButton
    base = grip.mapToGlobal(QPoint(grip.width() // 2, grip.height() // 2))
    send(grip, QEvent.Type.MouseButtonPress, 0, left, base)
    for i in range(1, 11):
        send(grip, QEvent.Type.MouseMove, dy * i / 10, left, base)
    send(grip, QEvent.Type.MouseButtonRelease, dy, Qt.MouseButton.NoButton, base)


@pytest.mark.parametrize("panel_id", BOTTOM_PANELS)
def test_bottom_panels_have_a_visible_grip_on_their_bottom_edge(gui, panel_id) -> None:
    grip = grip_of(gui, panel_id)
    assert grip.isVisible() and grip.cursor().shape() == Qt.CursorShape.SplitVCursor
    area = grip.area
    assert grip.geometry().bottom() == area.height() - 1  # 貼著面板的下緣
    window = gui.window
    centre = grip.mapTo(window, QPoint(grip.width() // 2, grip.height() // 2))
    assert window.childAt(centre) is grip  # 真的點擊會打到它，沒有被別的元件蓋住


@pytest.mark.parametrize("panel_id", NOT_BOTTOM_PANELS)
def test_panels_that_are_not_at_the_bottom_have_no_grip(gui, panel_id) -> None:
    """這些面板的下緣已經是「面板之間的縫」（或根本不在上下分割器裡），不需要把手。"""
    grip = grip_of(gui, panel_id)
    assert grip.target() == (None, -1) and not grip.isVisible()


@pytest.mark.parametrize("panel_id", BOTTOM_PANELS)
def test_dragging_the_bottom_edge_changes_the_panel_height(gui, panel_id) -> None:
    """往下拉：面板變高、上面的面板變矮；往上拉相反；拖回原處就恢復。"""
    grip = grip_of(gui, panel_id)
    splitter, index = grip.target()
    start = splitter.sizes()
    drag(grip, 25)
    grown = splitter.sizes()
    assert grown[index] == start[index] + 25 and grown[index - 1] == start[index - 1] - 25
    assert sum(grown) == sum(start)
    drag(grip, -25)
    assert splitter.sizes() == start
    drag(grip, -20)
    shrunk = splitter.sizes()
    assert shrunk[index] == start[index] - 20 and shrunk[index - 1] == start[index - 1] + 20


def test_the_drag_stops_at_each_panels_minimum_height(gui) -> None:
    grip = grip_of(gui, "experiment.card")
    splitter, index = grip.target()
    prev, this = splitter.widget(index - 1), splitter.widget(index)
    total = sum(splitter.sizes())
    drag(grip, 10_000)  # 往下拉到底：上面的面板縮到最小，不會消失
    sizes = splitter.sizes()
    assert sizes[index - 1] == prev.minimumSizeHint().height() and sum(sizes) == total
    drag(grip, -10_000)  # 往上拉到底：這個面板縮到最小
    sizes = splitter.sizes()
    assert sizes[index] == this.minimumSizeHint().height() and sum(sizes) == total


def test_only_the_left_button_drags(gui) -> None:
    grip = grip_of(gui, "gate.inspector")
    splitter, _index = grip.target()
    start = splitter.sizes()
    base = grip.mapToGlobal(QPoint(grip.width() // 2, grip.height() // 2))
    right = Qt.MouseButton.RightButton
    send(grip, QEvent.Type.MouseButtonPress, 0, right, base, button=right)
    send(grip, QEvent.Type.MouseMove, 30, right, base, button=right)
    assert splitter.sizes() == start


def test_hiding_and_showing_a_panel_keeps_exactly_one_grip_per_area(gui, qtbot) -> None:
    """面板關掉再打開（QtAds 會重建區域）之後，不能多出重複的把手，也不能當掉。"""
    dock = gui.window.docking.docks["gate.inspector"]
    dock.toggleView(False)
    qtbot.wait(100)
    dock.toggleView(True)
    qtbot.wait(100)
    grip = grip_of(gui, "gate.inspector")  # 內部會檢查剛好一個
    assert grip.isVisible()


# ── 版面被重新套用之後：不能再用「建立當時記下的面板物件」 ─────────────────
def visible_grips(gui) -> list[BottomGrip]:
    return [g for g in gui.window.findChildren(BottomGrip) if g.isVisible()]


def test_grips_still_work_after_the_layout_is_rebuilt(gui, qtbot) -> None:
    """回歸：重新套用版面（重設版面、切換成「結果」版面…）之後，QtAds 換掉了面板區域，
    把手還記著舊的（已刪除的）物件，一拖曳就丟出 RuntimeError，跳出「程式遇到預期之外的錯誤」。
    pytest-qt 會把事件處理中的例外當成測試失敗。"""
    gui.window.docking.reset_layout()
    qtbot.wait(300)
    gui.ctx.run_command("view.layout_results")
    qtbot.wait(500)
    grips = visible_grips(gui)
    assert len(grips) >= 3
    for grip in grips:
        splitter, index = grip.target()
        assert splitter is not None and grip.area is grip.parentWidget()
        before = splitter.sizes()
        drag(grip, 20)
        assert splitter.sizes()[index] != before[index]


def test_a_grip_without_a_panel_area_does_nothing_instead_of_crashing(gui) -> None:
    grip = grip_of(gui, "gate.inspector")
    base = grip.mapToGlobal(QPoint(grip.width() // 2, grip.height() // 2))
    left = Qt.MouseButton.LeftButton
    send(grip, QEvent.Type.MouseButtonPress, 0, left, base)  # 先按下去，開始拖曳
    grip.setParent(None)  # 拖曳中途面板區域消失
    send(grip, QEvent.Type.MouseMove, 10, left, base)
    send(grip, QEvent.Type.MouseButtonRelease, 10, Qt.MouseButton.NoButton, base)
    grip.sync()
    assert grip.target() == (None, -1)


def test_a_grip_follows_its_new_panel_area_when_it_is_reparented(gui, qtbot) -> None:
    grip = grip_of(gui, "gate.inspector")
    other = gui.window.docking.docks["results.bloch"].dockAreaWidget()
    grip.setParent(other)
    qtbot.waitUntil(lambda: grip._attached == _cpp_id(other), timeout=2000)
    assert grip.area is other and grip.target()[0] is not None
    assert grip.geometry().bottom() == other.height() - 1  # 貼在新區域的下緣


def test_the_outline_also_survives_losing_its_panel_area(gui, qtbot) -> None:
    """外框圖層同樣不能記著舊的面板區域（原本會在重畫時印出一堆 already deleted 錯誤）。"""
    from qcs.gui.docking.host import FolderOutline, _cpp_id

    outline = gui.window.docking.docks["results.bloch"].dockAreaWidget().findChild(FolderOutline)
    other = gui.window.docking.docks["gate.inspector"].dockAreaWidget()
    outline.setParent(other)
    qtbot.waitUntil(lambda: outline._attached == _cpp_id(other), timeout=2000)
    assert outline.area is other
    outline.setParent(None)
    outline.repaint()  # 沒有父元件：不丟例外
    outline.sync()
