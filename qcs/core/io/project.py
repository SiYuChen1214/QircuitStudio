"""專案檔（.qcs）：一個 JSON 檔，存電路、具名參數與實驗設定。

存檔用「先寫暫存檔再改名」，所以寫到一半當機或沒電，原本的檔案不會壞掉。
結果（直方圖、狀態向量）不存進檔案：它們可以用同一個 seed 重新算出一模一樣的數字。
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from qcs.core.expr import for_old_versions, to_python
from qcs.core.gates.custom import validate_definition, validate_name
from qcs.core.inspector import checks
from qcs.core.io.migrations import CURRENT_VERSION, FormatError, migrate
from qcs.core.messages import lmsg
from qcs.core.model.circuit import MAX_QUBITS, CircuitModel
from qcs.core.model.experiment import Experiment
from qcs.core.noise.profile_io import profile_from_dict, profile_to_dict
from qcs.core.physics.hamiltonian import (
    MAX_MPS_QUBITS,
    HamiltonianSpec,
    expand_sites,
    spec_from_dict,
    spec_to_dict,
    validate_spec,
)

EXTENSION = ".qcs"
APP_NAME = "Qircuit Studio"
_REPLACE_LOCK = threading.Lock()
# v1.0.3 和更早的程式讀得進的模型上限。那些版本不會再變，所以不跟著 `hamiltonian`、`expr` 的上限改。
# 字數量的是展開後的自訂式子（每一項都寫成完整的 Pauli 字串），不是使用者打的字
_OLD_MODEL_QUBITS = 16
_OLD_MODEL_TEXT = 2000
_OLD_MODEL_LATEX = 200  # 係數用到 LaTeX 時


@dataclass
class Project:
    model: CircuitModel
    experiment: Experiment
    # 逐步檢視的斷點、斷言等（第 6 版）；舊檔案沒有，就是空的預設
    inspector: checks.InspectorData = field(default_factory=checks.InspectorData)
    hamiltonian: HamiltonianSpec | None = None


def experiment_to_dict(exp: Experiment) -> dict[str, Any]:
    return {
        "bases": list(exp.bases),
        "shots": exp.shots,
        "seed": exp.seed,
        "noise": profile_to_dict(exp.noise),
    }


def _check_integer_fields(data: dict[str, Any]) -> None:
    """在模型轉型前拒絕會改變電路或取樣設定的非整數 JSON 值。"""

    def check(value: Any, field: str) -> None:
        if type(value) is not int:
            raise ValueError(lmsg("core.io.project.08", field=field))

    circuit = data["circuit"]
    for key in ("num_qubits", "next_id"):
        check(circuit[key], key)
    for op in circuit["operations"]:
        check(op["id"], "id")
        if "col" in op:
            check(op["col"], "col")
        for key in ("qubits", "clbits"):
            for bit in op.get(key, []):
                check(bit, key)
    for key in ("qregs", "cregs"):
        for _, size in circuit.get(key, []):
            check(size, key)
    exp = data.get("experiment", {})
    for key in ("shots", "seed"):
        if key in exp:
            check(exp[key], key)


def experiment_from_dict(data: dict[str, Any]) -> Experiment:
    noise = data.get("noise", {})
    return Experiment(
        bases=tuple(data.get("bases", ("Z", "X"))),
        shots=int(data.get("shots", 4096)),
        seed=int(data.get("seed", 42)),
        noise=profile_from_dict(noise),
    )


def _old_versions_read(spec: HamiltonianSpec) -> bool:
    """v1.0.3 和更早的程式讀不讀得了這個模型。差別是下面這些上限，和用到 LaTeX 時省略的乘號。

    之後如果多認得新的寫法，這裡也要擋下來，不能只問現在的 `validate_spec`。
    """
    try:
        validate_spec(spec, limit=_OLD_MODEL_QUBITS)
        if spec.kind != "custom":
            return True
        text = expand_sites(spec.expression, spec.qubits).strip()
        if any(symbol in text for symbol in "\\{}"):
            if for_old_versions(text) != text:
                return False
            return len(to_python(text)) <= _OLD_MODEL_LATEX  # 它們還會先用 Python 的語法檢查一次
        return len(text) <= _OLD_MODEL_TEXT
    except (ValueError, RecursionError):
        return False


def _hamiltonian_to_dict(spec: HamiltonianSpec | None) -> dict[str, Any]:
    """模型的欄位。v1.0.3 和更早的程式讀不了的模型，存在 `hamiltonian_full`。

    它們讀到不合規則的 `hamiltonian`，就拒絕開啟整個專案，但會忽略不認識的欄位。所以超過 16 個位元時，
    `hamiltonian` 另留一份只把位元數改成 16 的給它們看。這樣還是讀不了的自訂式子就不寫這一欄，
    它們會當成沒有模型。
    """
    if spec is None:
        return {}
    if _old_versions_read(spec):
        return {"hamiltonian": spec_to_dict(spec)}
    fields = {"hamiltonian_full": spec_to_dict(spec)}
    reduced = replace(spec, qubits=_OLD_MODEL_QUBITS)
    if spec.qubits > _OLD_MODEL_QUBITS and _old_versions_read(reduced):
        return {"hamiltonian": spec_to_dict(reduced), **fields}
    return fields


def _hamiltonian_from_dict(data: dict[str, Any]) -> HamiltonianSpec | None:
    if "hamiltonian_full" in data:
        return spec_from_dict(data["hamiltonian_full"], limit=MAX_MPS_QUBITS)
    return spec_from_dict(data["hamiltonian"]) if "hamiltonian" in data else None


def to_dict(project: Project, app_version: str = "") -> dict[str, Any]:
    return {
        "format_version": CURRENT_VERSION,
        "app": APP_NAME,
        "app_version": app_version,
        "circuit": project.model.file_snapshot(),
        "experiment": experiment_to_dict(project.experiment),
        **_hamiltonian_to_dict(project.hamiltonian),
        # 沒有任何內容就不寫這個欄位：只用到基本功能的專案檔和第 5 版長得一樣
        **(
            {"inspector": checks.to_dict(project.inspector)}
            if not project.inspector.is_empty()
            else {}
        ),
    }


def from_dict(data: dict[str, Any]) -> Project:
    data = migrate(data)
    try:
        _check_integer_fields(data)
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
        inspector = checks.from_dict(data.get("inspector"))
        hamiltonian = _hamiltonian_from_dict(data)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
        raise FormatError(lmsg("core.io.project.01", exc=exc)) from exc
    return Project(checked, experiment, inspector, hamiltonian)


def save_project(path: Path, project: Project, app_version: str = "") -> None:
    text = json.dumps(to_dict(project, app_version), ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    # Each writer owns its temporary file, even when two saves overlap.
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, suffix=".tmp", delete=False
        ) as stream:
            tmp = Path(stream.name)
            stream.write(text)
        # Concurrent Windows replacements can fail even with distinct source files.
        with _REPLACE_LOCK:
            os.replace(tmp, path)
    except (OSError, UnicodeError):
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        raise


def load_project(path: Path) -> Project:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # 記事本存的檔可能帶 BOM
    except OSError as exc:
        raise FormatError(lmsg("core.io.project.02", exc=exc.strerror or exc)) from exc
    except ValueError as exc:
        raise FormatError(lmsg("core.io.project.03")) from exc
    if not isinstance(data, dict):
        raise FormatError(lmsg("core.io.project.04"))
    return from_dict(data)
