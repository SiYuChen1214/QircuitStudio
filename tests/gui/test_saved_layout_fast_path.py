"""儲存的工作區可以就地還原時，保留停靠元件和分頁，否則交還 QtAds。"""

from __future__ import annotations

import base64
from xml.etree import ElementTree as ET

import pytest
from PySide6.QtCore import Qt, qCompress, qUncompress
from PySide6.QtWidgets import QApplication, QSplitter

from qcs.gui.docking.saved_layout import matching_layout


def _layout(window):
    host = window.docking
    root = host.manager.rootSplitter()

    def snapshot(node):
        if isinstance(node, QSplitter):
            return (
                node.orientation(),
                node.sizes(),
                [snapshot(node.widget(i)) for i in range(node.count())],
            )
        return (
            [dock.objectName() for dock in node.dockWidgets()],
            node.currentDockWidget().objectName() if node.isVisible() else None,
        )

    return snapshot(root), set(host.open_panel_ids())


@pytest.mark.parametrize("keep_histogram", [True, False])
def test_saved_layout_reuses_the_same_widgets_and_restores_every_split(
    gui, monkeypatch, keep_histogram
):
    window = gui.window
    host, manager = window.docking, window.workspaces
    window.resize(1463, 822)
    assert manager.switch("builtin.all")
    for name in ("gate.inspector", "results.scan", "results.transpile", "noise.editor"):
        host.docks[name].toggleView(False)
    if not keep_histogram:
        host.docks["results.histogram"].toggleView(False)
    assert host.show_panel("results.statevector")
    QApplication.processEvents()
    root = host.manager.rootSplitter()
    host._find_column_splitter(root).setSizes([285, 745, 401])
    host.set_canvas_ratio(0.48)
    QApplication.processEvents()
    manager.save_current("自訂配置")
    target = _layout(window)
    initial_area = host.docks["results.histogram"].dockAreaWidget()

    def unexpected_rebuild(*_args):
        pytest.fail("同一棵停靠樹不應重建")

    monkeypatch.setattr(host.manager, "restoreState", unexpected_rebuild)
    for mode in ("edit", "analysis", "code", "all"):
        assert manager.switch(f"builtin.{mode}")
        QApplication.processEvents()
        assert manager.switch("user.自訂配置")
        QApplication.processEvents()
        assert host.manager.rootSplitter() is root
        assert host.docks["results.histogram"].dockAreaWidget() is initial_area
        assert _layout(window) == target
        assert host.docks["results.statevector"].isVisible()
        for dock in initial_area.dockWidgets():
            assert dock.toggleViewAction().isChecked() == (not dock.isClosed())
            assert dock.tabWidget().isVisible() == (not dock.isClosed())


def test_different_split_direction_still_uses_qtads(gui, monkeypatch):
    host = gui.window.docking
    manager = gui.window.workspaces
    manager.save_current("原方向")
    root = host.manager.rootSplitter()
    before = root.orientation()
    root.setOrientation(
        Qt.Orientation.Horizontal if before == Qt.Orientation.Vertical else Qt.Orientation.Vertical
    )
    calls = []
    restore = host.manager.restoreState

    def rebuild(state):
        calls.append(True)
        return restore(state)

    monkeypatch.setattr(host.manager, "restoreState", rebuild)
    assert manager.switch("user.原方向")
    assert calls == [True]
    assert host.manager.rootSplitter().orientation() == before


def test_different_tab_order_flags_and_unknown_formats_never_use_the_shortcut(gui):
    state = base64.b64decode(gui.window.docking.save_state()["dock_state"])
    assert matching_layout(state, state) is not None

    def changed(edit):
        tree = ET.fromstring(bytes(qUncompress(state)))
        edit(tree)
        return bytes(qCompress(ET.tostring(tree)))

    def reorder(tree):
        area = next(node for node in tree.iter("Area") if len(node) > 1)
        tab = area[0]
        area.remove(tab)
        area.append(tab)

    for edit in (
        reorder,
        lambda tree: tree.set("Version", "2"),
        lambda tree: tree.find("Container").set("Floating", "1"),
        lambda tree: tree.find(".//Area").set("Flags", "42"),
        lambda tree: tree.find(".//Widget").set("Closed", "bad"),
        lambda tree: tree.find(".//Area").set("Current", "unknown"),
        lambda tree: setattr(tree.find(".//Sizes"), "text", "-1 500"),
    ):
        assert matching_layout(state, changed(edit)) is None
    for bad in (b"", b"not an xml file", state[:-1], bytes(qCompress(b"<invalid"))):
        assert matching_layout(state, bad) is None
