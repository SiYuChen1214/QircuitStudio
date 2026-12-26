"""CI 的設定檔：分片不能漏掉測試，「只改文件就不跑」的條件不能擋到程式。"""

from __future__ import annotations

import re
from fnmatch import fnmatch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
CHECKS = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
GUI = (WORKFLOWS / "gui.yml").read_text(encoding="utf-8")


def ignored_paths() -> list[str]:
    """push 與 pull_request 各寫一份，要一樣。"""
    lists = [
        re.findall(r'- "([^"]+)"', block)
        for block in re.findall(r"paths-ignore:\n((?: +- .+\n)+)", GUI)
    ]
    assert len(lists) == 2 and lists[0] == lists[1]
    return lists[0]


def test_the_shard_count_follows_the_number_of_machines() -> None:
    """N 寫死的話，只改機器數會有測試沒有任何一台跑，而且 CI 仍然是綠的。"""
    machines = re.search(r"shard: \[([\d, ]+)\]", GUI)
    assert machines
    numbers = [int(n) for n in machines[1].split(",")]
    assert numbers == list(range(1, len(numbers) + 1))
    assert "--shard ${{ matrix.shard }}/${{ strategy.job-total }}" in GUI


def test_every_quick_and_gui_test_runs_somewhere() -> None:
    assert '-m "not slow and not gui"' in CHECKS
    assert '-m "gui and not slow"' in GUI


def test_only_documentation_skips_the_gui_tests() -> None:
    patterns = ignored_paths()
    code = [
        path.relative_to(ROOT).as_posix()
        for top in ("qcs", "plugins", "tests", "tools", ".github/workflows")
        for path in (ROOT / top).rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    ]
    code += ["main.py", "pyproject.toml", "requirements.txt"]
    skipped = [name for name in code if any(fnmatch(name, p) for p in patterns)]
    assert not skipped
    assert any(fnmatch("docs/使用說明.md", p) for p in patterns)
    assert any(fnmatch("CHANGELOG.md", p) for p in patterns)


def test_gui_tests_that_read_the_docs_also_run_when_only_the_docs_change() -> None:
    readers = [
        f"tests/gui/{path.name}"
        for path in sorted((ROOT / "tests" / "gui").glob("test_*.py"))
        if re.search(r'"docs"|docs/', path.read_text(encoding="utf-8"))
    ]
    assert readers
    assert [name for name in readers if name not in CHECKS] == []


def test_a_release_stops_while_changelog_entries_are_still_waiting() -> None:
    """沒併進 CHANGELOG.md 的紀錄不會放進打包版，要在打包之前就停下來。"""
    release = (WORKFLOWS / "release.yml").read_text(encoding="utf-8")
    assert "python tools/changelog.py --check" in release
    assert release.index("tools/changelog.py --check") < release.index("tools/build_exe.py")
