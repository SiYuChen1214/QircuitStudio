"""相同版面不代表相同畫面：可見面板的內容與主題也會跟著自訂工作區切換。"""

import pytest
from PySide6.QtWidgets import QApplication, QInputDialog

from qcs.gui import motion

pytestmark = pytest.mark.gui


def _select(gui, monkeypatch, name):
    monkeypatch.setattr(QInputDialog, "getItem", lambda *_: (name, True))
    gui.window.actions.actions["workspace.switch"].trigger()
    assert gui.window.workspaces.current == f"user.{name}"


def _playing(window):
    return [layer for layer in window.findChildren(motion._TransitionLayer) if layer.isVisible()]


@pytest.mark.parametrize("change", ["histogram", "accent"])
def test_visible_changes_crossfade_even_when_all_panel_rectangles_match(
    gui, qtbot, monkeypatch, change
):
    window = gui.window
    manager = window.workspaces
    host = window.docking
    assert manager.switch("builtin.analysis")
    assert host.show_panel("results.histogram")
    QApplication.processEvents()
    histogram = host.docks["results.histogram"].widget()
    manager.save_current("原本")
    if change == "histogram":
        histogram.restore_state({"basis": "X", "mode": "prob"})
        manager.save_current("另一組")
        assert manager.switch("user.原本")
    else:
        manager.save_current("另一組", {"appearance.accent": "#a1ef60"})
    gui.ctx.settings.set("appearance.motion", "on")
    QApplication.processEvents()
    before = motion._panel_rects(window, host.docks)
    _select(gui, monkeypatch, "另一組")
    qtbot.waitUntil(lambda: bool(_playing(window)), timeout=6000)
    assert motion._panel_rects(window, host.docks) == before
    layer = _playing(window)[0]
    assert len(layer.sprites) == 1
    sprite = layer.sprites[0]
    assert sprite.rect == window.rect() and sprite._springs["opacity"].target == 1
    assert not layer.mask().contains(before["app.toolbar"].center())
    if change == "histogram":
        assert histogram.save_state() == {"basis": "X", "mode": "prob"}
    else:
        assert gui.ctx.settings.get("appearance.accent") == "#a1ef60"
    qtbot.waitUntil(lambda: not motion._workspace_active(window), timeout=4000)


def test_unchanged_and_hidden_only_saved_state_do_not_start_a_transition(gui, qtbot, monkeypatch):
    window = gui.window
    manager = window.workspaces
    host = window.docking
    assert manager.switch("builtin.edit")
    QApplication.processEvents()
    histogram = host.docks["results.histogram"].widget()
    manager.save_current("原本")
    manager.save_current("相同")
    histogram.restore_state({"basis": "X", "mode": "prob"})
    manager.save_current("僅背景")
    assert manager.switch("user.原本")
    gui.ctx.settings.set("appearance.motion", "on")
    QApplication.processEvents()
    layers = []
    play = motion._TransitionLayer.play

    def observe(layer):
        layers.append(True)
        play(layer)

    monkeypatch.setattr(motion._TransitionLayer, "play", observe)
    for name in ("相同", "僅背景"):
        _select(gui, monkeypatch, name)
        qtbot.waitUntil(lambda: not motion._workspace_active(window), timeout=5000)
        assert not layers
    assert histogram.save_state() == {"basis": "X", "mode": "prob"}
