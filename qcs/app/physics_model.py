"""隨專案儲存的物理模型與模型變更訊號。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from qcs.core.events import Signal
from qcs.core.physics.hamiltonian import MAX_MPS_QUBITS, HamiltonianSpec, validate_spec

if TYPE_CHECKING:
    from qcs.app.context import AppContext


class ModelStore:
    def __init__(self, ctx: AppContext) -> None:
        self.ctx = ctx
        self.spec: HamiltonianSpec | None = None
        self.changed = Signal()

    def load(self, spec: HamiltonianSpec | None) -> None:
        self.spec = spec
        self.changed.emit()

    def set(self, spec: HamiltonianSpec) -> None:
        validate_spec(spec, limit=MAX_MPS_QUBITS)
        if spec != self.spec:
            self.spec = spec
            self.ctx.document.touch_extras()
            self.changed.emit()


def model_of(ctx: AppContext) -> ModelStore:
    store = ctx.services.get("physics_model")
    if store is None:
        store = ModelStore(ctx)
        ctx.services["physics_model"] = store
    return store
