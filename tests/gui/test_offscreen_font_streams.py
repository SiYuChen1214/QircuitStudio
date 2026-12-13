"""Windows 離屏測試的串流上限：不更動原生 Qt 或其他作業系統。"""

import ctypes
from unittest.mock import Mock

import pytest

from tests.gui.conftest import _reserve_offscreen_font_streams


@pytest.mark.parametrize(
    ("system", "qpa"),
    [("linux", "offscreen"), ("darwin", "offscreen"), ("win32", "windows")],
)
def test_other_platforms_leave_the_runtime_alone(monkeypatch, system, qpa) -> None:
    load = Mock()
    monkeypatch.setattr(ctypes, "CDLL", load)
    _reserve_offscreen_font_streams(system, qpa)
    load.assert_not_called()


@pytest.mark.parametrize("existing", [512, 2048, 4096])
def test_windows_offscreen_only_raises_a_low_limit(monkeypatch, existing) -> None:
    crt = Mock()
    crt._getmaxstdio.return_value = existing
    crt._setmaxstdio.return_value = 2048
    load = Mock(return_value=crt)
    monkeypatch.setattr(ctypes, "CDLL", load)
    _reserve_offscreen_font_streams("win32", "offscreen:fontengine=freetype")
    load.assert_called_once_with("ucrtbase.dll")
    if existing < 2048:
        crt._setmaxstdio.assert_called_once_with(2048)
    else:
        crt._setmaxstdio.assert_not_called()


def test_a_failed_reservation_is_reported(monkeypatch) -> None:
    crt = Mock()
    crt._getmaxstdio.return_value = 512
    crt._setmaxstdio.return_value = -1
    monkeypatch.setattr(ctypes, "CDLL", Mock(return_value=crt))
    with pytest.raises(pytest.fail.Exception, match="串流上限"):
        _reserve_offscreen_font_streams("win32", "offscreen")
