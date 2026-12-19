"""套件新版檢查的核心：版本比較、查詢 PyPI（假的網路）、每天最多一次。不連真的網路。"""

from __future__ import annotations

import io
import json
import urllib.error
from datetime import date

import pytest

from qcs.app import update_check as uc
from qcs.app.update_check import (
    PackageUpdate,
    fetch_latest,
    find_updates,
    is_due,
    is_newer,
    parse_version,
    upgrade_command,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2.6.2", (2, 6, 2)),
        ("0.18.4", (0, 18, 4)),
        ("2.7.0rc1", (2, 7, 0)),
        ("1.0.post1", (1, 0)),
        ("abc", ()),
    ],
)
def test_parse_version(text: str, expected: tuple[int, ...]) -> None:
    assert parse_version(text) == expected


@pytest.mark.parametrize(
    ("latest", "installed", "newer"),
    [
        ("2.7.0", "2.6.2", True),
        ("2.10.0", "2.9.9", True),  # 不能當字串比：「2.10」比「2.9」新
        ("2.6.2", "2.6.2", False),
        ("2.6", "2.6.0", False),  # 位數不同但相等
        ("2.6.1", "2.6.2", False),  # 本機比 PyPI 還新（例如測試版）：不提醒
        ("2.7.0rc1", "2.7.0", False),  # 預先發行版和同號正式版視為同一版
        ("garbage", "2.6.2", False),  # 看不懂就不誤報
        ("2.7.0", "", False),
    ],
)
def test_is_newer(latest: str, installed: str, newer: bool) -> None:
    assert is_newer(latest, installed) is newer


def test_find_updates_reports_only_newer_packages_and_skips_missing_ones() -> None:
    packages = {"a": ("a",), "b": ("b",), "c": ("c",)}
    latest = {"a": "2.0.0", "b": "1.0.0", "c": "9.9.9"}
    present = {"a": "1.0.0", "b": "1.0.0"}  # c 沒裝
    updates, complete = find_updates(
        packages, fetch=latest.get, installed=lambda dists: present.get(dists[0])
    )
    assert updates == [PackageUpdate("a", "1.0.0", "2.0.0")]
    assert complete


def test_a_failed_lookup_marks_the_check_incomplete_but_keeps_the_others() -> None:
    packages = {"a": ("a",), "b": ("b",)}
    updates, complete = find_updates(
        packages,
        fetch=lambda name: "2.0.0" if name == "a" else None,
        installed=lambda _d: "1.0.0",
    )
    assert [u.name for u in updates] == ["a"]
    assert not complete  # 沒查成的套件：今天不算查過，下次開程式再試


def test_is_due_checks_at_most_once_a_day() -> None:
    today = date(2026, 12, 19)
    assert is_due("", today)
    assert is_due("2026-12-18", today)
    assert not is_due("2026-12-19", today)
    assert is_due("not a date", today)


def test_upgrade_command_uses_the_installed_distribution_name() -> None:
    cmd = upgrade_command(
        [PackageUpdate("qiskit", "2.6.2", "2.7.0"), PackageUpdate("PySide6", "6.12.0", "6.13.0")]
    )
    assert cmd.endswith("pip install --upgrade qiskit PySide6-Essentials")


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _patch_urlopen(monkeypatch, body: bytes | Exception):
    seen = {}

    def fake(request, timeout=None):
        seen["url"], seen["agent"], seen["timeout"] = (
            request.full_url,
            request.get_header("User-agent"),
            timeout,
        )
        if isinstance(body, Exception):
            raise body
        return _FakeResponse(body)

    monkeypatch.setattr(uc.urllib.request, "urlopen", fake)
    return seen


def test_fetch_latest_reads_the_version_and_sends_nothing_personal(monkeypatch) -> None:
    seen = _patch_urlopen(monkeypatch, json.dumps({"info": {"version": "2.7.0"}}).encode())
    assert fetch_latest("qiskit") == "2.7.0"
    assert seen["url"] == "https://pypi.org/pypi/qiskit/json"
    assert seen["agent"] == uc.USER_AGENT  # 通用名稱，不帶使用者或專案資訊
    assert seen["timeout"] == uc.TIMEOUT_SECONDS


@pytest.mark.parametrize(
    "body",
    [
        urllib.error.URLError("offline"),
        TimeoutError("slow"),
        b"not json",
        b"{}",
        json.dumps({"info": {"version": 5}}).encode(),
        json.dumps({"info": {"version": "weird"}}).encode(),
    ],
)
def test_fetch_latest_returns_none_instead_of_raising(monkeypatch, body) -> None:
    _patch_urlopen(monkeypatch, body)
    assert fetch_latest("qiskit") is None


def test_the_checked_packages_are_the_ones_the_project_pins() -> None:
    """要檢查的套件名單和 requirements.txt 對得上，改名或換套件時這裡會提醒。"""
    from pathlib import Path

    pins = {
        line.split("==")[0].strip().lower().replace("_", "-")
        for line in (Path(__file__).parents[2] / "requirements.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if "==" in line and not line.startswith("#")
    }
    for dists in uc.CHECKED_PACKAGES.values():
        assert any(d.lower() in pins for d in dists), dists
