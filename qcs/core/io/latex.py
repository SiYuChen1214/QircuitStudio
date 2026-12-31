"""電路圖的 LaTeX 原始碼（qcircuit 套件格式），給論文與報告用。

直接用 Qiskit 的 `draw("latex_source")`，所以和 Qiskit 官方畫出來的電路圖一致；
本程式只負責「模型 → QuantumCircuit」的轉換（和模擬、QASM 走同一條路）。
"""

from __future__ import annotations

from qcs.core.io.qiskit_draw import draw_source
from qcs.core.messages import lmsg
from qcs.core.model.circuit import CircuitModel


class LatexError(ValueError):
    """產生不出 LaTeX 時，訊息是給使用者看的白話文。"""


def to_latex(model: CircuitModel) -> str:
    from qcs.core.convert import to_qiskit

    circuit = to_qiskit(model, symbolic=False)
    try:
        return draw_source(circuit, "latex_source")
    except NotImplementedError as exc:
        raise LatexError(lmsg("core.io.latex.unsupported")) from exc
    except Exception as exc:  # Qiskit 對少數元件（例如較複雜的條件）可能畫不出來
        raise LatexError(lmsg("core.io.latex.01", exc=exc)) from exc
