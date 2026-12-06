"""範例外掛：一個閘（DCX）和一個面板（閘統計）。

示範三件事：
1. `api.gates.register(GateSpec(...))`：加一個量子閘。和內建的閘用同一套 GateSpec，所以閘清單、
   畫布、程式碼、QASM、模擬都會自動支援。這裡的 DCX 是 Qiskit 本來就有的閘（DCXGate）。
2. `api.gui.panels.register(PanelSpec(...))`：加一個面板。需要在 plugin.toml 宣告 `gui = true`。
3. 面板要自己收拾：它連到的事件（例如電路改變），在面板被銷毀時要取消連接，否則外掛停用後
   事件還會去叫一個已經不存在的面板。`signal.connect()` 會回傳「取消連接」的函式，記得呼叫它。

停用外掛時，系統會把這個外掛註冊的閘、面板、命令、設定一次全部移除，不需要外掛自己處理。
"""

from __future__ import annotations

from collections import Counter

from qcs.app.panels import PanelSpec
from qcs.core.gates import GateSpec

PREFIX = "com.qcircuitstudio.example-gate-panel"
PANEL_ID = f"{PREFIX}.stats"


def make_panel(ctx):
    """面板的工廠函式：由系統呼叫，回傳一個 QWidget。Qt 要在這裡面才 import（外掛載入時還不需要）。"""
    from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

    panel = QWidget()
    panel.setObjectName("ExampleGateStatsPanel")
    layout = QVBoxLayout(panel)
    title = QLabel(ctx.tr(f"{PREFIX}.heading"))
    title.setProperty("qcsRole", "heading")  # 用主程式公開的樣式角色，主題換了也會跟著變
    body = QLabel()
    body.setObjectName("ExampleGateStatsText")
    body.setWordWrap(True)
    layout.addWidget(title)
    layout.addWidget(body)
    layout.addStretch(1)

    def refresh(*_args) -> None:
        counts = Counter(op.gate for op in ctx.document.model.operations)
        if not counts:
            body.setText(ctx.tr(f"{PREFIX}.empty"))
            return
        lines = [
            ctx.tr(f"{PREFIX}.count", gate=ctx.gate_full(gate), n=n)
            for gate, n in sorted(counts.items())
        ]
        body.setText("\n".join(lines))

    disconnect = ctx.document.changed.connect(refresh)
    panel.destroyed.connect(lambda *_: disconnect())  # 面板被銷毀時取消連接
    refresh()
    return panel


def register(api) -> None:
    # 雙語：每種語言各呼叫一次 add_strings（language 指定的只在介面是那個語言時使用）
    api.add_strings(
        {
            f"{PREFIX}.panel": "閘統計",
            f"{PREFIX}.heading": "電路裡的閘",
            f"{PREFIX}.empty": "電路還是空的，從左邊的閘清單放一個閘看看。",
            f"{PREFIX}.count": "{gate}：{n}",
            "gate.full.dcx": "DCX",
            "gate.name.dcx": "DCX 閘：先做 CX(a→b)，再做 CX(b→a)（Qiskit 的 DCXGate）",
        },
        language="zh_TW",
    )
    api.add_strings(
        {
            f"{PREFIX}.panel": "Gate statistics",
            f"{PREFIX}.heading": "Gates in the circuit",
            f"{PREFIX}.empty": "The circuit is still empty; place a gate from the gates list on the left.",
            f"{PREFIX}.count": "{gate}: {n}",
            "gate.full.dcx": "DCX",
            "gate.name.dcx": "DCX gate: CX(a→b) followed by CX(b→a) (Qiskit's DCXGate)",
        },
        language="en",
    )
    api.gates.register(
        GateSpec(
            id="dcx",
            label="DCX",
            category="multi",
            num_qubits=2,
            qiskit_class="DCXGate",
            tile_label="DCX",
        )
    )
    if api.gui is not None:  # 沒有介面（例如在腳本裡載入）就只註冊閘
        api.gui.panels.register(
            PanelSpec(
                id=PANEL_ID,
                title_key=f"{PREFIX}.panel",
                factory=make_panel,
                default_area="center",  # 疊成分頁
                relative_to="code.view",  # 和「程式碼」在同一個區域
            )
        )
