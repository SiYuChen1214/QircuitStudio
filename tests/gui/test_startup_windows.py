"""啟動時只能看到啟動畫面和主視窗：不可以有沒放進版面的 widget 自己變成獨立視窗。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QWidget

from qcs.gui.app import SPLASH_W, make_splash
from tests.gui.conftest import make_gui

pytestmark = pytest.mark.gui


class _WindowShowSpy(QObject):
    """記錄所有以「頂層視窗」身分顯示的 widget。"""

    def __init__(self) -> None:
        super().__init__()
        self.shown: list[str] = []

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
            self.shown.append(f"{type(obj).__name__}({obj.objectName()!r})")
        return False


def test_building_main_window_shows_no_stray_top_level_windows(qapp, qtbot, paths) -> None:
    spy = _WindowShowSpy()
    qapp.installEventFilter(spy)
    try:
        gui = make_gui(qapp, qtbot, paths)
        gui.window.show()
        qtbot.waitExposed(gui.window)
    finally:
        qapp.removeEventFilter(spy)
    assert spy.shown == ["MainWindow('MainWindow')"]


@pytest.mark.parametrize(
    ("key", "first_family", "px_range", "bold"),
    [
        ("title", "Inter", (98, 104), True),  # 字標主體 Qircuit：約 58 px
        ("brand", "Inter", (40, 44), False),  # 字標次要 Studio：約 24 px
        ("subtitle", "Noto Sans TC", (31, 35), False),  # 中文副標：約 19 px
        ("status", "SF Mono", (21, 25), False),  # 初始化狀態：約 13 px，等寬
        ("version", "SF Mono", (21, 25), False),  # 版本號：約 13 px，等寬
    ],
)
def test_splash_text_follows_font_spec(qapp, key, first_family, px_range, bold) -> None:
    """規格：英文用 Inter、中文副標 Noto Sans TC、狀態與版本號 SF Mono；大小是 175% 螢幕上的實際像素。
    字標有層級：Qircuit（主體，Bold）遠大於 Studio（次要，Regular）。"""
    from qcs.gui.app import SPLASH_REF_SCALE, SPLASH_TEXT

    spec = SPLASH_TEXT[key]
    assert spec.families[0] == first_family
    assert spec.bold is bold
    font = spec.font()
    real_px = font.pixelSize() * SPLASH_REF_SCALE
    # 邏輯像素是整數，四捨五入後最多差半個邏輯像素（約 0.9 實際像素）
    assert px_range[0] - 0.9 <= real_px <= px_range[1] + 0.9
    assert (font.weight() >= font.Weight.Bold) is bold


def test_the_wordmark_has_a_type_hierarchy() -> None:
    from qcs.gui.app import SPLASH_TEXT

    assert SPLASH_TEXT["title"].spec_px >= 2 * SPLASH_TEXT["brand"].spec_px
    assert SPLASH_TEXT["title"].bold and not SPLASH_TEXT["brand"].bold


def test_splash_uses_new_app_name_and_device_pixel_ratio(qapp, qtbot, paths) -> None:
    gui = make_gui(qapp, qtbot, paths)
    assert gui.ctx.tr("app.name") == "Qircuit Studio"
    splash = make_splash(qapp, gui.theme, gui.ctx.tr("app.name"), gui.ctx.tr("app.subtitle"))
    qtbot.addWidget(splash)
    pix = splash.pixmap()
    # 圖的實際像素＝邏輯寬度 × 螢幕縮放，才不會被系統放大而變糊
    assert pix.width() == round(SPLASH_W * pix.devicePixelRatio())
