"""文件裡引用的截圖都要真的存在（圖被刪掉或改名，文件就會出現破圖）。

「截圖待補」的註解是專案慣例（CONVENTIONS.md：每個面向使用者的功能附截圖位置），所以這裡不禁止它，
只檢查已經寫成圖片連結的那些。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = [ROOT / "docs" / "使用說明.md", ROOT / "docs" / "擴充指南.md"]
# 更新紀錄記的是當時的狀況，裡面的連結不跟著檔案搬家
PAGES = [
    page
    for folder in (ROOT, ROOT / "docs", ROOT / ".github", ROOT / ".github" / "ISSUE_TEMPLATE")
    for page in sorted(folder.glob("*.md"))
    if page.name not in ("CHANGELOG.md", "CLAUDE.md")
]
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
LINK = re.compile(r"\]\(([^)\s]+)\)")
CODE = re.compile(r"^```.*?^```|`[^`\n]*`", re.DOTALL | re.MULTILINE)


def anchors(page: Path) -> set[str]:
    """GitHub 替每個標題產生的錨點：小寫、去標點、空白換成連字號，重複的依序加上編號。"""
    text = re.sub(r"^```.*?^```", "", page.read_text(encoding="utf-8"), flags=re.DOTALL | re.M)
    seen: dict[str, int] = {}
    out = set(re.findall(r'<a id="([^"]+)">', text))
    for title in re.findall(r"^#+ (.+)$", text, re.MULTILINE):
        slug = re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")
        out.add(f"{slug}-{seen[slug]}" if slug in seen else slug)
        seen[slug] = seen.get(slug, 0) + 1
    return out


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.name)
def test_every_image_link_points_to_an_existing_file(doc: Path) -> None:
    text = doc.read_text(encoding="utf-8")
    missing = [
        link
        for link in IMAGE.findall(text)
        if "://" not in link and not (doc.parent / link).is_file()
    ]
    assert not missing, missing


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_relative_link_leads_to_a_file_and_a_heading(page: Path) -> None:
    broken = []
    for link in LINK.findall(CODE.sub("", page.read_text(encoding="utf-8"))):
        if "://" in link or link.startswith("mailto:"):
            continue
        name, _, anchor = link.partition("#")
        target = (page.parent / name).resolve() if name else page
        if not target.exists() or (
            anchor and target.suffix == ".md" and anchor not in anchors(target)
        ):
            broken.append(link)
    assert not broken, broken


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
