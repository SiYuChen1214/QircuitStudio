"""介面文字（i18n）。

程式裡不寫死中文，一律用鍵（key）向字串表要文字。語言檔是這個資料夾裡的 `<語言代碼>.json`（zh_TW、en）；
每種語言的鍵必須一模一樣，有測試檢查（tests/app/test_i18n_complete.py）。新增文字時，每個語言檔都要加。
"""

from qcs.app.i18n.catalog import DEFAULT_LANGUAGE, Catalog, available_languages

__all__ = ["DEFAULT_LANGUAGE", "Catalog", "available_languages"]
