"""應用程式圖示（視窗、工作列、Alt+Tab）。

圖檔在 `qcs/gui/assets/`，由 `tools/make_icon.py` 從 `tools/icon_source.webp` 產生（透明圓角、
多種尺寸）。.exe 檔案本身的圖示（檔案總管、桌面捷徑）是打包時由 `tools/qircuit.spec` 的 `icon=` 嵌進去的，
同一個 .ico；這裡處理的是「程式執行中」視窗要顯示的圖示。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon

ASSETS_DIR = Path(__file__).parent / "assets"
ICON_PNG = ASSETS_DIR / "qircuit.png"
ICON_ICO = ASSETS_DIR / "qircuit.ico"
APP_USER_MODEL_ID = "QCircuitStudio.QircuitStudio"


def app_icon() -> QIcon:
    """視窗圖示。.ico 內含多種尺寸，Qt 會依顯示大小挑最接近的；讀不到就退回 PNG。"""
    for path in (ICON_ICO, ICON_PNG):
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()


def set_windows_app_id() -> None:
    """用 Python 直接執行（開發時、桌面捷徑用 pythonw）的時候，Windows 工作列會把視窗歸在 Python 底下、
    顯示 Python 的圖示，不管 setWindowIcon 設了什麼。設定自己的 AppUserModelID，工作列才會用我們的圖示。

    打包成 .exe 之後**不要設**：那時工作列用 exe 本身（已嵌入圖示）；設了明確的 ID，
    使用者把桌面捷徑釘到工作列時，執行中的視窗反而不會和釘著的圖示合併成一個。
    """
    if sys.platform != "win32" or getattr(sys, "frozen", False):
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (OSError, AttributeError):  # 設不成只是工作列圖示不對，不能擋住啟動
        pass
