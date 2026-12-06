"""範例外掛：用 Qiskit 的 BasicSimulator 取樣。

示範「取樣後端」這個擴充點：`api.backends.register(SamplingBackend(...))`。
只換**取樣**這一步（把測量過的電路跑 shots 次、回傳計數）；精確的狀態向量、保真度、比較、掃描
都還是用 Aer，內建的 Aer 路徑完全不受影響。啟用後，實驗設定卡片多一個「取樣後端」選單。

後端的合約（細節見 `qcs/core/sim/backends.py` 與《外掛開發指南》）：
- 收到的電路已經加好測量；你回傳 Qiskit 慣例的原始計數 `{位元字串: 次數}`（最右邊是 q0），
  位元順序、暫存器、空格的整理由系統做；
- 要轉譯就用 `optimization_level=0`（最佳化會刪掉閘、改變雜訊位置）；
- 同樣的電路、shots、seed 要得到同樣的計數；
- 不支援的電路丟 `ValueError`，訊息要是白話；
- 不支援雜訊就寫 `supports_noise=False`：使用者開著雜訊時，系統會在工作開始前用白話拒絕。

BasicSimulator 是 Qiskit 內建的純 Python 參考模擬器（不用另外安裝）：很適合拿來對照 Aer 的結果，
但它的亂數和 Aer 不同，所以同一個 seed 的計數不會和 Aer 完全一樣（統計上一致）。

⚠ 外掛的程式碼在背景工作行程裡沒有載入，所以選了外掛後端時，模擬一律在主行程的背景執行緒裡跑；
比較模式固定用 Aer。
"""

from __future__ import annotations

from qcs.core.sim.backends import SamplingBackend

PREFIX = "com.qcircuitstudio.example-basic-sampler"
MAX_QUBITS = 20  # 純 Python 的模擬器，位元太多會又慢又吃記憶體

TEXT = {
    "zh_TW": {
        "title": "BasicSimulator（範例外掛）",
        "control_flow": "BasicSimulator 不支援條件（if）。請改用 Aer，或先拿掉電路裡的條件。",
    },
    "en": {
        "title": "BasicSimulator (example plugin)",
        "control_flow": "BasicSimulator does not support conditions (if). Use Aer, or remove the conditions from the circuit first.",
    },
}


def make_run_counts(text: dict[str, str]):
    def run_counts(qc, shots: int, seed: int, noise_model) -> dict[str, int]:
        from qiskit import transpile
        from qiskit.circuit import ControlFlowOp
        from qiskit.providers.basic_provider import BasicSimulator

        if any(isinstance(inst.operation, ControlFlowOp) for inst in qc.data):
            raise ValueError(text["control_flow"])
        sim = BasicSimulator()
        compiled = transpile(qc, sim, optimization_level=0)  # 0：不最佳化（專案規則）
        result = sim.run(compiled, shots=shots, seed_simulator=seed).result()
        return result.get_counts()

    return run_counts


def register(api) -> None:
    api.add_strings({f"{PREFIX}.title": TEXT["zh_TW"]["title"]}, language="zh_TW")
    api.add_strings({f"{PREFIX}.title": TEXT["en"]["title"]}, language="en")
    text = TEXT.get(api.language, TEXT["zh_TW"])
    api.backends.register(
        SamplingBackend(
            id=f"{PREFIX}.basic",
            title_key=f"{PREFIX}.title",
            run_counts=make_run_counts(text),
            supports_noise=False,
            max_qubits=MAX_QUBITS,
        )
    )
