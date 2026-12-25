"""使用者存的雜訊設定（資料夾 data 裡的 noise_profiles，一份設定一個 .json 檔）：存、讀、刪、匯入、匯出。

檔案格式見 `qcs.core.noise.profile_io`（帶 format_version）。壞掉的檔案不會讓整個清單讀不出來：
略過它，並把原因放在警告裡。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path, PureWindowsPath

from qcs.app.settings import write_json
from qcs.core.events import Signal
from qcs.core.messages import lmsg
from qcs.core.model.experiment import NoiseProfile
from qcs.core.noise.profile_io import NoiseFormatError, from_file_dict, to_file_dict

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
EXTENSION = ".json"
_MAX_STEM = 60


def slugify(name: str) -> str:
    slug = _BAD_CHARS.sub("", name).strip().strip(".")
    # CON、COM1 這類裝置名稱在 Windows 上不管副檔名都不是檔案：寫得進去，但檔案不會出現
    if not slug or PureWindowsPath(f"{slug}.json").is_reserved():
        raise ValueError(lmsg("app.noise_profiles.01"))
    return slug[:_MAX_STEM]


def read_profile(path: Path) -> NoiseProfile:
    """讀一個雜訊設定檔；打不開、不是雜訊設定、內容壞掉都用 NoiseFormatError 說明。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # 記事本存的檔可能帶 BOM
    except OSError as exc:
        raise NoiseFormatError(lmsg("app.noise_profiles.02", exc=exc)) from exc
    except ValueError as exc:
        raise NoiseFormatError(lmsg("app.noise_profiles.03")) from exc
    return from_file_dict(data)


class NoiseProfileStore:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.changed = Signal()

    def _entries(self, warnings: list[str]) -> Iterator[tuple[Path, NoiseProfile]]:
        if not self.folder.is_dir():
            return
        for path in sorted(self.folder.glob(f"*{EXTENSION}")):
            try:
                profile = read_profile(path)
            except NoiseFormatError as exc:
                warnings.append(lmsg("app.noise_profiles.04", name=path.name, exc=exc))
                continue
            yield path, profile if profile.name else replace(profile, name=path.stem)

    def _existing_path(self, name: str) -> Path | None:
        # 只能依檔內的完整名稱認定同一份設定；清理過的檔名不一定唯一。
        return next((path for path, profile in self._entries([]) if profile.name == name), None)

    def _new_path(self, slug: str) -> Path:
        # 壞檔也會占用檔名。保留大小寫不同的名稱，即使資料夾日後搬到 Windows。
        taken = (
            {p.name.casefold() for p in self.folder.iterdir()} if self.folder.is_dir() else set()
        )
        path = self.folder / f"{slug}{EXTENSION}"
        number = 2
        while path.name.casefold() in taken or path.exists():
            suffix = f"-{number}"
            path = self.folder / f"{slug[: _MAX_STEM - len(suffix)]}{suffix}{EXTENSION}"
            number += 1
        return path

    def list_profiles(self) -> tuple[list[NoiseProfile], list[str]]:
        """（依名稱排序的雜訊設定, 壞掉的檔案的警告）。"""
        warnings: list[str] = []
        found = [profile for _, profile in self._entries(warnings)]
        found.sort(key=lambda p: p.name.lower())
        return found, warnings

    def get(self, name: str) -> NoiseProfile | None:
        return next((p for _, p in self._entries([]) if p.name == name), None)

    def save(self, profile: NoiseProfile, name: str | None = None) -> Path:
        """用 name（沒給就用設定自己的名稱）存成檔案；同名的會被取代。"""
        name = (name if name is not None else profile.name).strip()
        slug = slugify(name)
        path = self._existing_path(name) or self._new_path(slug)
        write_json(path, to_file_dict(replace(profile, name=name)))
        self.changed.emit()
        return path

    def delete(self, name: str) -> None:
        path = self._existing_path(name)
        if path is None:
            return
        path.unlink(missing_ok=True)
        self.changed.emit()

    def import_file(
        self, path: Path, *, confirm_overwrite: Callable[[str], bool] | None = None
    ) -> NoiseProfile | None:
        """匯入前確認同名取代；未同意就回傳 None，不寫入也不套用。"""
        profile = read_profile(path)
        name = profile.name.strip() or path.stem.strip()
        if self._existing_path(name) is not None and (
            confirm_overwrite is None or not confirm_overwrite(name)
        ):
            return None
        profile = replace(profile, name=name)
        self.save(profile)
        return profile

    def export_file(self, profile: NoiseProfile, path: Path) -> None:
        write_json(path, to_file_dict(profile))
