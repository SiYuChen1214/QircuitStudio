"""使用者自己存的範本：一個範本一個 JSON 檔（放在 data\\templates\\）。

檔案內容是電路快照（含具名參數），載入範本時原樣還原，所以參數、留空欄、測量、條件都保留。
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path, PureWindowsPath

from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel
from qcs.core.templates.registry import TEMPLATES, Template

USER_OWNER = "user"
FORMAT_VERSION = 1
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def slugify(name: str) -> str:
    """檔名用：拿掉 Windows 不允許的字元。中文名稱照用。"""
    slug = _BAD_CHARS.sub("", name).strip().strip(".")
    if not slug:
        raise ValueError(lmsg("core.templates.user.01"))
    return slug[:80]


def template_from_snapshot(name: str, snapshot: dict) -> Template:
    model = CircuitModel.from_snapshot(snapshot)
    return Template(
        id=f"user.{slugify(name)}",
        num_qubits=model.num_qubits,
        owner=USER_OWNER,
        group="user",
        title_literal=name,
        extra={"snapshot": snapshot},
    )


def _key(filename: str) -> str:
    """不同平台對大小寫與組合字的判斷不同；不把可能相撞的檔案互相覆蓋。"""
    return unicodedata.normalize("NFC", filename.casefold())


def _title(data: dict) -> str:
    try:
        version = int(data.get("format_version", 0))
    except OverflowError as exc:
        raise ValueError(lmsg("core.templates.user.02")) from exc
    if version > FORMAT_VERSION:
        raise ValueError(lmsg("core.templates.user.02"))
    name = data["name"]
    if not isinstance(name, str) or not isinstance(data["circuit"], dict):
        raise ValueError(lmsg("core.templates.user.01"))
    slugify(name)
    return name


def read_template(text: str) -> Template:
    data = json.loads(text)
    return template_from_snapshot(_title(data), data["circuit"])


class TemplateFiles:
    """同時比對實際檔名與範本 ID。舊版匯入或手動改檔名後，兩者不一定相同。"""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._matches: dict[str, dict[str, tuple[Path, str | None]]] = {}
        if folder.is_dir():
            for path in folder.iterdir():
                if not path.name.lower().endswith(".qcs.json"):
                    continue
                name = None
                if not path.is_symlink() and path.is_file():
                    # 壞檔、新版檔都要保留，不能因為讀不出名稱就覆寫。
                    with contextlib.suppress(
                        OSError, ValueError, KeyError, TypeError, AttributeError
                    ):
                        name = _title(json.loads(path.read_text(encoding="utf-8-sig")))
                self.remember(path, name)

    def remember(self, path: Path, name: str | None) -> None:
        keys = {_key(path.name)}
        if name is not None:
            keys.add(_key(f"{slugify(name)}.qcs.json"))
        for key in keys:
            self._matches.setdefault(key, {})[path.name] = (path, name)

    def target(self, name: str, *, filename: str | None = None) -> Path:
        canonical = f"{slugify(name)}.qcs.json"
        requested = filename or canonical
        if PureWindowsPath(requested).name != requested or PureWindowsPath(requested).is_reserved():
            raise ValueError(lmsg("core.templates.user.04", name=name))
        path = self.folder / requested
        matches = {
            **self._matches.get(_key(canonical), {}),
            **self._matches.get(_key(requested), {}),
        }
        if not matches and not path.exists() and not path.is_symlink():
            return path
        if len(matches) == 1:
            existing, title = next(iter(matches.values()))
            if name == title and (filename is None or filename == existing.name):
                try:
                    stored = read_template(existing.read_text(encoding="utf-8-sig"))
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    raise ValueError(lmsg("core.templates.user.04", name=name)) from exc
                if stored.title_literal == name:
                    return existing
        raise ValueError(lmsg("core.templates.user.04", name=name))


class TemplateExists(FileExistsError):
    """確實是同一名稱的範本，介面可以詢問是否取代。"""


def save_user_template(
    folder: Path, name: str, model: CircuitModel, *, overwrite: bool = True
) -> Path:
    """程式明確存同名範本可以取代；介面先用 overwrite=False 詢問。"""
    name = name.strip()
    path = TemplateFiles(folder).target(name)
    if path.exists() and not overwrite:
        raise TemplateExists(name)
    folder.mkdir(parents=True, exist_ok=True)
    data = {"format_version": FORMAT_VERSION, "name": name, "circuit": model.file_snapshot()}
    fd, raw_path = tempfile.mkstemp(dir=folder, suffix=".tmp")
    tmp = Path(raw_path)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def load_user_templates(folder: Path) -> tuple[list[Template], list[str]]:
    """讀資料夾裡所有範本；壞掉的檔案略過，回傳（範本, 警告訊息）。"""
    found: list[Template] = []
    warnings: list[str] = []
    if not folder.is_dir():
        return found, warnings
    for path in sorted(folder.glob("*.qcs.json")):
        try:
            template = read_template(path.read_text(encoding="utf-8-sig"))
            found.append(template)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            warnings.append(lmsg("app.noise_profiles.04", name=path.name, exc=exc))
    return found, warnings


def delete_user_template(folder: Path, template_id: str) -> None:
    template = TEMPLATES.get(template_id)
    if template is None or template.owner != USER_OWNER:
        raise ValueError(lmsg("core.templates.user.03"))
    path = TemplateFiles(folder).target(template.title_literal)
    if path.exists():
        stored = read_template(path.read_text(encoding="utf-8-sig"))
        if stored.id != template_id or stored.extra["snapshot"] != template.extra["snapshot"]:
            raise ValueError(lmsg("core.templates.user.04", name=template.title_literal))
        path.unlink()
    TEMPLATES.unregister(template_id)


def refresh_user_templates(folder: Path) -> list[str]:
    """重新讀取資料夾，取代註冊表裡所有使用者範本。回傳警告。"""
    TEMPLATES.unregister_owner(USER_OWNER)
    templates, warnings = load_user_templates(folder)
    for template in templates:
        if template.id not in TEMPLATES:
            TEMPLATES.register(template)
        else:
            warnings.append(lmsg("core.templates.user.04", name=template.title_literal))
    return warnings
