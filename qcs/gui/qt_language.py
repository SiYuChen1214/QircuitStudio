"""Qt 自己的文字（對話框按鈕、輸入框的右鍵選單、顏色視窗、停靠分頁右鍵選單）跟著介面語言。

程式的字在 i18n 的 JSON；Qt 內建的字要另外載入 Qt 附的翻譯檔，沒有載入就一律是英文。
QtAds 停靠分頁的右鍵選單（Detach／Close／Close Others）另外用小型 QTranslator 補齊繁體中文。
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QTranslator

log = logging.getLogger(__name__)
_NAME = "QcsQtTranslator"
_ADS_NAME = "QcsAdsTranslator"

_ADS_TRANSLATIONS: dict[str, dict[tuple[str, str], str]] = {
    "zh_TW": {
        ("ads::CDockWidgetTab", "Detach"): "分離視窗",
        ("ads::CDockWidgetTab", "Close"): "關閉",
        ("ads::CDockWidgetTab", "Close Others"): "關閉其他分頁",
        ("QObject", "List All Tabs"): "列出所有分頁",
        ("QObject", "Close Tab"): "關閉分頁",
        ("QObject", "Close Active Tab"): "關閉目前分頁",
        ("QObject", "Detach Group"): "分離整組視窗",
        ("ads::CDockAreaTitleBar", "Close Group"): "關閉整組",
    },
}


class _AdsTranslator(QTranslator):
    """補齊 QtAds 分頁右鍵選單的介面翻譯。未收錄的字串回傳 None 讓 Qt 沿用原文。"""

    def __init__(self, mapping: dict[tuple[str, str], str], parent=None) -> None:
        super().__init__(parent)
        self._mapping = mapping

    def translate(self, context: str, source_text: str, disambiguation=None, n: int = -1):
        return self._mapping.get((context, source_text))


def translation_file(language: str) -> Path:
    """Qt 附的翻譯檔（打包後在 PySide6 的資料夾裡）。"""
    folder = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    return Path(folder) / f"qtbase_{language}.qm"


def translate_qt(app: QCoreApplication, language: str) -> bool:
    """換成這個語言，回傳有沒有載入翻譯檔。英文就是 Qt 的原文，不用載入。

    只影響之後建立的元件，所以要在任何視窗出現之前呼叫。"""
    for name in (_NAME, _ADS_NAME):
        previous = app.findChild(QTranslator, name)
        if previous is not None:
            app.removeTranslator(previous)
            previous.setParent(None)
    if language == "en":
        return False
    ads_map = _ADS_TRANSLATIONS.get(language)
    if ads_map:
        ads_translator = _AdsTranslator(ads_map, app)
        ads_translator.setObjectName(_ADS_NAME)
        app.installTranslator(ads_translator)
    translator = QTranslator(app)
    translator.setObjectName(_NAME)
    file = translation_file(language)
    if not translator.load(str(file)):
        log.warning("讀不到 Qt 的翻譯檔，內建按鈕與選單會是英文：%s", file)
        return False
    return app.installTranslator(translator)
