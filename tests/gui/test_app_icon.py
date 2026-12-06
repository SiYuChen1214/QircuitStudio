"""應用程式圖示：檔案齊全、透明圓角、.ico 含各種尺寸、啟動時真的設給 QApplication。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from qcs.gui import app_icon as icon_module
from qcs.gui.app_icon import ICON_ICO, ICON_PNG, app_icon, set_windows_app_id

ROOT = Path(__file__).resolve().parents[2]


def test_icon_files_exist_and_corners_are_transparent() -> None:
    png = Image.open(ICON_PNG).convert("RGBA")
    assert png.size[0] == png.size[1] >= 256
    w, h = png.size
    # 四個角落（圓角方塊外面）要透明，不然桌面上會看到黑色方塊底；中心要不透明
    for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        assert png.getpixel(xy)[3] == 0, xy
    assert png.getpixel((w // 2, h // 2))[3] == 255


def test_ico_contains_the_sizes_windows_asks_for() -> None:
    sizes = set(Image.open(ICON_ICO).info["sizes"])
    assert {(16, 16), (24, 24), (32, 32), (48, 48), (256, 256)} <= sizes


def test_app_icon_loads(qapp) -> None:
    icon = app_icon()
    assert not icon.isNull()
    assert not icon.pixmap(32, 32).isNull()
    assert 256 in {s.width() for s in icon.availableSizes()}


def test_missing_files_fall_back_to_an_empty_icon(monkeypatch, tmp_path: Path, qapp) -> None:
    """圖檔不見（被人刪掉、打包漏掉）只是沒有圖示，不能讓程式當掉。"""
    monkeypatch.setattr(icon_module, "ICON_ICO", tmp_path / "nope.ico")
    monkeypatch.setattr(icon_module, "ICON_PNG", tmp_path / "nope.png")
    assert icon_module.app_icon().isNull()


def test_windows_app_id_is_not_set_when_packaged(monkeypatch) -> None:
    """打包版不設 AppUserModelID（設了，釘到工作列的捷徑和執行中的視窗會分成兩個圖示）。"""
    called: list[str] = []
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys.platform", "win32")

    class Shell32:
        def SetCurrentProcessExplicitAppUserModelID(self, value):
            called.append(value)

    class Windll:
        shell32 = Shell32()

    import ctypes

    monkeypatch.setattr(ctypes, "windll", Windll(), raising=False)
    set_windows_app_id()
    assert called == []


def test_spec_uses_the_same_ico_that_exists() -> None:
    spec = (ROOT / "tools" / "qircuit.spec").read_text(encoding="utf-8")
    assert 'icon=str(ROOT / "qcs" / "gui" / "assets" / "qircuit.ico")' in spec
    assert ICON_ICO.is_file()


@pytest.mark.parametrize("name", ["建立捷徑.bat"])
def test_dev_shortcut_script_sets_the_icon(name: str) -> None:
    text = (ROOT / "tools" / name).read_text(encoding="utf-8")
    assert "IconLocation" in text and "qircuit.ico" in text


def _load_generator():
    import importlib.util

    spec = importlib.util.spec_from_file_location("make_icon", ROOT / "tools" / "make_icon.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_icon_generator_picks_the_simple_variant_for_small_sizes() -> None:
    """48 px 以下電路會糊成一團，只放 Q；64 px 以上才放電路（H 與 CNOT）。"""
    gen = _load_generator()
    assert [gen.variant_for(s) for s in (16, 24, 32, 48, 64, 256)] == [
        "mini",
        "mini",
        "mini",
        "mini",
        "full",
        "full",
    ]
    assert gen.LAVENDER not in gen.build_svg("mini")
    assert gen.LAVENDER in gen.build_svg("full")


def test_each_ico_frame_is_rendered_for_its_own_size() -> None:
    """16 px 那張是專門渲染的純 Q，不是把大圖縮小：中央不會有電路的淡薰衣草色線條。"""
    ico = Image.open(ICON_ICO)
    ico.size = (16, 16)
    ico.load()
    import numpy as np

    pixels = np.asarray(ico.convert("RGBA"), dtype=int).reshape(-1, 4)
    lavender = np.array([0xE6, 0xDC, 0xFF])
    near = (pixels[:, 3] > 200) & (np.abs(pixels[:, :3] - lavender).max(axis=1) < 12)
    assert not near.any()
