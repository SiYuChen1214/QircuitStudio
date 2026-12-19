"""文件裡引用的截圖都要真的存在（圖被刪掉或改名，文件就會出現破圖）。

「截圖待補」的註解是專案慣例（CONVENTIONS.md：每個面向使用者的功能附截圖位置），所以這裡不禁止它，
只檢查已經寫成圖片連結的那些。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = [
    ROOT / "docs" / "使用說明.md",
    ROOT / "docs" / "外掛開發指南.md",
    ROOT / "docs" / "樣式片段指南.md",
]
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_every_image_link_points_to_an_existing_file(doc: Path) -> None:
    text = doc.read_text(encoding="utf-8")
    missing = [
        link
        for link in IMAGE.findall(text)
        if "://" not in link and not (doc.parent / link).is_file()
    ]
    assert not missing, missing


def test_the_screenshots_added_for_the_manual_are_used() -> None:
    """tools/screenshot_docs.py 產生的圖，文件都有用到（不然就是白放在 repo 裡）。"""
    text = (ROOT / "docs" / "使用說明.md").read_text(encoding="utf-8")
    for name in (
        "phase4-advanced.png",
        "phase4-advanced-city.png",
        "phase4-info.png",
        "phase5-noise-panel.png",
        "phase5-fake-backend.png",
        "phase5-mitigation.png",
        "phase5-compare.png",
        "phase5-scan.png",
        "phase6-transpile.png",
        "export-figures.png",
        "command-palette.png",
        "choose-interface.png",
        "beginner-bell.png",
        "beginner-matrix.png",
        "beginner-probabilities.png",
        "bell-demo.gif",
        "full-bell-light.png",
        "full-bell-dark.png",
        "phase6-plugin-backend.png",
        "phase6-plugin-export.png",
        "phase7-ibm-demo.png",
        "autosave-restore.png",
    ):
        assert f"screenshots/{name}" in text, name
