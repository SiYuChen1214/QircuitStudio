"""執行紀錄上的版本字串：非正式發佈版要帶 commit，才分得出兩份結果是不是同一版程式算的。

正式發佈版只顯示版本號（1.0.5），其他顯示成 1.0.5+7c8496c。
"""

from __future__ import annotations

import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from qcs import __version__

# 打包腳本（tools/build_exe.py）寫在打包結果裡；原始碼裡沒有這個檔案
STAMP = Path(__file__).with_name("build_commit.txt")
ROOT = Path(__file__).resolve().parents[1]


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(root), *args],
        text=True,
        timeout=5,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # pythonw 執行時不要閃黑視窗
    ).strip()


def source_commit(root: Path) -> str:
    """從 git 原始碼執行時的短 commit。正好是這一版的發佈標籤、或問不到時回傳空字串。"""
    if not (root / ".git").exists():
        return ""
    try:
        if f"v{__version__}" in _git(root, "tag", "--points-at", "HEAD").split():
            return ""
        return _git(root, "rev-parse", "--short=7", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return ""


@lru_cache(maxsize=1)
def display_version() -> str:
    try:
        commit = STAMP.read_text(encoding="utf-8").strip()
    except OSError:
        commit = "" if getattr(sys, "frozen", False) else source_commit(ROOT)
    return f"{__version__}+{commit}" if commit else __version__
