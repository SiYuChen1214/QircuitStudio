"""使用者自己存的範本：一個範本一個 JSON 檔（放在 data\\templates\\）。

檔案內容是電路快照（含具名參數），載入範本時原樣還原，所以參數、留空欄、測量、條件都保留。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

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


def save_user_template(folder: Path, name: str, model: CircuitModel) -> Path:
    """把電路存成範本；同名會覆蓋。先寫暫存檔再改名，寫到一半當掉不會留下壞檔。"""
    name = name.strip()
    slug = slugify(name)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{slug}.qcs.json"
    data = {"format_version": FORMAT_VERSION, "name": name, "circuit": model.snapshot()}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def load_user_templates(folder: Path) -> tuple[list[Template], list[str]]:
    """讀資料夾裡所有範本；壞掉的檔案略過，回傳（範本, 警告訊息）。"""
    found: list[Template] = []
    warnings: list[str] = []
    if not folder.is_dir():
        return found, warnings
    for path in sorted(folder.glob("*.qcs.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if int(data.get("format_version", 0)) > FORMAT_VERSION:
                raise ValueError(lmsg("core.templates.user.02"))
            template = template_from_snapshot(str(data["name"]), data["circuit"])
            template.build()  # 提早發現內容壞掉（例如不存在的閘）
            found.append(template)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            warnings.append(lmsg("app.noise_profiles.04", name=path.name, exc=exc))
    return found, warnings


def delete_user_template(folder: Path, template_id: str) -> None:
    template = TEMPLATES.get(template_id)
    if template is None or template.owner != USER_OWNER:
        raise ValueError(lmsg("core.templates.user.03"))
    (folder / f"{template_id.removeprefix('user.')}.qcs.json").unlink(missing_ok=True)
    TEMPLATES.unregister(template_id)


def refresh_user_templates(folder: Path) -> list[str]:
    """重新讀取資料夾，取代註冊表裡所有使用者範本。回傳警告。"""
    TEMPLATES.unregister_owner(USER_OWNER)
    templates, warnings = load_user_templates(folder)
    for template in templates:
        if template.id not in TEMPLATES:
            TEMPLATES.register(template)
    return warnings
