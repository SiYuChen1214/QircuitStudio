"""Qt 自己的文字（對話框按鈕、輸入框的右鍵選單、顏色視窗）跟著介面語言。

程式的字在 i18n 的 JSON；Qt 內建的字要另外載入 Qt 附的翻譯檔，沒有載入就一律是英文。
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QTranslator

log = logging.getLogger(__name__)
_NAME = "QcsQtTranslator"


def translation_file(language: str) -> Path:
    """Qt 附的翻譯檔（打包後在 PySide6 的資料夾裡）。"""
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    return Path(folder) / f"qtbase_{language}.qm"


def translate_qt(app: QCoreApplication, language: str) -> bool:
    """換成這個語言，回傳有沒有載入翻譯檔。英文就是 Qt 的原文，不用載入。

    只影響之後建立的元件，所以要在任何視窗出現之前呼叫。"""
    previous = app.findChild(QTranslator, _NAME)
    if previous is not None:
        app.removeTranslator(previous)
        previous.setParent(None)
    if language == "en":
        return False
    translator = QTranslator(app)
    translator.setObjectName(_NAME)
    file = translation_file(language)
    if not translator.load(str(file)):
        log.warning("讀不到 Qt 的翻譯檔，內建按鈕與選單會是英文：%s", file)
        return False
    return app.installTranslator(translator)
