"""外觀設定的確認批次與真實樣式引擎共用正式接線。"""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QWidget

from qcs.gui.app_events import listen_app_events
from qcs.gui.theme.changes import commit_appearance

pytestmark = pytest.mark.gui


def test_motion_only_notifies_panels_without_reinstalling_the_stylesheet(themed, qapp, monkeypatch):
    ctx, engine = themed
    ctx.settings.set("appearance.motion", "on")
    previous = qapp.styleSheet()
    styles, changes = [], []
    original = qapp.setStyleSheet

    def record(css):
        styles.append(len(css))
        original(css)

    monkeypatch.setattr(qapp, "setStyleSheet", record)
    engine.changed.connect(lambda tokens: changes.append(tokens["motion"]))
    for mode in ("off", "reduced", "on"):
        ctx.settings.set("appearance.motion", mode)
        assert engine.tokens["motion"] == mode
        assert qapp.styleSheet() == engine.stylesheet == previous
    assert changes == ["off", "reduced", "on"]
    assert not styles
    ctx.settings.set("appearance.theme", "emerald-dark")
    assert styles and qapp.styleSheet() != previous


def test_switching_a_theme_preserves_outer_update_state_and_restores_fonts(gui, qapp):
    window, settings = gui.window, gui.ctx.settings
    table = window.docking.docks["results.statevector"].widget().table
    assert window.updatesEnabled()
    settings.set("appearance.theme", "emerald-dark")
    for widget in (window.toolbar, gui.ctx.services["canvas_view"], table):
        assert widget.font().families()[0] == qapp.font().families()[0]
    assert window.updatesEnabled()
    window.setUpdatesEnabled(False)
    try:
        settings.set("appearance.theme", "studio-light")
        assert not window.updatesEnabled()
    finally:
        window.setUpdatesEnabled(True)
    qapp.processEvents()
    assert qapp.styleSheet() == gui.theme.stylesheet
    for widget in (window.statusBar(), table, table.horizontalHeader()):
        assert widget.font().pixelSize() == qapp.font().pixelSize()


def test_failed_theme_refresh_does_not_freeze_the_window(gui, monkeypatch):
    def fail(_tokens):
        assert not gui.window.updatesEnabled()
        raise RuntimeError("palette failed")

    gui.theme._applied = None
    with monkeypatch.context() as patch:
        patch.setattr("qcs.gui.theme.engine.build_palette", fail)
        with pytest.raises(RuntimeError, match="palette failed"):
            gui.theme.apply()
    assert gui.window.updatesEnabled()
    changed = []
    gui.theme.changed.connect(lambda _tokens: changed.append(True))
    gui.theme.apply()
    assert changed == [True]
    assert gui.window.updatesEnabled()


def test_commit_appearance_saves_and_applies_once(themed, monkeypatch) -> None:
    ctx, engine = themed
    ctx.settings.set("appearance.accent", "#d97757")
    calls = []
    save, apply = ctx.settings.save, engine.apply

    def save_once():
        calls.append("save")
        return save()

    def apply_once():
        calls.append("apply")
        return apply()

    monkeypatch.setattr(ctx.settings, "save", save_once)
    monkeypatch.setattr(engine, "apply", apply_once)
    edits = {"appearance.theme": "clay-dark", "appearance.font_size": 17}
    commit_appearance(ctx, edits, {"appearance.accent"})
    assert calls == ["save", "apply"]
    disk = json.loads(ctx.settings.path.read_text(encoding="utf-8"))["values"]
    assert {key: disk[key] for key in edits} == edits
    assert "appearance.accent" not in disk
    assert engine.tokens["mode"] == "dark"
    assert engine.tokens["font.size.base"] == 17
    assert calls == ["save", "apply"]


def test_reload_same_theme_applies_without_a_settings_write(themed, monkeypatch) -> None:
    ctx, engine = themed
    events = []
    monkeypatch.setattr(engine, "reload_themes", lambda: events.append("reload"))
    monkeypatch.setattr(engine, "apply", lambda: events.append("apply"))
    monkeypatch.setattr(ctx.settings, "save", lambda: events.append("save"))
    commit_appearance(
        ctx, {"appearance.theme": ctx.settings.get("appearance.theme")}, set(), reload_theme=True
    )
    assert events == ["reload", "apply"]


def test_failed_appearance_commit_keeps_original_settings_and_style(themed, monkeypatch) -> None:
    ctx, engine = themed
    ctx.settings.set("appearance.accent", "#d97757")
    original_disk = ctx.settings.path.read_bytes()
    original_token = engine.tokens["color.bg"]
    original_font_size = ctx.settings.get("appearance.font_size")
    events = []
    ctx.settings.committed.connect(lambda keys: events.append(("batch", keys)))
    ctx.settings.changed.connect(lambda key: events.append(("key", key)))
    save = ctx.settings.save

    def fail_save():
        raise PermissionError("settings file locked")

    monkeypatch.setattr(ctx.settings, "save", fail_save)
    edits = {"appearance.theme": "clay-dark", "appearance.font_size": 17}
    with pytest.raises(PermissionError, match="settings file locked"):
        commit_appearance(ctx, edits, {"appearance.accent"})
    assert ctx.settings.get("appearance.theme") == "studio-light"
    assert ctx.settings.get("appearance.font_size") == original_font_size
    assert ctx.settings.get("appearance.accent") == "#d97757"
    assert ctx.settings.path.read_bytes() == original_disk
    assert engine.tokens["color.bg"] == original_token
    assert events == []

    monkeypatch.setattr(ctx.settings, "save", save)
    commit_appearance(ctx, edits, {"appearance.accent"})
    assert engine.tokens["mode"] == "dark"
    assert len([ev for ev in events if ev[0] == "batch"]) == 1


def test_real_settings_replace_failure_leaves_no_partial_settings(themed, tmp_path) -> None:
    ctx, engine = themed
    existing = tmp_path / "blocked.json"
    existing.mkdir()
    original_path = ctx.settings.path
    original_style = engine.tokens["mode"]
    ctx.settings.path = existing
    with pytest.raises(OSError):
        commit_appearance(ctx, {"appearance.theme": "clay-dark"}, set())
    assert ctx.settings.get("appearance.theme") == "studio-light"
    assert engine.tokens["mode"] == original_style
    assert existing.is_dir()
    assert list(tmp_path.glob("blocked.json*.tmp")) == []

    ctx.settings.path = original_path
    commit_appearance(ctx, {"appearance.theme": "clay-dark"}, set())
    assert engine.tokens["mode"] == "dark"


class _Restyles(QObject):
    """數一個元件被重新套了幾次樣式。"""

    def __init__(self, widget) -> None:
        super().__init__()
        self.count = 0
        widget.installEventFilter(self)

    def eventFilter(self, _obj, event) -> bool:
        self.count += event.type() == QEvent.Type.StyleChange
        return False


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("appearance.theme", "studio-dark"),  # 只換顏色
        ("appearance.theme", "emerald-dark"),  # 連字型一起換
        ("appearance.font_size", 16),
    ],
)
def test_a_deep_widget_is_restyled_only_twice_per_switch(gui, qapp, key, value):
    # Qt 原地替換樣式表時，每個元件會隨著每一層父元件各重套一次；整個介面要停將近兩秒
    table = gui.window.docking.docks["results.statevector"].widget().table
    qapp.processEvents()
    watch = _Restyles(table.viewport())
    gui.ctx.settings.set(key, value)
    qapp.processEvents()  # 換配色的通知是延後送達的，那時也不能再重套一輪
    assert watch.count == 2  # 卸下舊的、套上新的


def test_fonts_follow_every_theme_in_a_row(gui, qapp):
    settings, window = gui.ctx.settings, gui.window
    for theme in ("paper", "studio-dark", "emerald-dark", "clay-light", "studio-light"):
        settings.set("appearance.theme", theme)
        qapp.processEvents()
        spacing = qapp.font().letterSpacing()
        stale = [w for w in window.findChildren(QWidget) if w.font().letterSpacing() != spacing]
        assert not stale, theme


def test_restyling_everything_does_not_wake_the_global_listeners(gui, qapp):
    # 換一次樣式表有六萬多個事件，逐一轉給 Python 就要多等 0.15 秒，而且沒有一個是監聽者要處理的
    table = gui.window.docking.docks["results.statevector"].widget().table

    class Listener(QObject):
        def __init__(self) -> None:
            super().__init__()
            self.seen = []

        def eventFilter(self, obj, event) -> bool:
            if obj is table:
                self.seen.append(event.type())
            return False

    listener = Listener()
    listen_app_events(listener, (QEvent.Type.StyleChange, QEvent.Type.EnabledChange))
    gui.ctx.settings.set("appearance.theme", "studio-dark")
    assert listener.seen == []
    table.setEnabled(False)  # 換完之後照常收得到
    assert listener.seen == [QEvent.Type.EnabledChange]
