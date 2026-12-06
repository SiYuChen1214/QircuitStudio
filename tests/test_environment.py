"""環境測試：已安裝的套件版本，必須和 requirements 檔一致（ROADMAP 階段 0 驗收）。"""

from __future__ import annotations

import re
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _pins(filename: str) -> list[tuple[str, str]]:
    pins = []
    for line in (ROOT / filename).read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if not line:
            continue
        m = re.fullmatch(r"([A-Za-z0-9_.\-]+)==([\w.\-]+)", line)
        assert m, f"{filename} 的這一行沒有用 == 鎖定版本：{line!r}"
        pins.append((m.group(1), m.group(2)))
    return pins


@pytest.mark.parametrize("filename", ["requirements.txt", "requirements-dev.txt"])
def test_installed_versions_match_requirements(filename: str) -> None:
    pins = _pins(filename)
    assert pins, f"{filename} 是空的"
    mismatched = []
    for name, wanted in pins:
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            mismatched.append(f"{name}: 沒有安裝（需要 {wanted}）")
            continue
        if installed != wanted:
            mismatched.append(f"{name}: 已安裝 {installed}，requirements 寫 {wanted}")
    assert not mismatched, "\n".join(mismatched)
