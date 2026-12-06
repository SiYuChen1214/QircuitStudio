"""啟動時填滿螢幕：預設開啟（設定 window.start_filled），關掉就用一般大小的視窗。"""

from __future__ import annotations

import pytest

from tests.gui.test_autosave import run_startup


def test_the_setting_defaults_to_on(gui) -> None:
    assert gui.ctx.settings.get("window.start_filled") is True


@pytest.mark.parametrize("filled", [True, False])
def test_startup_fills_the_screen_only_when_the_setting_is_on(
    qapp, qtbot, paths, monkeypatch, filled
) -> None:
    from qcs.app.settings import Settings

    original = Settings.get

    def get(self, key):
        return filled if key == "window.start_filled" else original(self, key)

    monkeypatch.setattr(Settings, "get", get)
    window, _asked = run_startup(qapp, qtbot, paths, monkeypatch, "discard")
    try:
        assert window.filled is filled
    finally:
        window.close()
