"""專案的門面：版本號只有一個真相、README 的連結不能指到不存在的檔案。"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

import qcs

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"


def test_version_in_pyproject_matches_the_package() -> None:
    """版本號在兩個地方（pyproject.toml 與 qcs/__init__.py）：改一個忘了另一個，就會對不上。"""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["version"] == qcs.__version__


def test_version_looks_like_a_version() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", qcs.__version__)


def test_readme_exists_and_has_the_essentials() -> None:
    text = README.read_text(encoding="utf-8")
    assert text.startswith("# Qircuit Studio")
    for heading in ("## 主要功能", "## 快速開始", "## 開發", "## 授權"):
        assert heading in text, heading


@pytest.mark.parametrize(
    "page",
    [README, *sorted((ROOT / "docs").glob("ROADMAP*.md")), ROOT / "docs" / "使用說明.md"],
    ids=lambda page: page.name,
)
def test_relative_links_point_to_existing_files(page: Path) -> None:
    text = page.read_text(encoding="utf-8")
    links = re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", text)
    relative = [link for link in links if "://" not in link]
    assert relative, f"{page.name} 應該連到說明文件"
    missing = [link for link in relative if not (page.parent / link).exists()]
    assert not missing, missing


def test_license_statement_matches_the_files() -> None:
    """README 說「沒有附授權」，專案裡就不能同時放一個 LICENSE 檔（兩者互相矛盾）。
    之後決定授權時，要同時改 README 和這個測試。"""
    text = README.read_text(encoding="utf-8")
    has_license_file = any(ROOT.glob("LICENSE*")) or any(ROOT.glob("COPYING*"))
    says_no_license = "沒有附授權" in text
    assert says_no_license != has_license_file
