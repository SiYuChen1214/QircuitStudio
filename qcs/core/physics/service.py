"""模型面板工作請求：安全在獨立行程執行。"""

from __future__ import annotations

from dataclasses import dataclass

from qcs.core import bitorder
from qcs.core.messages import lmsg
from qcs.core.physics.hamiltonian import HamiltonianSpec, build_hamiltonian
from qcs.core.sim.service import SimCancelled


@dataclass(frozen=True)
class ModelRequest:
    spec: HamiltonianSpec
    kind: str
    parameter: str = "h"
    start: float = 0.0
    stop: float = 2.0
    samples: int = 21
    levels: int = 3
    method: str = "exact"
    steps: int = 8
    subsystem: tuple[int, ...] = (0,)
    initial: str = ""


def calculate(request: ModelRequest, *, cancelled=None, progress=None):
    import numpy as np

    from qcs.core.physics.evolution import (
        MAX_TIME_SAMPLES,
        evolution_states,
        model_for_trotter,
        subsystem_entropy_curve,
    )
    from qcs.core.physics.exact import ground_state, level_scan

    if cancelled is not None and cancelled():
        raise SimCancelled
    if request.kind in {"entropy", "scan"} and (
        type(request.samples) is not int or not 1 <= request.samples <= MAX_TIME_SAMPLES
    ):
        raise ValueError(lmsg("physics.error.time"))
    op = build_hamiltonian(request.spec)
    try:
        if request.kind == "ground":
            ground = ground_state(op)
            return ground.energy, ground.gap
        if request.kind == "scan":
            x = np.linspace(request.start, request.stop, request.samples)
            y = level_scan(request.spec, request.parameter, x, request.levels, cancel=cancelled)
            return x, y
        if request.kind == "circuit":
            if request.method not in {"lie", "suzuki"}:
                raise ValueError(lmsg("physics.error.trotter"))
            circuit = model_for_trotter(
                op, request.stop, order=1 if request.method == "lie" else 2, steps=request.steps
            )
            return circuit.snapshot()
        if request.kind == "entropy":
            if request.initial and (
                len(request.initial) != request.spec.qubits or set(request.initial) - {"0", "1"}
            ):
                raise ValueError(lmsg("physics.error.state"))
            initial = np.zeros(1 << request.spec.qubits, dtype=complex)
            # 使用者寫的位元字串最左邊是 q0（介面順序）
            initial[bitorder.index_of(request.initial or "0")] = 1
            times = np.linspace(0, request.stop, request.samples)
            states = evolution_states(
                op, initial, times, method=request.method, steps=request.steps, cancel=cancelled
            )
            return times, subsystem_entropy_curve(states, request.subsystem).reshape(-1, 1)
    except InterruptedError as exc:
        raise SimCancelled from exc
    raise ValueError(request.kind)
