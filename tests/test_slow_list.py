"""tests/conftest.py 的 SLOW_TESTS 名單：名單裡的每個名字都要真的有這個測試。

測試被改名或刪掉之後，名單裡留著舊名字，那個測試（或它改名後的版本）就默默不再被標成 slow，
`pytest -m "not slow"` 又會變慢，而且沒有人會發現。
"""

from __future__ import annotations

from pathlib import Path

from tests.conftest import SLOW_TESTS

TESTS = Path(__file__).resolve().parent


def test_every_name_in_the_slow_list_exists() -> None:
    sources = "\n".join(p.read_text(encoding="utf-8") for p in TESTS.rglob("test_*.py"))
    missing = sorted(name for name in SLOW_TESTS if f"def {name}(" not in sources)
    assert not missing, missing
