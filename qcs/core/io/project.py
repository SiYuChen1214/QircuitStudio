"""專案檔（.qcs）：一個 JSON 檔，存電路、具名參數與實驗設定。

存檔用「先寫暫存檔再改名」，所以寫到一半當機或沒電，原本的檔案不會壞掉。
結果（直方圖、狀態向量）不存進檔案：它們可以用同一個 seed 重新算出一模一樣的數字。
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qcs.core.gates.custom import validate_definition, validate_name
from qcs.core.io.migrations import CURRENT_VERSION, FormatError, migrate
from qcs.core.messages import lmsg
from qcs.core.model.circuit import MAX_QUBITS, CircuitModel
from qcs.core.model.experiment import Experiment
from qcs.core.noise.profile_io import profile_from_dict, profile_to_dict

EXTENSION = ".qcs"
APP_NAME = "Qircuit Studio"


@dataclass
class Project:
    model: CircuitModel
    experiment: Experiment


def experiment_to_dict(exp: Experiment) -> dict[str, Any]:
    return {
        "bases": list(exp.bases),
        "shots": exp.shots,
        "seed": exp.seed,
        "noise": profile_to_dict(exp.noise),
    }


def experiment_from_dict(data: dict[str, Any]) -> Experiment:
    noise = data.get("noise", {})
    return Experiment(
        bases=tuple(data.get("bases", ("Z", "X"))),
        shots=int(data.get("shots", 4096)),
        seed=int(data.get("seed", 42)),
        noise=profile_from_dict(noise),
    )


def to_dict(project: Project, app_version: str = "") -> dict[str, Any]:
    return {
        "format_version": CURRENT_VERSION,
        "app": APP_NAME,
        "app_version": app_version,
        "circuit": project.model.snapshot(),
        "experiment": experiment_to_dict(project.experiment),
    }


def from_dict(data: dict[str, Any]) -> Project:
    data = migrate(data)
    try:
        model = CircuitModel.from_snapshot(data["circuit"])
        # 逐一驗證：存檔被手動改壞（不存在的閘、位元超出範圍、算式錯誤）要在這裡就說清楚
        if not 1 <= model.num_qubits <= MAX_QUBITS:
            raise ValueError(lmsg("core.io.project.05", limit=MAX_QUBITS))
        if len({op.id for op in model.operations}) != len(model.operations):
            raise ValueError(lmsg("core.io.project.06"))
        for name, value in model.variables.items():
            if not math.isfinite(value):
                raise ValueError(lmsg("core.io.project.07", name=name))
        checked = CircuitModel(num_qubits=model.num_qubits)
        checked.variables = dict(model.variables)
        for name, definition in model.definitions.items():  # 自訂閘的定義壞掉也要說清楚
            validate_name(name)
            validate_definition(definition)
        checked.definitions = dict(model.definitions)
        checked.qregs, checked.cregs = list(model.qregs), list(model.cregs)
        for op in model.operations:
            checked.validate_operation(
                op.gate, op.qubits, op.params, clbits=op.clbits, condition=op.condition
            )
            checked.operations.append(op)
        checked.next_id = max(model.next_id, 1 + max((op.id for op in model.operations), default=0))
        experiment = experiment_from_dict(data.get("experiment", {}))
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        raise FormatError(lmsg("core.io.project.01", exc=exc)) from exc
    return Project(checked, experiment)


def save_project(path: Path, project: Project, app_version: str = "") -> None:
    text = json.dumps(to_dict(project, app_version), ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)  # 同一個資料夾內改名是原子的


def load_project(path: Path) -> Project:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise FormatError(lmsg("core.io.project.02", exc=exc.strerror or exc)) from exc
    except ValueError as exc:
        raise FormatError(lmsg("core.io.project.03")) from exc
    if not isinstance(data, dict):
        raise FormatError(lmsg("core.io.project.04"))
    return from_dict(data)
