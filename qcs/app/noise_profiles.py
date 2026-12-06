"""使用者存的雜訊設定（資料夾 data 裡的 noise_profiles，一份設定一個 .json 檔）：存、讀、刪、匯入、匯出。

檔案格式見 `qcs.core.noise.profile_io`（帶 format_version）。壞掉的檔案不會讓整個清單讀不出來：
略過它，並把原因放在警告裡。
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

from qcs.app.settings import write_json
from qcs.core.events import Signal
from qcs.core.messages import lmsg
from qcs.core.model.experiment import NoiseProfile
from qcs.core.noise.profile_io import NoiseFormatError, from_file_dict, to_file_dict

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
EXTENSION = ".json"


def slugify(name: str) -> str:
    slug = _BAD_CHARS.sub("", name).strip().strip(".")
    if not slug or slug.lower() in ("con", "nul", "prn", "aux"):
        raise ValueError(lmsg("app.noise_profiles.01"))
    return slug[:60]


def read_profile(path: Path) -> NoiseProfile:
    """讀一個雜訊設定檔；打不開、不是雜訊設定、內容壞掉都用 NoiseFormatError 說明。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise NoiseFormatError(lmsg("app.noise_profiles.02", exc=exc)) from exc
    except ValueError as exc:
        raise NoiseFormatError(lmsg("app.noise_profiles.03")) from exc
    return from_file_dict(data)


class NoiseProfileStore:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.changed = Signal()

    def _path(self, name: str) -> Path:
        return self.folder / f"{slugify(name)}{EXTENSION}"

    def list_profiles(self) -> tuple[list[NoiseProfile], list[str]]:
        """（依名稱排序的雜訊設定, 壞掉的檔案的警告）。"""
        found: list[NoiseProfile] = []
        warnings: list[str] = []
        if not self.folder.is_dir():
            return found, warnings
        for path in sorted(self.folder.glob(f"*{EXTENSION}")):
            try:
                profile = read_profile(path)
            except NoiseFormatError as exc:
                warnings.append(lmsg("app.noise_profiles.04", name=path.name, exc=exc))
                continue
            found.append(profile if profile.name else replace(profile, name=path.stem))
        found.sort(key=lambda p: p.name.lower())
        return found, warnings

    def get(self, name: str) -> NoiseProfile | None:
        return next((p for p in self.list_profiles()[0] if p.name == name), None)

    def save(self, profile: NoiseProfile, name: str | None = None) -> Path:
        """用 name（沒給就用設定自己的名稱）存成檔案；同名的會被取代。"""
        name = (name if name is not None else profile.name).strip()
        path = self._path(name)
        write_json(path, to_file_dict(replace(profile, name=name)))
        self.changed.emit()
        return path

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)
        self.changed.emit()

    def import_file(self, path: Path) -> NoiseProfile:
        """把別人給的雜訊設定檔存進自己的清單。名稱用檔案裡的，沒有就用檔名。"""
        profile = read_profile(path)
        if not profile.name:
            profile = replace(profile, name=path.stem)
        self.save(profile)
        return profile

    def export_file(self, profile: NoiseProfile, path: Path) -> None:
        write_json(path, to_file_dict(profile))
