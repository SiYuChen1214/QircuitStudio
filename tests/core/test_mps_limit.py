"""取樣後端公布的 MPS 鍵維度上限，以及多少位元時可能要丟掉 Schmidt 係數（需要檢查有沒有失真）。"""

from __future__ import annotations

import pytest

from qcs.core.sim.backends import (
    DEFAULT_BACKEND,
    MPS_BACKEND,
    SAMPLING_BACKENDS,
    SamplingBackend,
    mps_options,
)


def test_builtin_mps_can_truncate_from_14_qubits_on() -> None:
    """切成兩半最多有 2^⌊n/2⌋ 個 Schmidt 係數：13 個位元是 64，剛好裝得下。"""
    backend = SAMPLING_BACKENDS.get(MPS_BACKEND)
    assert [n for n in range(1, 31) if backend.may_truncate(n)] == list(range(14, 31))


def test_default_aer_never_truncates() -> None:
    assert not SAMPLING_BACKENDS.get(DEFAULT_BACKEND).may_truncate(30)


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        (mps_options(max_bond_dimension=4), [6, 7, 8]),
        (mps_options(max_bond_dimension=None), []),
        (None, []),  # 不是用 AerSimulator 跑的外掛
    ],
)
def test_plugin_backend_is_judged_by_the_options_it_publishes(options, expected) -> None:
    backend = SamplingBackend("x", "x", lambda *_a: {}, owner="plugin", aer_options=options)
    assert [n for n in range(1, 9) if backend.may_truncate(n)] == expected


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        (mps_options(max_bond_dimension=4), 4),
        (mps_options(max_bond_dimension=None), None),
        # 不是 MPS 的方法用不到這個參數
        ((("method", "statevector"), ("matrix_product_state_max_bond_dimension", 4)), None),
        (None, None),
    ],
)
def test_bond_limit_is_read_from_the_published_mps_options(options, expected) -> None:
    backend = SamplingBackend("x", "x", lambda *_a: {}, owner="plugin", aer_options=options)
    assert backend.max_bond_dimension == expected
