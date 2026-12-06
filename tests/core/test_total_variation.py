"""與理想分布的差異（總變差距離）。"""

from __future__ import annotations

import pytest

from qcs.core.analysis import total_variation_distance


def test_identical_distributions_have_zero_distance_even_with_different_shot_counts() -> None:
    assert total_variation_distance({"00": 50, "11": 50}, {"00": 500, "11": 500}) == 0.0


def test_disjoint_distributions_have_distance_one() -> None:
    assert total_variation_distance({"01": 100}, {"10": 100}) == pytest.approx(1.0)


def test_partial_overlap() -> None:
    # 理想 100% 在 01；含雜訊 93% 在 01、7% 跑到別處 → 差異 7%
    assert total_variation_distance({"01": 100}, {"01": 93, "00": 3, "11": 4}) == pytest.approx(
        0.07
    )


def test_correct_answer_01_is_not_counted_as_an_error() -> None:
    """X 電路的正確答案是 01（奇偶為奇）；理想與含雜訊在 01 上一致的部分不算差異。"""
    assert total_variation_distance({"01": 1000}, {"01": 1000}) == 0.0
