"""冒煙測試模式（`main.py --smoke`）本身要正常：打包版的驗收就靠它。

用子行程跑（和使用者實際的用法一樣），不在測試行程裡建主視窗與工作行程。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = {
    "版本",
    "啟動與引擎載入",
    "Bell 模擬（Aer 與解析值）",
    "工作行程（spawn）",
    "資源檔（語言、主題、樣式）",
    "假後端與雜訊模擬",
    "轉譯檢視核心",
    "OpenQASM 3 匯入",
    "圖片匯出格式",
    "外掛探索與啟用",
    "keyring 後端",
    "主視窗與面板",
}


@pytest.mark.slow
def test_smoke_passes_from_source(tmp_path: Path) -> None:
    out = tmp_path / "report.json"
    done = subprocess.run(
        [sys.executable, str(ROOT / "main.py"), "--smoke", "--smoke-out", str(out)],
        cwd=ROOT,
        capture_output=True,
        timeout=600,
    )
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["ok"], report["failed"]
    assert done.returncode == 0
    assert {c["name"] for c in report["checks"]} == EXPECTED
    assert [c["name"] for c in report["checks"]][:2] == ["版本", "啟動與引擎載入"]
    assert report["frozen"] is False
    detail = next(c["detail"] for c in report["checks"] if c["name"] == "主視窗與面板")
    assert all(step in detail for step in ("Bell", ".qcs 第 8／9 版", "MPS", "PNG"))
    assert "機率與計數長條圖" in detail
    assert "執行紀錄與腳本" in detail


def test_smoke_does_not_touch_real_data_folder() -> None:
    """冒煙測試用暫存的 data\\；真正的設定不能被它改到（只看程式碼用的是 AppPaths(…, temp)）。"""
    source = (ROOT / "qcs" / "smoke.py").read_text(encoding="utf-8")
    assert "resolve_paths(" not in source  # resolve_paths 會建立真正的 data\ 資料夾
    assert "keyring.set_password" not in source and "get_password" not in source


def test_resource_check_names_missing_style_even_when_others_load(monkeypatch) -> None:
    from qcs import smoke
    from qcs.app.style import themes

    available = themes.load_brand_themes()
    del available["halo-light"]
    monkeypatch.setattr(themes, "load_brand_themes", lambda: available)
    with pytest.raises(AssertionError, match="halo-light"):
        smoke.check_resources()


def test_resource_check_notices_a_missing_qt_translation(monkeypatch, tmp_path: Path) -> None:
    """少了 Qt 的翻譯檔不會有任何錯誤，只是中文介面的按鈕和右鍵選單變成英文。"""
    from qcs import smoke
    from qcs.gui import qt_language

    monkeypatch.setattr(qt_language, "translation_file", lambda language: tmp_path / language)
    with pytest.raises(AssertionError, match="Qt"):
        smoke.check_resources()


@pytest.mark.parametrize("fmt", ["pdf", "svg"])
def test_figure_format_check_notices_a_missing_matplotlib_backend(monkeypatch, fmt) -> None:
    """打包版漏收輸出模組時只有存檔那一刻才會出錯，啟動檢查要能發現。"""
    from matplotlib import backend_bases

    from qcs import smoke

    assert "PDF" in smoke.check_figure_formats()
    # matplotlib 存過一次就記住輸出類別，要換回模組名稱才會重新載入
    module = f"matplotlib.backends.backend_{fmt}"
    monkeypatch.setitem(backend_bases._default_backends, fmt, module)
    monkeypatch.setitem(sys.modules, module, None)
    with pytest.raises(ImportError, match=f"backend_{fmt}"):
        smoke.check_figure_formats()
