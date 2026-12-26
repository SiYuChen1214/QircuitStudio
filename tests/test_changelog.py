"""變更紀錄一筆一個檔案（changelog.d/），發佈前由 tools/changelog.py 併進 CHANGELOG.md。"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

PAGE = """\
# 變更紀錄（CHANGELOG）

說明。

## 2026-12-25（v1.0.3 就有的問題，未發佈）

### 修正

- 內文寫到，未發佈。

## 2026-12-23（v1.0.3）

### 新增

- 丙

## 2026-12-22（上一版以前的，未發佈）

### 新增

- 丁
"""


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("changelog", ROOT / "tools" / "changelog.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def project(root: Path, entries: dict[str, str]) -> Path:
    """只有更新紀錄的小專案。回傳 CHANGELOG.md。"""
    folder = root / "changelog.d"
    folder.mkdir()
    for name, text in {"README.md": "# 寫法\n", **entries}.items():
        (folder / name).write_text(text, encoding="utf-8")
    page = root / "CHANGELOG.md"
    page.write_text(PAGE, encoding="utf-8")
    return page


def test_entries_are_merged_by_date_and_labelled_with_the_version(tool, tmp_path) -> None:
    """改用小檔案之前就寫在 CHANGELOG.md 的，這次也標上版本；上一版以前的維持原樣。

    標題以舊版本號開頭的紀錄，不能當成「上一版」。
    """
    page = project(
        tmp_path,
        {
            "2026-12-26-b.md": "## 2026-12-26（v1.0.3 的檔案）\n\n### 修正\n\n- 乙\n",
            "2026-12-26-a.md": "## 2026-12-26（第一筆）\n\n### 新增\n\n- 甲\n\n### 修正\n\n- 甲二\n",
            "2026-12-24-c.md": "## 2026-12-24（比較早的）\n\n### 修改\n\n- 戊\n",
        },
    )
    tool.merge(tmp_path, "1.0.4")
    assert (
        page.read_text(encoding="utf-8")
        == """\
# 變更紀錄（CHANGELOG）

說明。

## 2026-12-26（v1.0.3 的檔案，v1.0.4）

### 修正

- 乙

## 2026-12-26（第一筆，v1.0.4）

### 新增

- 甲

### 修正

- 甲二

## 2026-12-25（v1.0.3 就有的問題，v1.0.4）

### 修正

- 內文寫到，未發佈。

## 2026-12-24（比較早的，v1.0.4）

### 修改

- 戊

## 2026-12-23（v1.0.3）

### 新增

- 丙

## 2026-12-22（上一版以前的，未發佈）

### 新增

- 丁
"""
    )
    assert [p.name for p in (tmp_path / "changelog.d").iterdir()] == ["README.md"]


TODAY = "2026-12-26-x.md"
ITEM = "### 修正\n\n- 甲\n"


@pytest.mark.parametrize(
    "name, text",
    [
        pytest.param(TODAY, ITEM, id="no-heading"),
        pytest.param(TODAY, f"## 2026-12-26 (半形括號)\n\n{ITEM}", id="half-width-brackets"),
        pytest.param(TODAY, f"## 2026-12-25（日期和檔名不同）\n\n{ITEM}", id="other-date"),
        pytest.param(TODAY, f"## 2026-12-26（標題，未發佈）\n\n{ITEM}", id="labelled-by-hand"),
        pytest.param(TODAY, "## 2026-12-26（標題）\n\n- 甲\n", id="no-kind"),
        pytest.param(TODAY, "## 2026-12-26（標題）\n\n### 測試\n\n- 甲\n", id="unknown-kind"),
        pytest.param(
            TODAY,
            f"## 2026-12-26（一）\n\n{ITEM}\n## 2026-12-26（二）\n\n{ITEM}",
            id="two-in-one-file",
        ),
        # 年份打錯：檔名和標題一致，但比所有紀錄都早，會被放到最後面沒有人看到
        pytest.param("2020-01-01-x.md", f"## 2020-01-01（標題）\n\n{ITEM}", id="wrong-year"),
    ],
)
def test_a_badly_written_entry_stops_the_merge_before_anything_changes(
    tool, tmp_path, name, text
) -> None:
    good = {"2026-12-24-good.md": f"## 2026-12-24（沒問題的）\n\n{ITEM}"}
    page = project(tmp_path, {**good, name: text})
    with pytest.raises(SystemExit, match=name):
        tool.merge(tmp_path, "1.0.4")
    assert page.read_text(encoding="utf-8") == PAGE
    assert len(list((tmp_path / "changelog.d").iterdir())) == 3


def test_every_entry_in_this_project_can_be_merged(tool, tmp_path) -> None:
    """寫錯的紀錄在 PR 就擋下來，不要等到發佈才發現。"""
    shutil.copytree(ROOT / "changelog.d", tmp_path / "changelog.d")
    shutil.copy2(ROOT / "CHANGELOG.md", tmp_path)
    tool.merge(tmp_path, "9.9.9")
    assert [p.name for p in (tmp_path / "changelog.d").iterdir()] == ["README.md"]


def test_the_check_before_a_release_fails_until_every_entry_is_merged(tmp_path) -> None:
    project(tmp_path, {"2026-12-26-a.md": f"## 2026-12-26（一筆）\n\n{ITEM}"})
    script = tmp_path / "tools" / "changelog.py"
    script.parent.mkdir()
    shutil.copy2(ROOT / "tools" / "changelog.py", script)

    def run(argument: str) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        command = [sys.executable, str(script), argument]
        return subprocess.run(command, capture_output=True, encoding="utf-8", env=env)

    waiting = run("--check")
    assert waiting.returncode != 0 and "2026-12-26-a.md" in waiting.stderr
    assert run("1.0").returncode != 0  # 版本號打錯不能標上去
    merged = run("v1.0.4")
    assert merged.returncode == 0, merged.stderr
    assert "（一筆，v1.0.4）" in (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")
    assert run("--check").returncode == 0
