"""檢查核心套件有沒有新版（不需要 Qt）。

只做「查詢與比較」，不會自動升級：版本是鎖定的（requirements.txt），亂升可能讓程式壞掉；
打包版（exe）也不能用 pip 升級。查到新版只是提醒使用者，由使用者決定要不要升級。

隱私：只對 PyPI 公開的 JSON 介面送一個 GET（https://pypi.org/pypi/<套件>/json），
不帶任何使用者資料；User-Agent 用通用名稱。網路不通、逾時、回傳格式不對都靜靜略過，不打擾使用者。
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from importlib import metadata

log = logging.getLogger(__name__)

# 對應「PyPI 上的名稱」→「本機安裝時可能的發行名稱」（PySide6 在這裡裝的是 Essentials 版）
CHECKED_PACKAGES: dict[str, tuple[str, ...]] = {
    "qiskit": ("qiskit",),
    "qiskit-aer": ("qiskit-aer",),
    "qiskit-ibm-runtime": ("qiskit-ibm-runtime",),
    "PySide6": ("PySide6-Essentials", "PySide6"),
}
PYPI_URL = "https://pypi.org/pypi/{name}/json"
USER_AGENT = "QircuitStudio-update-check"
TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class PackageUpdate:
    name: str  # PyPI 上的名稱
    installed: str
    latest: str


def parse_version(text: str) -> tuple[int, ...]:
    """「2.6.2」→(2, 6, 2)。遇到非數字的尾巴（2.7.0rc1、.post1）就只看前面的數字，
    所以預先發行版和同號的正式版視為同一版：只提醒正式版，不為預先發行版吵人。"""
    numbers: list[int] = []
    for part in text.strip().split("."):
        match = re.match(r"\d+", part)
        if match is None:
            break
        numbers.append(int(match.group()))
        if match.end() != len(part):
            break
    return tuple(numbers)


def is_newer(latest: str, installed: str) -> bool:
    """latest 比 installed 新嗎。任何一邊看不懂就當作不新（寧可不提醒，也不誤報）。"""
    a, b = parse_version(latest), parse_version(installed)
    if not a or not b:
        return False
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def installed_version(dist_names: Sequence[str]) -> str | None:
    for name in dist_names:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return None


def fetch_latest(name: str, timeout: float = TIMEOUT_SECONDS) -> str | None:
    """PyPI 上這個套件的最新正式版；查不到（沒網路、逾時、格式不對）回傳 None。"""
    request = urllib.request.Request(
        PYPI_URL.format(name=name),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.load(response)
        version = data["info"]["version"]
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as exc:
        log.info("查詢 %s 的最新版失敗：%s", name, exc)
        return None
    return version if isinstance(version, str) and parse_version(version) else None


def find_updates(
    packages: dict[str, tuple[str, ...]] = CHECKED_PACKAGES,
    *,
    fetch: Callable[[str], str | None] = fetch_latest,
    installed: Callable[[Sequence[str]], str | None] = installed_version,
) -> tuple[list[PackageUpdate], bool]:
    """回傳（有新版的套件, 是否每個套件都查成功）。沒裝的套件略過；只有全部查成功才算「今天查過了」。"""
    updates: list[PackageUpdate] = []
    complete = True
    for name, dist_names in packages.items():
        current = installed(dist_names)
        if current is None:
            continue
        latest = fetch(name)
        if latest is None:
            complete = False
            continue
        if is_newer(latest, current):
            updates.append(PackageUpdate(name, current, latest))
    return updates, complete


def is_due(last_check: str, today: date) -> bool:
    """每天最多查一次：上次查的日期（YYYY-MM-DD）不是今天就該查。空的或看不懂的日期＝該查。"""
    try:
        return date.fromisoformat(last_check) != today
    except ValueError:
        return True


def upgrade_command(updates: Sequence[PackageUpdate]) -> str:
    """給使用者複製的升級指令（在專案資料夾的虛擬環境裡執行）。"""
    # PySide6 本專案裝的是 Essentials 版：直接升級「PySide6」會多裝一整套用不到的模組
    names = " ".join(CHECKED_PACKAGES.get(u.name, (u.name,))[0] for u in updates)
    return f".venv\\Scripts\\python.exe -m pip install --upgrade {names}"
