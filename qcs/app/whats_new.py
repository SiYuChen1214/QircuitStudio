"""程式內「更新內容」的資料（不需要 Qt）。

內容放在 whats_new.json（白話、給使用者看的，一個版本 3～5 條）；開發用的細節在 CHANGELOG.md。
發新版時在 whats_new.json 最前面加一筆，並把 qcs/__init__.py 的版本號改成同一個。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources

from qcs.app.update_check import parse_version


@dataclass(frozen=True)
class ReleaseNotes:
    version: str
    date: str
    new: tuple[str, ...]
    fixed: tuple[str, ...]


def load_notes(language: str) -> list[ReleaseNotes]:
    """所有版本的更新內容，新的在前。語言沒有資料就退回英文。"""
    raw = json.loads(
        resources.files("qcs.app").joinpath("whats_new.json").read_text(encoding="utf-8")
    )
    notes = []
    for entry in raw:
        body = entry.get(language) or entry["en"]
        notes.append(
            ReleaseNotes(
                version=entry["version"],
                date=entry.get("date", ""),
                new=tuple(body.get("new", [])),
                fixed=tuple(body.get("fixed", [])),
            )
        )
    notes.sort(key=lambda n: parse_version(n.version), reverse=True)
    return notes


def has_unseen(notes: list[ReleaseNotes], current: str, seen: str) -> bool:
    """該不該提醒「已更新」：目前這版有更新內容，而且使用者還沒看過這一版。"""
    return seen != current and any(n.version == current for n in notes)
