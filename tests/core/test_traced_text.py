"""改寫後的文字和 `str`、`re.sub` 的結果一樣，而且每個字都查得到原本的位置。"""

from __future__ import annotations

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from qcs.core.traced_text import TracedText


def sources(text: TracedText) -> list[int]:
    return [text.source(i) for i in range(len(text.text))]


def test_copied_characters_match_one_by_one_and_replaced_ones_match_the_start() -> None:
    text = TracedText("Z_0 + ab").sub(r"Z_\d", "ZIII")
    assert text.text == "ZIII + ab"
    assert sources(text) == [0, 0, 0, 0, 3, 4, 5, 6, 7]


def test_inserted_character_matches_what_follows() -> None:
    text = TracedText("2ab").sub(r"(?<=\d)(?=[a-z])", "*")
    assert text.text == "2*ab"
    assert sources(text) == [0, 1, 1, 2]


def test_removed_characters_do_not_shift_what_follows() -> None:
    text = TracedText("  (ab)  ").strip().replace("(", "").replace("x", "y")
    assert text.text == "ab)"
    assert sources(text) == [3, 4, 5]


def test_positions_survive_several_rewrites() -> None:
    text = TracedText(" a−b").strip().replace("−", "-").sub("a", lambda m: m[0] * 3)
    text = text.rebuild([("((", 0), ("aaa", 0), (")", 3), ("-b", 3)])
    assert text.text == "((aaa)-b"
    assert sources(text) == [1, 1, 1, 1, 1, 2, 2, 3]


@pytest.mark.parametrize("index", [-1, 2])
def test_there_is_no_source_outside_the_text(index) -> None:
    with pytest.raises(IndexError):
        TracedText("a b").replace(" ", "").source(index)


@given(st.text("aZ0_ \t\u3000(", max_size=12))
def test_text_is_the_same_as_with_str_and_re(typed) -> None:
    traced, plain = TracedText(typed), typed
    for pattern, new in ((r"Z_0", "ZII"), (r"(?<=[0)])\s*(?=[aZ])", "*"), (r"\s*", ".")):
        assert traced.sub(pattern, new).text == re.sub(pattern, new, plain)
        traced, plain = traced.sub(pattern, new), re.sub(pattern, new, plain)
    assert TracedText(typed).strip().text == typed.strip()
    assert TracedText(typed).replace("a", "bb").text == typed.replace("a", "bb")
