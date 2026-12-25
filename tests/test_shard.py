"""tests/conftest.py 的 --shard：CI 把 GUI 測試分給好幾台機器同時跑，不能漏掉或重複任何一個測試。"""

from __future__ import annotations

import pytest

from tests.conftest import in_shard, parse_shard

NODEIDS = [f"tests/gui/test_x.py::test_{i}[{i % 7}]" for i in range(500)]


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_the_shards_together_are_every_test_exactly_once(n: int) -> None:
    for nodeid in NODEIDS:
        owners = [k for k in range(1, n + 1) if in_shard(nodeid, k, n)]
        assert len(owners) == 1, (nodeid, owners)


def test_two_shards_are_roughly_the_same_size() -> None:
    first = sum(in_shard(nodeid, 1, 2) for nodeid in NODEIDS)
    assert 200 < first < 300


@pytest.mark.parametrize("text", ["0/2", "3/2", "1", "a/b", "1/0"])
def test_a_bad_shard_is_a_usage_error(text: str) -> None:
    with pytest.raises(pytest.UsageError):
        parse_shard(text)


def test_a_good_shard_parses() -> None:
    assert parse_shard("2/2") == (2, 2)
