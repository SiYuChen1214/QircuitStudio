"""程式內「更新內容」的資料：兩種語言、版本順序、沒看過才提醒。"""

from __future__ import annotations

import re

import pytest

from qcs import __version__
from qcs.app.update_check import parse_version
from qcs.app.whats_new import has_unseen, load_notes


@pytest.mark.parametrize("language", ["zh_TW", "en"])
def test_every_release_has_text_in_both_languages(language: str) -> None:
    notes = load_notes(language)
    assert notes
    for note in notes:
        assert note.new or note.fixed, note.version
        assert all(text.strip() for text in (*note.new, *note.fixed))


def test_english_notes_contain_no_chinese() -> None:
    for note in load_notes("en"):
        for text in (*note.new, *note.fixed):
            assert not re.search(r"[\u4e00-\u9fff]", text), text


def test_releases_are_newest_first_and_include_the_installed_version() -> None:
    versions = [n.version for n in load_notes("zh_TW")]
    assert versions == sorted(versions, key=parse_version, reverse=True)
    assert __version__ in versions  # 發新版忘了寫更新內容，這裡會擋下來


def test_unknown_language_falls_back_to_english() -> None:
    assert load_notes("xx")[0].new == load_notes("en")[0].new


def test_only_an_unseen_version_with_notes_is_offered() -> None:
    notes = load_notes("en")
    current = notes[0].version
    assert has_unseen(notes, current, "")
    assert has_unseen(notes, current, "0.9.0")
    assert not has_unseen(notes, current, current)
    assert not has_unseen(notes, "99.0.0", "")  # 沒有這一版的更新內容就不提醒
