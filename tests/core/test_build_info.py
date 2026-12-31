"""執行紀錄分得出未發佈版本與公開版（issue #81）。"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from qcs import __version__, build_info
from qcs.core.model.experiment import Experiment
from qcs.core.sim.versions import runtime_versions

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def fresh_cache():
    build_info.display_version.cache_clear()
    yield
    build_info.display_version.cache_clear()


def git(root: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.check_output(["git", *identity, "-C", str(root), *args], text=True).strip()


def test_a_source_checkout_shows_its_commit_unless_it_is_the_release(tmp_path) -> None:
    git(tmp_path, "init", "-q")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "a")
    head = git(tmp_path, "rev-parse", "--short=7", "HEAD")
    assert build_info.source_commit(tmp_path) == head
    git(tmp_path, "tag", f"v{__version__}")
    assert build_info.source_commit(tmp_path) == ""


def test_a_source_archive_without_git_shows_only_the_version(tmp_path) -> None:
    assert build_info.source_commit(tmp_path) == ""


@pytest.mark.parametrize(
    ("stamp", "expected"), [("7c8496c\n", f"{__version__}+7c8496c"), ("", __version__)]
)
def test_the_run_record_uses_the_stamp_of_a_packaged_build(
    tmp_path, monkeypatch, stamp, expected
) -> None:
    file = tmp_path / "build_commit.txt"
    file.write_text(stamp, encoding="utf-8")
    monkeypatch.setattr(build_info, "STAMP", file)
    assert runtime_versions(Experiment())["Qircuit Studio"] == expected


@pytest.mark.parametrize(
    ("official", "ref", "expected"),
    [("", "a" * 40, "a" * 7), ("1", "a" * 40, ""), ("", "main", "")],
)
def test_the_build_script_stamps_only_unreleased_builds(
    tmp_path, monkeypatch, official, ref, expected
) -> None:
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    monkeypatch.setenv("QCS_OFFICIAL_BUILD", official)
    import build_exe

    build_exe.stamp_commit(tmp_path, ref)
    stamp = tmp_path / "_internal" / "qcs" / "build_commit.txt"
    assert stamp.read_text(encoding="utf-8") == expected


def test_the_release_workflow_marks_the_build_official() -> None:
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert 'QCS_OFFICIAL_BUILD: "1"' in workflow
