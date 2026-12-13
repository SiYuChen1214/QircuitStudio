"""QtAds tab reordering stays native while neighbor tabs glide."""

import PySide6QtAds as ads  # noqa: N813
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


def _pump():
    for _ in range(5):
        QApplication.processEvents()


def _event(tab, kind, global_pos):
    release = kind == QEvent.Type.MouseButtonRelease
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    down = Qt.MouseButton.NoButton if release else Qt.MouseButton.LeftButton
    event = QMouseEvent(
        kind,
        QPointF(tab.mapFromGlobal(global_pos)),
        QPointF(global_pos),
        button,
        down,
        Qt.KeyboardModifier.NoModifier,
    )
    QCoreApplication.sendEvent(tab, event)
    _pump()


def _fixtures(gui, *, source_index=0):
    gui.ctx.settings.set("appearance.motion", "on")
    gui.window.resize(2350, 1000)
    gui.window.show()
    _pump()
    area = gui.window.docking.docks["results.histogram"].dockAreaWidget()
    docks = [dock for dock in area.dockWidgets() if dock.tabWidget().isVisible()]
    area.setCurrentDockWidget(docks[source_index])
    _pump()
    return area, docks, [dock.tabWidget() for dock in docks]


def _drag(tab, start, target):
    _event(tab, QEvent.Type.MouseButtonPress, start)
    _event(tab, QEvent.Type.MouseMove, start + QPoint(21 if target.x() > start.x() else -21, 0))
    assert tab.dragState() == ads.DraggingTab
    _event(tab, QEvent.Type.MouseMove, target)


@pytest.mark.gui
@pytest.mark.parametrize("source_index,target_index", [(0, 1), (2, 0)])
def test_tabs_slide_and_drop_in_both_directions(gui, qtbot, source_index, target_index):
    area, docks, tabs = _fixtures(gui, source_index=source_index)
    source, target = tabs[source_index], tabs[target_index]
    parent = source.parentWidget()
    start_x, target_x = source.x(), target.x()
    start = source.mapToGlobal(QPoint(source.width() // 2, source.height() // 2))
    drop = target.mapToGlobal(QPoint(target.width() // 2, target.height() // 2))
    _drag(source, start, drop)
    assert source.x() != start_x, (source.dragState(), parent.mapFromGlobal(drop), parent.size())
    shift = -source.width() if target_index > source_index else source.width()
    qtbot.waitUntil(lambda: 0 < abs(target.x() - target_x) < abs(shift), timeout=700)
    qtbot.waitUntil(lambda: target.x() == target_x + shift, timeout=700)
    assert [dock for dock in area.dockWidgets() if dock in docks] == docks
    _event(source, QEvent.Type.MouseButtonRelease, drop)
    wanted = docks.copy()
    wanted.insert(target_index, wanted.pop(source_index))
    assert [dock for dock in area.dockWidgets() if dock in docks] == wanted
    assert source.parentWidget() is parent
    assert area.currentDockWidget() is docks[source_index]


@pytest.mark.gui
def test_dragging_back_restores_geometry_and_order(gui, qtbot):
    area, docks, tabs = _fixtures(gui)
    source, target = tabs[:2]
    original = target.pos()
    start = source.mapToGlobal(source.rect().center())
    neighbor = target.mapToGlobal(target.rect().center())
    _drag(source, start, neighbor)
    qtbot.waitUntil(lambda: target.pos() != original, timeout=700)
    _event(source, QEvent.Type.MouseMove, start)
    qtbot.waitUntil(lambda: target.pos() == original, timeout=700)
    _event(source, QEvent.Type.MouseButtonRelease, start)
    assert [dock for dock in area.dockWidgets() if dock in docks] == docks


@pytest.mark.gui
@pytest.mark.parametrize("mode", ["reduced", "off"])
def test_less_motion_keeps_native_reorder_without_neighbor_animation(gui, qtbot, mode):
    area, docks, tabs = _fixtures(gui)
    gui.ctx.settings.set("appearance.motion", mode)
    source, target = tabs[:2]
    original = target.pos()
    start = source.mapToGlobal(source.rect().center())
    drop = target.mapToGlobal(target.rect().center())
    _drag(source, start, drop)
    qtbot.wait(165)
    assert target.pos() == original
    _event(source, QEvent.Type.MouseButtonRelease, drop)
    assert list(area.dockWidgets()).index(docks[1]) < list(area.dockWidgets()).index(docks[0])


@pytest.mark.gui
def test_vertical_pull_leaves_native_docking_and_clears_preview(gui, qtbot):
    _area, _docks, tabs = _fixtures(gui)
    source, target = tabs[:2]
    original = target.pos()
    start = source.mapToGlobal(source.rect().center())
    neighbor = target.mapToGlobal(target.rect().center())
    _drag(source, start, neighbor)
    qtbot.waitUntil(lambda: target.pos() != original, timeout=700)
    outside = neighbor + QPoint(0, source.height() + ads.CDockManager.startDragDistance() + 10)
    _event(source, QEvent.Type.MouseMove, outside)
    assert source.dragState() == ads.DraggingFloatingWidget
    assert target.pos() == original
    _event(source, QEvent.Type.MouseButtonRelease, outside)
