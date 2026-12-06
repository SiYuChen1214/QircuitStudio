"""閘的註冊表。內建的閘和外掛的閘用同一套 GateSpec。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from qcs.core.messages import lmsg
from qcs.core.registry import Registry

# 類別對應設計權杖 gate.<類別>（顏色），見 qcs/app/style/tokens.py
CATEGORIES = ("pauli", "clifford", "phase", "rotation", "multi", "measure", "custom")

# 畫布上的畫法（style）：
#   tile ：每個非控制位元畫一個寫著 tile_label 的方塊（H、RX、iSWAP…）
#   x    ：目標畫成 ⊕（CX、CCX）
#   dot  ：目標也畫成點（CZ）
#   swap ：目標畫成 ×（SWAP、CSWAP）
STYLES = ("tile", "x", "dot", "swap")


@dataclass(frozen=True)
class GateSpec:
    id: str  # 內部代號，例如 "cx"
    label: str  # 閘清單方塊上的短標籤，例如 "H"、"S†"
    category: str
    num_qubits: int
    qiskit_class: str  # qiskit.circuit.library 裡的類別名稱，例如 "CXGate"
    owner: str = "builtin"
    num_params: int = 0  # 參數個數（旋轉角等）；參數都以「算式文字」存在電路裡
    default_params: tuple[str, ...] = ()  # 新放上畫布時的預設參數
    controls: int = 0  # 前面幾個位元是控制位元
    style: str = "tile"
    tile_label: str = ""  # 畫布上方塊的文字；空的就用 label
    code_template: str = ""  # Qiskit 沒有同名方法時，自訂程式碼寫法，用 {0}{1}… 代入位元
    # 位元數可變的元件（隔板、多控制 X）：num_qubits 是預設與最少的個數，max_qubits 是上限
    variable: bool = False
    max_qubits: int = 0  # 0＝不設上限（受電路的位元數限制）
    qubit_offset: int = 0  # 建構 Qiskit 物件時傳入「位元數減這個數」（MCX 傳的是控制位元數）
    all_but_last_controls: bool = False  # 可變位元數時，除了最後一個都是控制位元（MCX）
    conditionable: bool = True  # 可以加「如果量測結果…」的條件（測量與隔板不行）

    def is_valid_arity(self, n: int) -> bool:
        if not self.variable:
            return n == self.num_qubits
        return n >= self.num_qubits and (self.max_qubits == 0 or n <= self.max_qubits)

    def control_count(self, n: int) -> int:
        """作用在 n 個位元時，前面有幾個是控制位元。"""
        return n - 1 if self.all_but_last_controls else self.controls

    def instruction(
        self, values: Sequence[float] | None = None, num_qubits: int | None = None
    ) -> Any:
        """建立對應的 Qiskit 閘物件。延遲 import，載入 core 時不必等 Qiskit。

        values 是參數的數值（弧度）；沒給就用 0（只在需要閘名稱時使用）。
        可變位元數的元件用 num_qubits 指定實際位元數（預設用最少的個數）。
        """
        import qiskit.circuit as circuit
        import qiskit.circuit.library as lib

        args = list(values) if values is not None else [0.0] * self.num_params
        if len(args) != self.num_params:
            raise ValueError(
                lmsg("core.gates.registry.01", label=self.label, num_params=self.num_params)
            )
        if self.variable:
            n = self.num_qubits if num_qubits is None else num_qubits
            args = [n - self.qubit_offset]
        cls = getattr(lib, self.qiskit_class, None) or getattr(circuit, self.qiskit_class)
        return cls(*args)

    def matrix(self, values: Sequence[float] | None = None) -> Any:
        """么正矩陣（numpy 陣列）。矩陣由 Qiskit 提供，本專案不自己寫。"""
        return self.instruction(values).to_matrix()

    def code_line(self, param_exprs: Sequence[str], qubits: Sequence[int]) -> str:
        """產生 `qc.rx(pi/2, 0)` 這樣的一行 Qiskit 程式碼。"""
        if self.code_template:
            return self.code_template.format(*qubits)
        name = self.instruction().name
        args = [*param_exprs, *(str(q) for q in qubits)]
        return f"qc.{name}({', '.join(args)})"


class GateRegistry(Registry[GateSpec]):
    def __init__(self) -> None:
        super().__init__("kind.gate")

    def by_category(self) -> dict[str, list[GateSpec]]:
        out: dict[str, list[GateSpec]] = {}
        for spec in self:
            out.setdefault(spec.category, []).append(spec)
        return out


GATES = GateRegistry()
