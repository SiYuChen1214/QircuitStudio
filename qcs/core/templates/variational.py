"""變分範本使用 Qircuit 的原生變數。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from qcs.core.model.circuit import CircuitModel
from qcs.core.templates.registry import TEMPLATES, Template, TemplateParam
from qcs.core.vqe.ansatz import MAX_VQE_DEPTH, MAX_VQE_QUBITS, AnsatzKind, make_ansatz


@dataclass(frozen=True)
class VariationalTemplate(Template):
    kind: AnsatzKind = "hea"

    def build(self, values: Mapping[str, int] | None = None) -> CircuitModel:
        parameters = self.resolve(values)
        return make_ansatz(self.kind, parameters["n"], parameters["vqe_depth"])


_PARAMS = (
    TemplateParam("n", 4, 1, MAX_VQE_QUBITS),
    TemplateParam("vqe_depth", 2, 1, MAX_VQE_DEPTH),
)
for _kind in ("hea", "hva"):
    _id = f"vqe.{_kind}"
    if _id not in TEMPLATES:
        TEMPLATES.register(
            VariationalTemplate(id=_id, group="algorithm", params=_PARAMS, kind=_kind)
        )
