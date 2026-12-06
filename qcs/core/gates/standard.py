"""內建的標準閘。每一種都有「和 Qiskit 原生 Operator 相等」的測試（tests/reference）。"""

from __future__ import annotations

from qcs.core.gates.registry import GATES, GateSpec

HALF_PI = ("pi/2",)

_STANDARD: tuple[GateSpec, ...] = (
    # ── 單位元 ──
    GateSpec("h", "H", "clifford", 1, "HGate"),
    GateSpec("x", "X", "pauli", 1, "XGate"),
    GateSpec("y", "Y", "pauli", 1, "YGate"),
    GateSpec("z", "Z", "pauli", 1, "ZGate"),
    GateSpec("id", "I", "pauli", 1, "IGate"),
    GateSpec("s", "S", "clifford", 1, "SGate"),
    GateSpec("sdg", "S†", "clifford", 1, "SdgGate"),
    GateSpec("t", "T", "phase", 1, "TGate"),
    GateSpec("tdg", "T†", "phase", 1, "TdgGate"),
    GateSpec("sx", "√X", "clifford", 1, "SXGate"),
    GateSpec("sxdg", "√X†", "clifford", 1, "SXdgGate"),
    # ── 單位元・含參數 ──
    GateSpec("rx", "RX", "rotation", 1, "RXGate", num_params=1, default_params=HALF_PI),
    GateSpec("ry", "RY", "rotation", 1, "RYGate", num_params=1, default_params=HALF_PI),
    GateSpec("rz", "RZ", "rotation", 1, "RZGate", num_params=1, default_params=HALF_PI),
    GateSpec("p", "P", "phase", 1, "PhaseGate", num_params=1, default_params=HALF_PI),
    GateSpec(
        "u", "U", "rotation", 1, "UGate", num_params=3, default_params=("pi/2", "0", "pi")
    ),
    # ── 雙位元 ──
    GateSpec("cx", "CX", "multi", 2, "CXGate", controls=1, style="x"),
    GateSpec("cy", "CY", "multi", 2, "CYGate", controls=1, tile_label="Y"),
    GateSpec("cz", "CZ", "multi", 2, "CZGate", controls=1, style="dot"),
    GateSpec("ch", "CH", "multi", 2, "CHGate", controls=1, tile_label="H"),
    GateSpec("swap", "SWAP", "multi", 2, "SwapGate", style="swap"),
    GateSpec("iswap", "iSWAP", "multi", 2, "iSwapGate", tile_label="iSW"),
    GateSpec("ecr", "ECR", "multi", 2, "ECRGate", tile_label="ECR"),
    # ── 雙位元・含參數 ──
    GateSpec("crx", "CRX", "rotation", 2, "CRXGate", num_params=1, default_params=HALF_PI,
             controls=1, tile_label="RX"),
    GateSpec("cry", "CRY", "rotation", 2, "CRYGate", num_params=1, default_params=HALF_PI,
             controls=1, tile_label="RY"),
    GateSpec("crz", "CRZ", "rotation", 2, "CRZGate", num_params=1, default_params=HALF_PI,
             controls=1, tile_label="RZ"),
    GateSpec("cp", "CP", "phase", 2, "CPhaseGate", num_params=1, default_params=HALF_PI,
             controls=1, tile_label="P"),
    GateSpec("rxx", "RXX", "rotation", 2, "RXXGate", num_params=1, default_params=HALF_PI,
             tile_label="XX"),
    GateSpec("ryy", "RYY", "rotation", 2, "RYYGate", num_params=1, default_params=HALF_PI,
             tile_label="YY"),
    GateSpec("rzz", "RZZ", "rotation", 2, "RZZGate", num_params=1, default_params=HALF_PI,
             tile_label="ZZ"),
    # ── 三位元以上 ──
    GateSpec("ccx", "CCX", "multi", 3, "CCXGate", controls=2, style="x"),
    GateSpec("cswap", "CSWAP", "multi", 3, "CSwapGate", controls=1, style="swap"),
    GateSpec("c3x", "C³X", "multi", 4, "C3XGate", controls=3, style="x",
             code_template="qc.mcx([{0}, {1}, {2}], {3})"),
    # ── 測量、重置、隔板與任意控制 X（第 2 階段第 3 批）──
    GateSpec("mcx", "MCX", "multi", 3, "MCXGate", style="x", variable=True, qubit_offset=1,
             all_but_last_controls=True),
    GateSpec("measure", "M", "measure", 1, "Measure", conditionable=False),
    GateSpec("reset", "|0⟩", "measure", 1, "Reset"),
    GateSpec("barrier", "Barrier", "measure", 1, "Barrier", variable=True, conditionable=False),
)  # fmt: skip


def register_standard_gates() -> None:
    for spec in _STANDARD:
        if spec.id not in GATES:
            GATES.register(spec)


register_standard_gates()
